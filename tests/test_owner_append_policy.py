"""Owner append policy, grant separation and recoverable preimage custody."""

import hashlib
import json
from copy import deepcopy

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.modules.deal_registry.models import Deal
from src.modules.event_log.models import EventRecord
from src.modules.owner_manual_register import chat_service as chat
from src.modules.owner_manual_register.analysis_catalog import CATALOG_V12_PATH
from src.modules.owner_manual_register.analysis_models import (
    OwnerTenderAnalysis,
    OwnerTenderAnalysisEvent,
    OwnerTenderAnalysisField,
)
from src.modules.owner_manual_register.append_policy import (
    AppendOnlyAuthority,
    OwnerAppendService,
)
from src.modules.owner_manual_register.append_schemas import (
    APPEND_REQUEST_TYPES,
    append_tool_catalog,
)
from src.modules.owner_manual_register.chat_schemas import tool_catalog
from src.modules.owner_manual_register.models import (
    OwnerContractHandoff,
    OwnerManualTender,
    OwnerManualTenderEvent,
)
from src.modules.owner_manual_register.mutation_models import (
    OwnerMutationPreimage,
    OwnerMutationReceipt,
)
from src.modules.status_engine.models import DealStatusHistory
from src.shared.db.base import Base
from tests.test_owner_chat_service import NOW, _interpretation, _QualifiedTestLines

PRINCIPAL = chat.VerifiedTransportPrincipal("arc-owner", frozenset({"arc:write"}))


@pytest.fixture
def fixture():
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
        OwnerMutationPreimage,
        OwnerMutationReceipt,
    )
    Base.metadata.create_all(engine, tables=[m.__table__ for m in models])
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    base = chat.ChatTenderService(
        binding=chat.OwnerBinding("arc-owner", "arvectum", "fixture-owner"),
        session_factory=sessions,
        catalog_raw=CATALOG_V12_PATH.read_bytes(),
        clock=lambda: NOW,
        authorize_write=lambda p, op, digest, grant: grant == (p.subject, op, digest),
        source_documents=_QualifiedTestLines(),
        require_preimage_backup=True,
    )
    policy = {
        "schema": "tender.arc-append-policy/1",
        "subject": "arc-owner",
        "organization_id": "arvectum",
        "owner_actor_id": "fixture-owner",
        "analysis_catalog_sha256": base.catalog.sha256,
        "base_tool_catalog_sha256": chat._sha(tool_catalog()),
        "append_tool_catalog_sha256": chat._sha(append_tool_catalog()),
        "operations": sorted(APPEND_REQUEST_TYPES),
        "owner_authorization_reference": "synthetic-approved-scope",
    }
    raw = chat._json_bytes(policy) + b"\n"
    pin = hashlib.sha256(raw).hexdigest()
    authority = AppendOnlyAuthority.from_reviewed_policy(
        raw, expected_sha256=pin, verified_owner_reference="synthetic-approved-scope"
    )
    yield base, OwnerAppendService(base, authority), sessions, engine
    engine.dispose()


def append(svc, op, req, principal=PRINCIPAL, pin=None):
    return svc.invoke(
        operation=op,
        request=req,
        principal=principal,
        policy_sha256=pin or svc.authority.policy_sha256,
    )


def create(svc, key="created", number="12345"):
    return append(
        svc,
        "tender_create_append_only",
        {
            "correlation_id": "create",
            "idempotency_key": key,
            "title": "Fixture",
            "facts": {
                "law": "44",
                "reported_procedure_id": number,
                "source_url": "https://example.invalid/card",
            },
        },
    )


def missing(d, rev, key="missing", **fields):
    return {
        "correlation_id": "missing",
        "deal_id": d,
        "expected_revision": rev,
        "idempotency_key": key,
        "reason": "fixture",
        "fields": fields,
    }


def protected(base, op, request, grant=True):
    return base.invoke(
        operation=op,
        request=request,
        principal=PRINCIPAL,
        approval=(PRINCIPAL.subject, op, chat._sha(request)) if grant else None,
    )


def counts(sessions):
    with sessions() as s:
        return tuple(
            s.scalar(select(func.count()).select_from(m))
            for m in (
                OwnerManualTender,
                OwnerManualTenderEvent,
                OwnerTenderAnalysisEvent,
                OwnerMutationPreimage,
                OwnerMutationReceipt,
                OwnerContractHandoff,
            )
        )


