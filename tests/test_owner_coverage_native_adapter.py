"""Actual synthetic signed Unix IPC plus isolated SQL/transport checks only."""

import secrets
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.modules.deal_registry.models import Deal
from src.modules.event_log.models import EventRecord
from src.modules.owner_manual_register import analysis_service as analysis
from src.modules.owner_manual_register import chat_ipc as ipc
from src.modules.owner_manual_register import chat_service as cs
from src.modules.owner_manual_register.analysis_catalog import CATALOG_V12_PATH
from src.modules.owner_manual_register.analysis_coverage import Coverage, TrustedReview
from src.modules.owner_manual_register.analysis_models import (
    OwnerTenderAnalysis,
    OwnerTenderAnalysisEvent,
    OwnerTenderAnalysisField,
)
from src.modules.owner_manual_register.chat_schemas import (
    COVERAGE_RECEIPT_READ_OPERATION as OP,
)
from src.modules.owner_manual_register.chat_schemas import tool_catalog
from src.modules.owner_manual_register.coverage_models import OwnerCoverageReceipt
from src.modules.owner_manual_register.coverage_receipt_readback import (
    ordered_coverage_receipt_digest,
)
from src.modules.owner_manual_register.coverage_service import (
    CoverageCommand,
    _field_target,
    apply_coverage_review,
)
from src.modules.owner_manual_register.models import (
    OwnerContractHandoff,
    OwnerManualTender,
    OwnerManualTenderEvent,
)
from src.modules.owner_manual_register.service import OwnerPrincipal
from src.modules.status_engine.models import DealStatusHistory
from src.shared.db.base import Base
from tests.test_owner_analysis_coverage import REF
from tests.test_owner_chat_ipc import CAT, body, send
from tests.test_owner_chat_ipc import server as legacy_server  # noqa: F401
from tests.test_owner_chat_service import NOW, count

OWNER = OwnerPrincipal("arvectum", "synthetic-owner", "owner")
BINDING = cs.OwnerBinding("arc-owner", "arvectum", "synthetic-owner")
CAT12 = CATALOG_V12_PATH.read_bytes()


def test_legacy_catalog_untouched_explicit_read_extension_no_write_scope():
    legacy = tool_catalog()
    extended = tool_catalog(include_coverage_receipt_readback=True)
    assert (
        len(legacy) == 13
        and cs._sha(legacy)
        == "ac9b9665d881d8de0e0f743e1a938af0f2ca6e5cb9924499896fda329b86869d"
    )
    assert len(extended) == 14 and extended[:-1] == legacy
    assert extended[-1]["name"] == OP and OP not in cs.WRITES
    assert (
        cs._sha(extended)
        == "a05954342c2ef14b28da7fb9d33fb3e0621423c440ebdd6d2390f4d34f568fab"
    )
    with pytest.raises(ValueError):
        tool_catalog(include_coverage_receipt_readback=1)


def test_native_scope_default_deny_fallback_and_catalog_pins():
    kwargs = {
        "binding": BINDING,
        "session_factory": lambda: pytest.fail("DB not reached"),
        "catalog_raw": CAT12,
        "clock": lambda: NOW,
    }
    svc = cs.ChatTenderService(**kwargs)
    req = {"correlation_id": "r", "deal_id": "DL-SYNTHETIC"}
    principal = cs.VerifiedTransportPrincipal("arc-owner", frozenset({"arc:read"}))
    assert (
        svc.invoke(operation=OP, request=req, principal=principal)["state"] == "DENIED"
    )
    for patch in (
        {"coverage_receipt_read_enabled": 1},
        {"coverage_receipt_read_enabled": True, "read_only_fallback": True},
        {"coverage_receipt_read_enabled": True, "catalog_raw": CAT},
    ):
        with pytest.raises(ValueError):
            cs.ChatTenderService(**(kwargs | patch))
    raw = cs._json_bytes(body(OP, req))
    with pytest.raises(PermissionError):
        ipc._admitted(raw, expected_subject="arc-owner", now_ms=0)
    with pytest.raises(PermissionError):
        ipc._admitted(
            raw,
            expected_subject="arc-owner",
            now_ms=0,
            coverage_receipt_read_enabled=True,
            read_only_fallback=True,
        )


