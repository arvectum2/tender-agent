"""Opt-in product-owned internal procurement endpoint.

A separately reviewed local manifest, exact release/DB binding and dedicated
bearer are required. Exact GET delegates to this independent boundary; no
generic Basic credential, broad public-path exemption, or source writes.
"""
import hashlib
import hmac
import json
import os
import re
import stat
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.types import Receive, Scope, Send

from .workspace_reference import (
    ReferenceDenied,
    ReferenceScope,
    read_internal_procurement,
)

from . import workspace_finite_pilot as finite_pilot
from . import workspace_successor as successor

PATH = "/api/internal/workspace/procurement-reference"
DRAFT = "9c0f7caa552613ab598d9de05b819524a74e8c73"
SCHEMA = "arvectum.tender.internal-procurement-access/1"
MAX_EXPIRY = datetime.fromisoformat("2026-12-17T09:35:36.060836+00:00")



_NO_CACHE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


class _FiniteReferenceJSONResponse(JSONResponse):
    """Recheck the exact finite selection before publishing any success bytes."""

    def __init__(self, content: dict, *, headers: dict[str, str], verify_current: Callable[[], None]):
        self._verify_current = verify_current
        super().__init__(content, headers=headers)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Serialization is complete, but neither success headers nor body
        # have been sent. This is the last app-level publication boundary.
        try:
            await run_in_threadpool(self._verify_current)
        except (ReferenceDenied, OSError, TypeError, ValueError, KeyError, AttributeError, RecursionError):
            denial = JSONResponse({"detail": "SOURCE_ACCESS_DENIED"}, status_code=403, headers=_NO_CACHE)
        except (SQLAlchemyError, RuntimeError):
            denial = JSONResponse({"detail": "SOURCE_UNAVAILABLE"}, status_code=503, headers=_NO_CACHE)
        else:
            await super().__call__(scope, receive, send)
            return
        await denial(scope, receive, send)


def _private(path):
    path = Path(path)
    if not path.is_absolute() or path.resolve() != path:
        raise ReferenceDenied("unsafe manifest path")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as f:
        s = os.fstat(f.fileno())
        if s.st_uid != os.getuid() or not stat.S_ISREG(s.st_mode) or s.st_mode & 0o077 or s.st_nlink != 1:
            raise ReferenceDenied("unsafe manifest")
        raw = f.read(8193)
    if len(raw) > 8192:
        raise ReferenceDenied("manifest too large")
    return raw


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _matches(value, pattern):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def load_scope(path, pin, release, auth, clock, *, standing=None, handshake=None):
    if not _matches(pin, r"[a-f0-9]{64}") or not _matches(release, r"[a-f0-9]{40}"):
        raise ReferenceDenied("deployment pins required")
    raw = _private(path)
    if not hmac.compare_digest(_sha(raw), pin):
        raise ReferenceDenied("manifest pin mismatch")
    if standing is not None:
        if handshake != successor.wire(release, pin, standing):
            raise ReferenceDenied("successor handshake mismatch")
        d, start = successor.validate(raw, pin, release, standing, _private, clock())
        if (not _matches(auth, r"Bearer [a-f0-9]{64}")
                or not hmac.compare_digest(_sha(auth[7:].encode("ascii")), d["token_sha256"])):
            raise ReferenceDenied("credential denied")
        return ReferenceScope(d["binding_id"], release, d["database_binding"],
                              frozenset(d["deal_ids"]), start, None, "standing_revocable")
    if handshake is not None:
        raise ReferenceDenied("mixed admission version")
    d = json.loads(raw)
    if not isinstance(d, dict) or set(d) != {
        "schema", "draft_blob", "binding_id", "source_release", "database_binding",
        "deal_ids", "starts_at", "expires_at", "token_sha256",
    } or d["schema"] != SCHEMA or d["draft_blob"] != DRAFT or d["source_release"] != release:
        raise ReferenceDenied("manifest mismatch")
    if (not _matches(d["token_sha256"], r"[a-f0-9]{64}")
        or not _matches(auth, r"Bearer [a-f0-9]{64}")
        or not hmac.compare_digest(_sha(auth[7:].encode("ascii")), d["token_sha256"])):
        raise ReferenceDenied("credential denied")
    ids = d["deal_ids"]
    if not isinstance(ids, list) or not 1 <= len(ids) <= 21 or any(
        not _matches(i, r"DL-[A-Za-z0-9-]{1,60}") for i in ids
    ) or len(set(ids)) != len(ids):
        raise ReferenceDenied("invalid identity set")
    start, end = (datetime.fromisoformat(d[k]) for k in ("starts_at", "expires_at"))
    if start.utcoffset() != UTC.utcoffset(start) or end.utcoffset() != UTC.utcoffset(end):
        raise ReferenceDenied("UTC interval required")
    if not start <= clock() < end <= MAX_EXPIRY:
        raise ReferenceDenied("expired source admission")
    if not _matches(d["database_binding"], r"[a-f0-9]{64}") or not _matches(d["binding_id"], r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}"):
        raise ReferenceDenied("invalid source identity")
    return ReferenceScope(d["binding_id"], release, d["database_binding"], frozenset(ids), start, end)