def test_neutral_create_exact_replay_duplicate_and_existing_gate(fixture):
    base, svc, sessions, _ = fixture
    x = create(svc)
    assert x["state"] == "COMMITTED_READBACK_PASS", x
    d = x["data"]
    assert (
        d["change_kind"] == "CREATE"
        and d["before_revision"] == 0
        and d["after_revision"] == 1
    )
    assert (
        d["tender"]["owner_decision"] == "UNDECIDED"
        and d["tender"]["submitted"] is False
    )
    assert d["tender"]["owner_outcome"] == "PENDING" and not d["tender"]["handoffs"]
    y = create(svc)
    assert y["data"]["replayed"] and y["data"]["event_ids"] == d["event_ids"]
    assert create(svc, "duplicate")["state"] == "DUPLICATE_REVIEW"
    unsafe = {
        "correlation_id": "x",
        "idempotency_key": "unsafe",
        "title": "Fixture",
        "facts": {
            "law": "44",
            "reported_procedure_id": "001",
            "source_url": "https://example.invalid/card",
            "submitted": True,
        },
    }
    assert (
        append(svc, "tender_create_append_only", unsafe)["state"] == "INVALID_REQUEST"
    )
    assert (
        protected(
            base,
            "tender_create",
            {
                "correlation_id": "x",
                "idempotency_key": "old",
                "title": "Fixture",
                "facts": {"law": "44"},
            },
            grant=False,
        )["state"]
        == "DENIED"
    )
    assert counts(sessions) == (1, 1, 0, 0, 1, 0)


def test_missing_fill_and_protected_backup_historical_null(fixture):
    base, svc, sessions, _ = fixture
    d = create(svc)["data"]["deal_id"]
    req = missing(d, 1, nmc_kopecks=6000000)
    x = append(svc, "tender_add_missing", req)
    assert x["state"] == "COMMITTED_READBACK_PASS", x
    assert (
        x["data"]["tender"]["nmc_kopecks"] == 6000000
        and x["data"]["after_revision"] == 2
    )
    assert append(svc, "tender_add_missing", req)["data"]["replayed"]
    y = append(svc, "tender_add_missing", missing(d, 2, "noop", nmc_kopecks=6000000))
    assert (
        y["state"] == "READBACK_PASS"
        and y["data"]["change_kind"] == "NO_CHANGE"
        and not y["data"]["event_ids"]
    )
    assert (
        append(svc, "tender_add_missing", missing(d, 2, "replace", nmc_kopecks=1))[
            "state"
        ]
        == "CONFLICT"
    )
    assert (
        append(svc, "tender_add_missing", missing(d, 2, "clear", nmc_kopecks=None))[
            "state"
        ]
        == "INVALID_REQUEST"
    )
    replace = {
        "correlation_id": "replace",
        "command": {
            "operation": "EDIT",
            "deal_id": d,
            "expected_revision": 2,
            "idempotency_key": "confirmed",
            "correction_reason": "fixture",
            "edit": {"nmc_kopecks": None},
        },
    }
    assert protected(base, "tender_update", replace, grant=False)["state"] == "DENIED"
    z = protected(base, "tender_update", replace)
    assert z["state"] == "COMMITTED_READBACK_PASS", z
    proof = z["data"]["preimage_backup"]
    assert proof["state"] == "VERIFIED" and proof["registry_revision"] == 2
    with sessions() as s:
        backup = s.get(OwnerMutationPreimage, proof["receipt_id"])
        assert backup.snapshot["registry"]["facts"]["nmc_kopecks"] == 6000000
        assert chat._sha(backup.snapshot) == proof["sha256"]
    assert protected(base, "tender_update", replace)["data"]["preimage_backup"] == proof
    assert (
        append(svc, "tender_add_missing", missing(d, 3, "recover", nmc_kopecks=30))[
            "state"
        ]
        == "CONFLICT"
    )
    assert counts(sessions) == (1, 3, 0, 1, 4, 0)