@pytest.fixture
def native_server():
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
        OwnerCoverageReceipt,
    )
    Base.metadata.create_all(engine, tables=[m.__table__ for m in models])
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    svc = cs.ChatTenderService(
        binding=BINDING,
        session_factory=sessions,
        catalog_raw=CAT12,
        clock=lambda: NOW,
        authorize_write=ipc.authorize_ipc_write,
        coverage_receipt_read_enabled=True,
    )
    with tempfile.TemporaryDirectory(prefix="coverageipc-", dir="/tmp") as tmp:
        root = Path(tmp).resolve()
        nd = root / "nonces"
        nd.mkdir(mode=0o700)
        key = secrets.token_bytes(32)
        s = ipc.OwnerIPCServer(root / "s", nd, key, svc)
        worker = threading.Thread(target=s.serve_forever, daemon=True)
        worker.start()
        try:
            yield s, key, sessions, svc, engine
        finally:
            s.shutdown()
            worker.join(timeout=5)
            s.server_close()
    engine.dispose()


def seed_native(native_server):
    server, key, sessions, svc, _ = native_server
    req = {
        "correlation_id": "create",
        "title": "Synthetic source-only fixture",
        "idempotency_key": "seed",
        "facts": {"law": "44", "reported_procedure_id": "1234567890123456789"},
    }
    code, result = send(server, key, body("tender_create", req))
    assert code == 200 and result["state"] == "COMMITTED_READBACK_PASS"
    deal = result["data"]["deal_id"]
    with sessions() as se:
        snap = analysis.get_analysis(se, OWNER, deal, catalog=svc.catalog)
        target, _ = _field_target(
            OWNER,
            snap,
            next(f for f in snap["fields"] if f["field_id"] == "domain.required"),
        )
    review = TrustedReview(
        target=target,
        coverage=Coverage(
            state="REVIEWED_NOT_FOUND",
            source_revision=REF.source_revision,
            reviewed_at_utc=NOW.isoformat(),
            evidence_refs=[REF],
            scope="QUALIFIED_DOCUMENT_PACKET",
        ),
        reviewed_at=NOW,
        receipt_sha256="a" * 64,
        field_search_plan_sha256="b" * 64,
        packet_inventory_complete=True,
        all_originals_complete=True,
        required_packet_complete=True,
        extraction_complete_for_search=True,
        field_search_completed=True,
    )
    cmd = CoverageCommand(
        target=target,
        expected_coverage_revision=0,
        idempotency_key="synthetic-review",
        review_receipt_sha256=review.receipt_sha256,
    )
    with sessions.begin() as se:
        res = apply_coverage_review(
            se,
            OWNER,
            cmd,
            catalog=svc.catalog,
            now=NOW,
            authorize_review=lambda *_: True,
            resolve_review=lambda *_: review,
            verify_receipt=lambda r: r == review,
            qualify_refs=lambda *_: True,
            source_current=lambda *_: True,
        )
    return deal, res["receipt"]["receipt_sha256"]


def expected_request(deal, pin):
    return {
        "correlation_id": "receipt-read",
        "deal_id": deal,
        "expectation": {
            "registry_revision": 1,
            "analysis_revision": 0,
            "coverage_revision": 1,
            "receipt_count": 1,
            "ordered_receipt_chain_sha256": ordered_coverage_receipt_digest(
                deal, [pin]
            ),
        },
    }