def load_finite_pilot_scope(path, pin, release, auth, clock, selected, handshake):
    """Only the explicitly selected new profile reaches this branch."""
    if not _matches(pin, r"[a-f0-9]{64}") or not _matches(release, r"[a-f0-9]{40}"):
        raise ReferenceDenied("finite pilot deployment pins required")
    if handshake != successor.wire(release, pin, selected):
        raise ReferenceDenied("finite pilot successor handshake mismatch")
    d, start, end = finite_pilot.verify(_private(path), pin, release, selected, _private, clock(), MAX_EXPIRY)
    if (not _matches(auth, r"Bearer [a-f0-9]{64}")
            or not hmac.compare_digest(_sha(auth[7:].encode("ascii")), d["token_sha256"])):
        raise ReferenceDenied("finite pilot credential denied")
    return ReferenceScope(d["binding_id"], release, d["database_binding"], frozenset(d["deal_ids"]), start, end)


def database_binding(session):
    """Pin actual PostgreSQL cluster, database and role, not a URL or secret.

    If pg_control_system is not available to the product role, fail closed.
    Do not elevate permissions merely to satisfy this check.
    """
    row = session.execute(text("""
        SELECT current_database(),current_user,
               (SELECT oid::text FROM pg_database WHERE datname=current_database()),
               system_identifier::text
        FROM pg_control_system()
    """)).one()
    return _sha(json.dumps(list(row), separators=(",", ":")).encode())


def read_from_postgres(engine, scope, authorize, clock):
    if engine.dialect.name != "postgresql":
        raise ReferenceDenied("PostgreSQL source required")
    with Session(engine, autoflush=False, expire_on_commit=False) as session, session.begin():
        session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        if session.execute(text("SHOW transaction_read_only")).scalar_one() != "on":
            raise ReferenceDenied("read-only transaction required")
        if database_binding(session) != scope.database_binding:
            raise ReferenceDenied("database binding mismatch")
        result = read_internal_procurement(session, scope=scope, authorize=authorize, clock=clock)
        # Explicit rollback even though all queries were read-only.
        session.rollback()
        return result


def install_workspace_reference(app: FastAPI, *, engine, path=None, pin=None, release=None,
                                reader=read_from_postgres, clock=lambda: datetime.now(UTC),
                                successor_exports=None, finite_pilot_exports=None):
    """Production wiring passes existing product engine, no caller-controlled target."""
    @app.get(PATH, include_in_schema=False)
    def read(request: Request):
        if not path or not pin or not release:
            raise HTTPException(503, "SOURCE_NOT_ADMITTED")
        if (request.client is None or request.client.host != "127.0.0.1"
            or request.headers.get("host") != "127.0.0.1:8001"
            or request.url.query or request.headers.get("content-length", "0") != "0"
            or request.headers.get("transfer-encoding")
            or any(h in request.headers for h in ("origin", "referer", "cookie", "forwarded",
                "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip"))):
            raise HTTPException(403, "SOURCE_ACCESS_DENIED")
        try:
            standing = successor.selection(successor_exports or {})
            pilot = None if finite_pilot_exports is None else finite_pilot.selection(finite_pilot_exports)
            if pilot is not None and standing is not None:
                raise ReferenceDenied("mixed finite and standing successor selection")
            handshakes = request.headers.getlist(successor.HEADER)
            if len(handshakes) > 1:
                raise ReferenceDenied("duplicate successor handshake")
            handshake = handshakes[0] if handshakes else None

            def authorize():
                if pilot is not None:
                    if finite_pilot.selection(finite_pilot_exports) != pilot:
                        raise ReferenceDenied("finite pilot selection changed")
                    return load_finite_pilot_scope(path, pin, release, request.headers.get("authorization"),
                                                   clock, pilot, handshake)
                return load_scope(path, pin, release, request.headers.get("authorization"), clock,
                                  standing=standing, handshake=handshake)

            scope = authorize()
            result = reader(engine, scope, authorize, clock)
            def verify_current() -> None:
                if authorize() != scope:
                    raise ReferenceDenied("source permission changed")

            verify_current()
        except (ReferenceDenied, OSError, TypeError, ValueError, KeyError, AttributeError, RecursionError):
            raise HTTPException(403, "SOURCE_ACCESS_DENIED") from None
        except (SQLAlchemyError, RuntimeError):
            # Never expose SQL, credentials or private paths in a response.
            raise HTTPException(503, "SOURCE_UNAVAILABLE") from None
        headers = dict(_NO_CACHE)
        if standing is not None:
            headers[successor.HEADER] = successor.wire(release, pin, standing)
        elif pilot is not None:
            headers[successor.HEADER] = successor.wire(release, pin, pilot)
            return _FiniteReferenceJSONResponse(result, headers=headers, verify_current=verify_current)
        return JSONResponse(result, headers=headers)

    # Register the actual guarded handler, not a caller-controlled exemption.
    app.state.wsf07b_reference_endpoint = read