def test_analysis_append_same_semantics_noop_conflict_and_history(fixture):
    _base, svc, sessions, _ = fixture
    d = create(svc)["data"]["deal_id"]
    q = _interpretation(d)
    x = append(svc, "tender_analysis_add_unknown", q)
    assert x["state"] == "COMMITTED_READBACK_PASS", x
    assert x["data"]["after_revision"] == 3 and len(x["data"]["event_ids"]) == 3
    assert append(svc, "tender_analysis_add_unknown", q)["data"]["replayed"]
    same = deepcopy(q)
    same.update(idempotency_key="same-new-key", expected_revision=3)
    same["interpretation"]["candidates"][0]["note"] = (
        "Same semantic evidence in different words"
    )
    z = append(svc, "tender_analysis_add_unknown", same)
    assert z["state"] == "READBACK_PASS", z
    assert (
        z["data"]["change_kind"] == "NO_CHANGE"
        and z["data"]["before_revision"] == z["data"]["after_revision"] == 3
    )
    bad = deepcopy(same)
    bad["idempotency_key"] = "conflict"
    bad["interpretation"]["candidates"][0]["fact"]["value"] = True
    assert append(svc, "tender_analysis_add_unknown", bad)["state"] == "CONFLICT"
    assert counts(sessions) == (1, 1, 3, 0, 3, 0)


def test_backup_custody_unavailable_fail_closed(fixture):
    base, svc, sessions, engine = fixture
    d = create(svc)["data"]["deal_id"]
    Base.metadata.drop_all(
        engine, tables=[OwnerMutationReceipt.__table__, OwnerMutationPreimage.__table__]
    )
    q = {
        "correlation_id": "bad",
        "command": {
            "operation": "EDIT",
            "deal_id": d,
            "expected_revision": 1,
            "idempotency_key": "proof-missing",
            "edit": {"title": "changed"},
        },
    }
    assert protected(base, "tender_update", q)["state"] != "COMMITTED_READBACK_PASS"
    with sessions() as s:
        assert s.scalar(select(Deal).where(Deal.deal_id == d)).title == "Fixture"
        assert s.scalar(select(func.count()).select_from(OwnerManualTenderEvent)) == 1


def test_policy_scope_and_historical_analysis_never_refilled(fixture):
    base, svc, sessions, _ = fixture
    d = create(svc)["data"]["deal_id"]
    q = _interpretation(d)
    assert (
        append(svc, "tender_analysis_add_unknown", q)["state"]
        == "COMMITTED_READBACK_PASS"
    )
    assert (
        append(svc, "tender_analysis_add_unknown", q, pin="0" * 64)["state"] == "DENIED"
    )
    foreign = chat.VerifiedTransportPrincipal("foreign", frozenset({"arc:write"}))
    assert (
        append(svc, "tender_analysis_add_unknown", q, principal=foreign)["state"]
        == "DENIED"
    )
    override = {
        "correlation_id": "override",
        "expected_registry_revision": 1,
        "command": {
            "deal_id": d,
            "expected_revision": 3,
            "idempotency_key": "manual",
            "operation": "SET_OVERRIDE",
            "field_id": "domain.required",
            "fact": {"state": "KNOWN", "value": True},
            "reason": "fixture",
        },
    }
    x = protected(base, "tender_analysis_update", override)
    assert x["state"] == "COMMITTED_READBACK_PASS", x
    b = x["data"]["preimage_backup"]
    assert b["state"] == "VERIFIED" and b["analysis_revision"] == 3
    with sessions() as s:
        old = s.get(OwnerMutationPreimage, b["receipt_id"]).snapshot["analysis"][
            "fields"
        ]
        target = next(f for f in old if f["field_id"] == "domain.required")
        assert (
            target["owner_override"] is None
            and target["extracted"][0]["value"] is False
        )
    q.update(idempotency_key="protected-conflict", expected_revision=4)
    assert append(svc, "tender_analysis_add_unknown", q)["state"] == "CONFLICT"
    assert counts(sessions) == (1, 1, 4, 1, 3, 0)


def test_cross_lane_existing_event_not_reclassified(fixture):
    base, svc, sessions, _ = fixture
    neutral = {
        "correlation_id": "old",
        "idempotency_key": "old-key",
        "title": "Fixture",
        "facts": {
            "law": "44",
            "reported_procedure_id": "12345",
            "source_url": "https://example.invalid/card",
        },
    }
    old = protected(base, "tender_create", neutral)
    assert old["state"] == "COMMITTED_READBACK_PASS"
    assert append(svc, "tender_create_append_only", neutral)["state"] in (
        "CONFLICT",
        "DUPLICATE_REVIEW",
    )
    assert counts(sessions) == (1, 1, 0, 0, 0, 0)