def test_enabled_native_pg_readonly_guard_and_synthetic_signed_read(
    native_server, monkeypatch
):
    server, key, sessions, svc, engine = native_server
    deal, pin = seed_native(native_server)
    req = expected_request(deal, pin)
    # The real native guard denies the disposable SQLite engine. No production bypass.
    code, result = send(server, key, body(OP, req))
    assert code == 200 and result["state"] == "DENIED"
    # In this synthetic IPC fixture ONLY, observe SQL after the PostgreSQL
    # transaction guard boundary. The exact real guard is independently
    # exercised below with a fake PostgreSQL connection.
    guard = []

    def synthetic_guard(session, *, force=False):
        assert force is True
        assert session.connection().dialect.name == "sqlite"
        guard.append(1)

    monkeypatch.setattr(svc, "_require_read_only_transaction", synthetic_guard)
    statements = []

    def inspect(_conn, _cursor, statement, *args):
        statements.append(statement.lstrip().split()[0].upper())

    event.listen(engine, "before_cursor_execute", inspect)
    try:
        code, result = send(server, key, body(OP, req))
    finally:
        event.remove(engine, "before_cursor_execute", inspect)
    assert code == 200 and result["state"] == "READBACK_PASS"
    assert guard == [1] and statements and set(statements) == {"SELECT"}
    out = result["data"]
    assert (
        out["expectation_state"] == "EXACT_MATCH"
        and out["actor_binding"] == "ALL_RECEIPTS_MATCH_CURRENT_OWNER"
    )
    assert (
        out["coverage_revision"] == 1
        and out["receipt_count"] == 1
        and out["tail_receipt_sha256"] == pin
    )
    assert out["read_only"] and not out["write_authorized"]
    assert OWNER.actor_id not in str(result)
    assert count(sessions, OwnerCoverageReceipt) == 1


def test_exact_authenticated_read_transport_denies_alternate_scope_actor_or_grant(
    native_server,
):
    server, key, sessions, svc, _ = native_server
    deal, pin = seed_native(native_server)
    req = expected_request(deal, pin)
    assert send(server, key, body(OP, req, subject="unbound"))[0] == 403
    altered = body(OP, req)
    altered["scopes"] = ["arc:write"]
    assert send(server, key, altered)[0] == 403
    with_grant = body(OP, req)
    with_grant["approval"] = {"unused": True}
    assert send(server, key, with_grant)[0] == 403
    assert send(server, key, body(OP, req), bad_signature=True)[0] == 403
    injected = {**req, "actor_id": "owner-injected"}
    code, res = send(server, key, body(OP, injected))
    assert code == 200 and res["state"] == "INVALID_REQUEST"
    p = cs.VerifiedTransportPrincipal("arc-owner", frozenset({"arc:read"}))
    assert (
        svc.invoke(operation=OP, request=req, principal=p, approval={"fake": True})[
            "state"
        ]
        == "DENIED"
    )
    assert count(sessions, OwnerCoverageReceipt) == 1


def test_pg_readonly_force_sets_and_verifies_transaction_guard():
    svc = cs.ChatTenderService(
        binding=BINDING,
        session_factory=lambda: None,
        catalog_raw=CAT12,
        coverage_receipt_read_enabled=True,
    )

    class FakeConnection:
        def __init__(self, dialect, enabled):
            self.dialect = SimpleNamespace(name=dialect)
            self.enabled = enabled
            self.calls = []

        def exec_driver_sql(self, sql):
            self.calls.append(sql)
            return SimpleNamespace(scalar_one=lambda: self.enabled)

    good = FakeConnection("postgresql", "on")
    svc._require_read_only_transaction(
        SimpleNamespace(connection=lambda: good), force=True
    )
    assert good.calls == ["SET TRANSACTION READ ONLY", "SHOW transaction_read_only"]
    for dialect, state in (("sqlite", "on"), ("postgresql", "off")):
        conn = FakeConnection(dialect, state)
        with pytest.raises(PermissionError):
            svc._require_read_only_transaction(
                SimpleNamespace(connection=lambda conn=conn: conn), force=True
            )


def test_unmounted_legacy_ipc_denies_before_nonce(request):
    server, key, _sessions = request.getfixturevalue("legacy_server")
    nonce = secrets.token_hex(16)
    q = {"correlation_id": "x", "deal_id": "DL-M-missing"}
    code, _ = send(server, key, body(OP, q), nonce=nonce)
    assert code == 403 and not (server.nonce_dir / ("nonce-" + nonce)).exists()
