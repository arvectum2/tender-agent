import hashlib
import hmac
import http.client
import json
import os
import secrets
import socket
import tempfile
import threading
import time
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.modules.deal_registry.models import Deal
from src.modules.event_log.models import EventRecord
from src.modules.owner_manual_register import chat_ipc as ipc
from src.modules.owner_manual_register import chat_service as cs
from src.modules.owner_manual_register.analysis_models import (
    OwnerTenderAnalysis,
    OwnerTenderAnalysisEvent,
    OwnerTenderAnalysisField,
)
from src.modules.owner_manual_register.models import (
    OwnerContractHandoff,
    OwnerManualTender,
    OwnerManualTenderEvent,
)
from src.modules.status_engine.models import DealStatusHistory
from src.shared.db.base import Base

CAT = Path("specs/015-granular-procurement-card/field-catalog.v1.json").read_bytes()


class UnixHTTP(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost", timeout=5)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(str(self.path))


@pytest.fixture
def server():
    engine = create_engine(
        "sqlite+pysqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    models = (
        Deal,
        DealStatusHistory,
        EventRecord,
        OwnerManualTender,
        OwnerManualTenderEvent,
        OwnerContractHandoff,
        OwnerTenderAnalysis,
        OwnerTenderAnalysisField,
        OwnerTenderAnalysisEvent,
    )
    Base.metadata.create_all(engine, tables=[m.__table__ for m in models])
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    service = cs.ChatTenderService(
        binding=cs.OwnerBinding("arc-owner", "arvectum", "synthetic-owner"),
        session_factory=sessions,
        catalog_raw=CAT,
        authorize_write=ipc.authorize_ipc_write,
    )
    with tempfile.TemporaryDirectory(prefix="taipc-", dir="/tmp") as tmp:
        root = Path(tmp).resolve()
        nonce_dir = root / "nonces"
        nonce_dir.mkdir(mode=0o700)
        key = secrets.token_bytes(32)
        s = ipc.OwnerIPCServer(root / "s", nonce_dir, key, service)
        worker = threading.Thread(target=s.serve_forever, daemon=True)
        worker.start()
        try:
            yield s, key, sessions
        finally:
            s.shutdown()
            worker.join(timeout=5)
            s.server_close()
    engine.dispose()


def body(operation, request, *, subject="arc-owner", approve=True):
    write = operation in cs.WRITES
    grant = None
    if write and approve:
        grant = {
            "operation": operation,
            "request_sha256": cs._sha(request),
            "approval_id": cs._sha(
                {"subject": subject, "name": operation, "args": request}
            ),
            "expires_at": int(time.time() * 1000) + 60000,
        }
    return {
        "schema": ipc.WIRE,
        "operation": operation,
        "request": request,
        "subject": subject,
        "scopes": ["arc:write" if write else "arc:read"],
        "approval": grant,
    }


def send(
    server, key, document, *, nonce=None, timestamp=None, bad_signature=False, raw=None
):
    nonce = nonce or secrets.token_hex(16)
    timestamp = timestamp if timestamp is not None else int(time.time() * 1000)
    encoded = raw if raw is not None else cs._json_bytes(document)
    signature = ipc.request_signature(key, timestamp, nonce, encoded)
    c = UnixHTTP(server._path)
    try:
        c.request(
            "POST",
            ipc.ROUTE,
            body=encoded,
            headers={
                "Content-Type": "application/json",
                "X-ARC-Timestamp": str(timestamp),
                "X-ARC-Nonce": nonce,
                "X-ARC-Signature": "0" * 64 if bad_signature else signature,
            },
        )
        response = c.getresponse()
        b = response.read()
        if response.status == 200:
            assert hmac.compare_digest(
                response.getheader("X-ARC-Response-Signature"),
                ipc.response_signature(key, nonce, 200, b),
            )
        return response.status, json.loads(b)
    finally:
        c.close()


def test_actual_unix_protocol_and_durable_nonce(server):
    s, key, sessions = server
    req = {
        "correlation_id": "t",
        "title": "Тендер",
        "idempotency_key": "a",
        "facts": {"law": "44", "reported_procedure_id": "12345"},
    }
    doc = body("tender_create", req)
    nonce = secrets.token_hex(16)
    code, result = send(s, key, doc, nonce=nonce)
    assert code == 200 and result["state"] == "COMMITTED_READBACK_PASS", result
    assert send(s, key, doc, nonce=nonce)[0] == 403
    nonce_file = s.nonce_dir / ("nonce-" + nonce)
    assert nonce_file.stat().st_mode & 0o777 == 0o600
    assert (
        json.loads(nonce_file.read_text())["body_sha256"]
        == hashlib.sha256(cs._json_bytes(doc)).hexdigest()
    )
    assert send(s, key, doc)[0] == 403
    # A new independently approved grant instance (same exact request) can
    # read back the existing idempotent result, never create another row.
    doc["approval"]["expires_at"] += 1
    replay = send(s, key, doc)[1]
    assert replay["data"]["replayed"] is True
    get = body(
        "tender_get", {"correlation_id": "get", "deal_id": result["data"]["deal_id"]}
    )
    assert send(s, key, get)[1]["data"]["tender"]["title"] == "Тендер"
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(Deal)) == 1


def test_denials_before_database(server):
    s, key, sessions = server
    req = {
        "correlation_id": "t",
        "title": "Fixture",
        "idempotency_key": "a",
        "facts": {"law": "44"},
    }
    doc = body("tender_create", req)
    assert send(s, key, doc, bad_signature=True)[0] == 403
    assert send(s, key, doc, timestamp=int(time.time() * 1000) - 100000)[0] == 403
    assert send(s, key, body("tender_create", req, approve=False))[0] == 403
    over = body("tender_create", req)
    over["approval"]["expires_at"] += 300000
    assert send(s, key, over)[0] == 403
    assert send(s, key, body("tender_create", req, subject="other"))[0] == 403
    altered = body("tender_create", req)
    altered["request"] = {**req, "title": "changed"}
    assert send(s, key, altered)[0] == 403
    duplicate = cs._json_bytes(doc).replace(
        b'"schema":', b'"schema":"tender.arc-ipc/1","schema":', 1
    )
    assert send(s, key, doc, raw=duplicate)[0] == 403
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(Deal)) == 0
    assert not list(s.nonce_dir.iterdir())


def test_private_key_custody(tmp_path):
    root = tmp_path.resolve()
    root.chmod(0o700)
    p = root / "key"
    p.write_bytes(os.urandom(32))
    p.chmod(0o600)
    assert ipc.read_private_key(p) == p.read_bytes()
    p.chmod(0o644)
    with pytest.raises(PermissionError):
        ipc.read_private_key(p)