def test_separate_signed_append_ipc_and_policy_revocation(fixture):
    import http.client
    import secrets
    import tempfile
    import threading
    import time
    from pathlib import Path

    from src.modules.owner_manual_register import append_ipc as ipc
    from tests.test_owner_chat_ipc import UnixHTTP

    _, svc, sessions, _ = fixture
    with tempfile.TemporaryDirectory(prefix="taappend-", dir="/tmp") as tmp:
        root = Path(tmp).resolve()
        nonce_dir = root / "nonces"
        nonce_dir.mkdir(mode=0o700)
        key = secrets.token_bytes(32)
        a = svc.authority
        policy_file = root / "append-policy.json"
        policy_file.write_bytes(
            chat._json_bytes(
                {
                    "schema": "tender.arc-append-policy/1",
                    "subject": a.subject,
                    "organization_id": a.organization_id,
                    "owner_actor_id": a.actor_id,
                    "analysis_catalog_sha256": a.catalog_sha256,
                    "base_tool_catalog_sha256": chat._sha(tool_catalog()),
                    "append_tool_catalog_sha256": chat._sha(append_tool_catalog()),
                    "operations": sorted(APPEND_REQUEST_TYPES),
                    "owner_authorization_reference": a.owner_authorization_reference,
                }
            )
            + b"\n"
        )
        policy_file.chmod(0o600)
        custody = ipc.AppendPolicyCustody(
            policy_file, a.policy_sha256, a.owner_authorization_reference
        )
        server = ipc.AppendIPCServer(
            root / "s",
            nonce_dir,
            key,
            svc,
            policy_active=custody,
        )
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()

        def call(document, nonce=None):
            nonce = nonce or secrets.token_hex(16)
            stamp = int(time.time() * 1000)
            raw = chat._json_bytes(document)
            c = UnixHTTP(server._path)
            try:
                c.request(
                    "POST",
                    ipc.ROUTE,
                    body=raw,
                    headers={
                        "Content-Type": "application/json",
                        "X-ARC-Timestamp": str(stamp),
                        "X-ARC-Nonce": nonce,
                        "X-ARC-Signature": ipc.request_signature(
                            key, stamp, nonce, raw
                        ),
                    },
                )
                r = c.getresponse()
                b = r.read()
                if r.status == http.client.OK:
                    assert r.getheader(
                        "X-ARC-Response-Signature"
                    ) == ipc.response_signature(key, nonce, 200, b)
                    from src.modules.owner_manual_register import chat_ipc

                    assert r.getheader(
                        "X-ARC-Response-Signature"
                    ) != chat_ipc.response_signature(key, nonce, 200, b)
                import json

                return r.status, json.loads(b)
            finally:
                c.close()

        try:
            doc = {
                "schema": ipc.WIRE,
                "operation": "tender_create_append_only",
                "request": {
                    "correlation_id": "fixture",
                    "idempotency_key": "ipc-create",
                    "title": "Fixture",
                    "facts": {
                        "law": "44",
                        "reported_procedure_id": "12345",
                        "source_url": "https://example.invalid/card",
                    },
                },
                "subject": "arc-owner",
                "scopes": ["arc:write"],
                "policy_sha256": svc.authority.policy_sha256,
            }
            assert call({**doc, "approval": {}})[0] == 403
            assert call({**doc, "operation": "tender_create"})[0] == 403
            assert call({**doc, "policy_sha256": "0" * 64})[0] == 403
            assert not list(nonce_dir.iterdir())
            nonce = secrets.token_hex(16)
            code, out = call(doc, nonce)
            assert code == 200 and out["state"] == "COMMITTED_READBACK_PASS"
            assert call(doc, nonce)[0] == 403
            policy_file.unlink()  # explicit synthetic revocation
            assert call(doc)[0] == 403
            assert len(list(nonce_dir.iterdir())) == 1 and counts(sessions) == (
                1,
                1,
                0,
                0,
                1,
                0,
            )
        finally:
            server.shutdown()
            worker.join(timeout=5)
            server.server_close()


def test_noop_idempotency_claim_blocks_changed_body_without_domain_event(fixture):
    _, svc, sessions, _ = fixture
    d = create(svc)["data"]["deal_id"]
    assert (
        append(svc, "tender_add_missing", missing(d, 1, "fill", nmc_kopecks=123))[
            "state"
        ]
        == "COMMITTED_READBACK_PASS"
    )
    q = missing(d, 2, "noop-key", nmc_kopecks=123)
    a = append(svc, "tender_add_missing", q)
    assert a["state"] == "READBACK_PASS" and not a["data"]["replayed"]
    b = append(svc, "tender_add_missing", q)
    assert (
        b["state"] == "READBACK_PASS"
        and b["data"]["replayed"]
        and not b["data"]["event_ids"]
    )
    assert (
        append(
            svc, "tender_add_missing", missing(d, 2, "noop-key", notes="different body")
        )["state"]
        == "CONFLICT"
    )
    assert counts(sessions) == (1, 2, 0, 0, 3, 0)


def test_corrupt_analysis_event_chain_denies_new_occurrence(fixture):
    _, svc, sessions, _ = fixture
    d = create(svc)["data"]["deal_id"]
    q = _interpretation(d)
    assert (
        append(svc, "tender_analysis_add_unknown", q)["state"]
        == "COMMITTED_READBACK_PASS"
    )
    with sessions() as s, s.begin():
        ev = s.scalar(
            select(OwnerTenderAnalysisEvent).where(
                OwnerTenderAnalysisEvent.deal_id == d,
                OwnerTenderAnalysisEvent.revision == 1,
            )
        )
        assert ev.request["command"]["field_id"] == "domain.required"
        s.delete(ev)
        s.delete(
            s.get(OwnerTenderAnalysisField, ("arvectum", d, "domain.required", ""))
        )
    q.update(expected_revision=3, idempotency_key="gap-repair-denied")
    assert append(svc, "tender_analysis_add_unknown", q)["state"] == "CONFLICT"
    assert counts(sessions) == (1, 1, 2, 0, 2, 0)


def test_pre_policy_exact_historical_replay_no_new_backup_or_mutation(fixture):
    base, svc, sessions, _ = fixture
    d = create(svc)["data"]["deal_id"]
    old = chat.ChatTenderService(
        binding=base.binding,
        session_factory=sessions,
        catalog_raw=base.catalog_raw,
        clock=base.clock,
        authorize_write=base.authorize_write,
        source_documents=base.source_documents,
    )
    q = {
        "correlation_id": "old",
        "command": {
            "operation": "EDIT",
            "deal_id": d,
            "expected_revision": 1,
            "idempotency_key": "old-historical",
            "edit": {"notes": "historical"},
        },
    }
    original = protected(old, "tender_update", q)
    assert original["state"] == "COMMITTED_READBACK_PASS"
    replay = protected(base, "tender_update", q)
    assert replay["state"] == "COMMITTED_READBACK_PASS", replay
    assert (
        replay["data"]["replayed"]
        and replay["data"]["event_ids"] == original["data"]["event_ids"]
    )
    assert replay["data"]["preimage_backup"] == {"state": "HISTORICAL_UNAVAILABLE"}
    bad = deepcopy(q)
    bad["command"]["edit"]["notes"] = "changed"
    assert protected(base, "tender_update", bad)["state"] == "CONFLICT"
    assert counts(sessions) == (1, 2, 0, 0, 1, 0)


def test_analysis_validation_diagnostics_redacted_and_atomic(fixture):
    _base, svc, sessions, _engine = fixture
    d = create(svc)["data"]["deal_id"]
    baseline = counts(sessions)

    def denied_invalid(req, stage, code, **expected):
        result = append(svc, "tender_analysis_add_unknown", req)
        assert result["state"] == "INVALID_REQUEST", result
        diag = result["data"]["diagnostic"]
        assert diag["stage"] == stage and diag["code"] == code
        assert all(diag[k] == v for k, v in expected.items())
        assert counts(sessions) == baseline
        assert "secret-fixture" not in json.dumps(result)
        return diag

    req = _interpretation(d)
    req["interpretation"]["candidates"][0]["fact"]["value"] = "secret-fixture-value"
    denied_invalid(
        req,
        "INTERPRETATION_VALIDATION",
        "FIELD_VALUE_TYPE",
        candidate_index=0,
        field_id="domain.required",
        expected_kind="BOOLEAN",
    )
    req = _interpretation(d)
    req["interpretation"]["candidates"][1].pop("occurrence_evidence_id")
    denied_invalid(
        req,
        "INTERPRETATION_VALIDATION",
        "REPEATED_FIELD_NEEDS_OCCURRENCE",
        candidate_index=1,
        field_id="requirement_item.description",
        expected_kind="TEXT",
    )
    req = _interpretation(d)
    req["interpretation"]["candidates"][0]["occurrence_evidence_id"] = "x"
    denied_invalid(
        req,
        "INTERPRETATION_VALIDATION",
        "SCALAR_HAS_OCCURRENCE",
        candidate_index=0,
        field_id="domain.required",
    )
    req = _interpretation(d)
    req["interpretation"]["candidates"].append(
        deepcopy(req["interpretation"]["candidates"][0])
    )
    denied_invalid(
        req,
        "INTERPRETATION_VALIDATION",
        "DUPLICATE_FIELD_OCCURRENCE",
        candidate_index=3,
        field_id="domain.required",
    )
    req = _interpretation(d)
    req["interpretation"]["candidates"][0]["field_id"] = "secret_fixture.unknown"
    diag = denied_invalid(
        req, "INTERPRETATION_VALIDATION", "UNKNOWN_CATALOG_FIELD", candidate_index=0
    )
    assert "field_id" not in diag and "secret_fixture" not in json.dumps(diag)
    req = _interpretation(d)
    req["interpretation"]["candidates"][1]["secret-fixture-key"] = (
        "secret-fixture-value"
    )
    denied_invalid(
        req,
        "REQUEST_SCHEMA",
        "INVALID_REQUEST",
        error_type="extra_forbidden",
        candidate_index=1,
        schema_path=["interpretation", "candidates", 1, "<key>"],
    )
    req = _interpretation(d)
    req["interpretation"]["evidence_table"]["secret-fixture"] = {
        "document_id": "secret-fixture-doc",
        "locator": 123,
        "text_sha256": "b" * 64,
    }
    denied_invalid(
        req,
        "REQUEST_SCHEMA",
        "INVALID_REQUEST",
        error_type="string_type",
        schema_path=["interpretation", "evidence_table", "<key>", "locator"],
    )
    req = _interpretation(d)
    req["interpretation"]["evidence_table"]["x"]["text_sha256"] = "0" * 64
    result = append(svc, "tender_analysis_add_unknown", req)
    assert result["state"] == "DENIED" and result["data"] is None
    assert counts(sessions) == baseline
    # Same exact failed idempotency key was never durably claimed.
    result = append(svc, "tender_analysis_add_unknown", _interpretation(d))
    assert result["state"] == "COMMITTED_READBACK_PASS"
    assert counts(sessions) == (1, 1, 3, 0, 2, 0)


def test_prepared_reference_scope_expiry_atomic_replay(fixture, tmp_path):
    from datetime import timedelta

    from src.modules.owner_manual_register.append_schemas import AppendAnalysisRequest
    from src.modules.owner_manual_register.prepared_append import PreparedAppendCustody
    from src.modules.owner_manual_register.service import OwnerPrincipal

    base, initial, sessions, _ = fixture
    root = tmp_path.resolve() / "prepared"
    root.mkdir(mode=0o700)
    custody = PreparedAppendCustody(root)
    svc = OwnerAppendService(base, initial.authority, prepared_batches=custody)
    owner = OwnerPrincipal("arvectum", base.binding.actor_id, "owner")
    deal = create(svc)["data"]["deal_id"]
    raw = _interpretation(deal)
    req = AppendAnalysisRequest.model_validate_json(chat._json_bytes(raw))
    assert set(req.model_dump(mode="json")) == set(raw)
    baseline = counts(sessions)
    ref = custody.register(
        service=svc,
        owner=owner,
        request=req,
        now=NOW,
        expires_at=NOW + timedelta(hours=1),
    )
    assert counts(sessions) == baseline
    q = {k: v for k, v in raw.items() if k != "interpretation"} | {
        k: ref[k] for k in ("prepared_batch_id", "prepared_batch_sha256")
    }
    assert (
        append(
            svc, "tender_analysis_add_unknown", q | {"prepared_batch_sha256": "0" * 64}
        )["state"]
        == "DENIED"
    )
    assert (
        append(
            svc, "tender_analysis_add_unknown", q | {"idempotency_key": "wrong-key"}
        )["state"]
        == "DENIED"
    )
    assert (
        append(svc, "tender_analysis_add_unknown", q | {"expected_revision": 1})[
            "state"
        ]
        == "CONFLICT"
    )
    assert (
        append(
            svc,
            "tender_analysis_add_unknown",
            q | {"prepared_batch_id": "prepared:" + "0" * 32},
        )["state"]
        == "DENIED"
    )
    assert (
        append(
            svc,
            "tender_analysis_add_unknown",
            q | {"prepared_batch_id": "../../private.json"},
        )["state"]
        == "INVALID_REQUEST"
    )
    assert append(initial, "tender_analysis_add_unknown", q)["state"] == "DENIED"
    assert counts(sessions) == baseline
    path = root / (ref["prepared_batch_id"].removeprefix("prepared:") + ".json")
    original = path.read_bytes()
    # A correctly named, private file with altered bytes is not a valid packet.
    path.write_bytes(
        original.replace(
            b"Independent synthetic inference", b"Altered synthetic inference"
        )
    )
    assert append(svc, "tender_analysis_add_unknown", q)["state"] == "DENIED"
    assert counts(sessions) == baseline
    path.write_bytes(original)
    saved_source = base.source_documents
    base.source_documents = None
    assert append(svc, "tender_analysis_add_unknown", q)["state"] == "DENIED"
    assert counts(sessions) == baseline
    base.source_documents = saved_source
    base.clock = lambda: NOW + timedelta(hours=1)
    assert append(svc, "tender_analysis_add_unknown", q)["state"] == "DENIED"
    assert counts(sessions) == baseline
    base.clock = lambda: NOW
    result = append(svc, "tender_analysis_add_unknown", q)
    assert result["state"] == "COMMITTED_READBACK_PASS", result
    data = result["data"]
    manifest = data["prepared_manifest"]
    assert chat._sha(manifest) == q["prepared_batch_sha256"]
    assert manifest["schema"] == "ta.owner-prepared-append-manifest/1"
    assert manifest["targets"] == data["changed_fields"] and len(data["event_ids"]) == 3
    assert set(manifest) == {
        "schema",
        "batch_id",
        "deal_id",
        "expected_revision",
        "expected_registry_revision",
        "payload_sha256",
        "scope_sha256",
        "targets",
    }
    assert counts(sessions) == (1, 1, 3, 0, 2, 0)
    # Preserve synthetic artifact under a different name. Exact prior receipt
    # remains readable even expired and original registered name unavailable.
    path = root / (ref["prepared_batch_id"].removeprefix("prepared:") + ".json")
    path.rename(path.with_suffix(".retained"))
    base.clock = lambda: NOW + timedelta(hours=2)
    base.source_documents = None
    replay = append(svc, "tender_analysis_add_unknown", q)
    assert replay["state"] == "COMMITTED_READBACK_PASS" and replay["data"]["replayed"]
    assert replay["data"]["event_ids"] == data["event_ids"]
    assert replay["data"]["prepared_manifest"] == manifest
    assert (
        append(svc, "tender_analysis_add_unknown", q | {"expected_revision": 3})[
            "state"
        ]
        == "CONFLICT"
    )
    assert (
        append(
            svc, "tender_analysis_add_unknown", q | {"prepared_batch_sha256": "0" * 64}
        )["state"]
        == "CONFLICT"
    )
    assert counts(sessions) == (1, 1, 3, 0, 2, 0)


def test_prepared_registration_invalid_source_and_tenant_metadata(fixture, tmp_path):
    from datetime import timedelta

    from src.modules.owner_manual_register.append_schemas import AppendAnalysisRequest
    from src.modules.owner_manual_register.prepared_append import PreparedAppendCustody
    from src.modules.owner_manual_register.service import OwnerPrincipal

    base, initial, sessions, _ = fixture
    root = tmp_path.resolve() / "prepared"
    root.mkdir(mode=0o700)
    custody = PreparedAppendCustody(root)
    svc = OwnerAppendService(base, initial.authority, prepared_batches=custody)
    owner = OwnerPrincipal("arvectum", base.binding.actor_id, "owner")
    wrong_owner = OwnerPrincipal("sionika", base.binding.actor_id, "owner")
    deal = create(svc)["data"]["deal_id"]
    raw = _interpretation(deal)
    req = AppendAnalysisRequest.model_validate_json(chat._json_bytes(raw))
    baseline = counts(sessions)
    with pytest.raises(PermissionError):
        custody.register(
            service=svc,
            owner=wrong_owner,
            request=req,
            now=NOW,
            expires_at=NOW + timedelta(hours=1),
        )
    raw["interpretation"]["evidence_table"]["x"]["text_sha256"] = "0" * 64
    bad = AppendAnalysisRequest.model_validate_json(chat._json_bytes(raw))
    with pytest.raises(PermissionError):
        custody.register(
            service=svc,
            owner=owner,
            request=bad,
            now=NOW,
            expires_at=NOW + timedelta(hours=1),
        )
    with pytest.raises(ValueError):
        custody.register(
            service=svc,
            owner=owner,
            request=req,
            now=NOW,
            expires_at=NOW + timedelta(days=2),
        )
    assert not list(root.iterdir()) and counts(sessions) == baseline


def test_prepared_policy_predecessor_readback_only(fixture):
    from src.modules.owner_manual_register.append_policy import (
        LEGACY_APPEND_CATALOG_SHA256,
    )
    from src.modules.owner_manual_register.append_schemas import AppendAnalysisRequest
    from src.modules.owner_manual_register.chat_schemas import StructuredInterpretation

    base, current, sessions, _ = fixture
    # Same trusted owner scope. Simulate exact original policy before the
    # descriptor changed; existing direct serialization stays byte-identical.
    current_policy = {
        "schema": "tender.arc-append-policy/1",
        "subject": "arc-owner",
        "organization_id": "arvectum",
        "owner_actor_id": current.authority.actor_id,
        "analysis_catalog_sha256": base.catalog.sha256,
        "base_tool_catalog_sha256": chat._sha(tool_catalog()),
        "append_tool_catalog_sha256": chat._sha(append_tool_catalog()),
        "operations": sorted(APPEND_REQUEST_TYPES),
        "owner_authorization_reference": "synthetic-approved-scope",
    }
    raw = chat._json_bytes(current_policy) + b"\n"
    legacy_raw = (
        chat._json_bytes(
            {
                **current_policy,
                "append_tool_catalog_sha256": LEGACY_APPEND_CATALOG_SHA256,
            }
        )
        + b"\n"
    )
    legacy_sha = hashlib.sha256(legacy_raw).hexdigest()
    old_authority = AppendOnlyAuthority(
        current.authority.subject,
        current.authority.organization_id,
        current.authority.actor_id,
        current.authority.catalog_sha256,
        legacy_sha,
        current.authority.owner_authorization_reference,
    )
    old = OwnerAppendService(base, old_authority)
    initial = create(old)
    deal = initial["data"]["deal_id"]
    request = _interpretation(deal)
    direct = AppendAnalysisRequest.model_validate_json(chat._json_bytes(request))
    old_serialized = {
        **{k: v for k, v in request.items() if k != "interpretation"},
        "interpretation": StructuredInterpretation.model_validate_json(
            chat._json_bytes(request["interpretation"])
        ).model_dump(mode="json"),
    }
    assert direct.model_dump(mode="json") == old_serialized
    original = append(old, "tender_analysis_add_unknown", request)
    assert original["state"] == "COMMITTED_READBACK_PASS"
    new_authority = AppendOnlyAuthority.from_reviewed_policy(
        raw,
        expected_sha256=hashlib.sha256(raw).hexdigest(),
        verified_owner_reference=current.authority.owner_authorization_reference,
        historical_policy_raw=legacy_raw,
        historical_policy_sha256=legacy_sha,
    )
    svc = OwnerAppendService(base, new_authority)
    baseline = counts(sessions)
    replay = append(svc, "tender_analysis_add_unknown", request)
    assert replay["state"] == "COMMITTED_READBACK_PASS" and replay["data"]["replayed"]
    assert replay["data"]["event_ids"] == original["data"]["event_ids"]
    assert create(svc)["data"]["replayed"]
    assert (
        append(svc, "tender_analysis_add_unknown", request | {"expected_revision": 3})[
            "state"
        ]
        == "CONFLICT"
    )
    changed = deepcopy(request)
    changed["interpretation"]["candidates"][0]["note"] = "changed body"
    assert append(svc, "tender_analysis_add_unknown", changed)["state"] == "CONFLICT"
    assert (
        append(
            svc,
            "tender_analysis_add_unknown",
            request | {"idempotency_key": "new-old-policy-key"},
            pin=legacy_sha,
        )["state"]
        == "DENIED"
    )
    foreign = chat.VerifiedTransportPrincipal("foreign", frozenset({"arc:write"}))
    assert (
        append(svc, "tender_analysis_add_unknown", request, principal=foreign)["state"]
        == "DENIED"
    )
    assert counts(sessions) == baseline
    # Mismatched old actor cannot be admitted for historical readback.
    wrong = (
        chat._json_bytes(
            {
                **current_policy,
                "append_tool_catalog_sha256": LEGACY_APPEND_CATALOG_SHA256,
                "owner_actor_id": "foreign",
            }
        )
        + b"\n"
    )
    with pytest.raises(PermissionError):
        AppendOnlyAuthority.from_reviewed_policy(
            raw,
            expected_sha256=hashlib.sha256(raw).hexdigest(),
            verified_owner_reference=current.authority.owner_authorization_reference,
            historical_policy_raw=wrong,
            historical_policy_sha256=hashlib.sha256(wrong).hexdigest(),
        )
