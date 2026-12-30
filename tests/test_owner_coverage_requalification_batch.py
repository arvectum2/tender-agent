"""Disposable SQLite only: exact approved batch via existing coverage writer."""

import hashlib

import pytest

from src.modules.owner_manual_register import analysis_service as analysis
from src.modules.owner_manual_register import chat_service as chat
from src.modules.owner_manual_register.chat_service import _json_bytes, _sha
from src.modules.owner_manual_register.coverage_models import OwnerCoverageReceipt
from src.modules.owner_manual_register.coverage_receipt_readback import (
    CoverageReceiptExpectation,
    CoverageReceiptReadRequest,
    get_coverage_receipt_readback,
    ordered_coverage_receipt_digest,
)
from src.modules.owner_manual_register.coverage_requalification import (
    plan_authorized_requalification,
    verify_committed_historical_review,
)
from src.modules.owner_manual_register.coverage_requalification_batch import (
    RequalificationBatchManifest,
    stage_requalification_batch,
)
from src.modules.owner_manual_register.coverage_service import (
    CoverageCommand,
    _field_target,
    apply_coverage_review,
)
from src.modules.owner_manual_register.models import OwnerManualTenderEvent
from src.modules.owner_manual_register.positive_review_custody import (
    PositiveReviewRecord,
    PositiveReviewResolver,
)
from src.modules.owner_manual_register.service import OwnerPrincipal, RegisterConflict
from tests.test_owner_analysis_coverage import NOW
from tests.test_owner_chat_service import call, count, create_request, update
from tests.test_owner_chat_service import fixture as chat_fixture  # noqa: F401
from tests.test_owner_positive_review_custody import INDEX, REV, record

OWNER = OwnerPrincipal("arvectum", "owner-fixture", "owner")
FIELDS = ("domain.required", "hosting.required")


def persist(root, item):
    raw = _json_bytes(item.model_dump(mode="json", by_alias=True)) + b"\n"
    pin = hashlib.sha256(raw).hexdigest()
    p = root / (pin + ".json")
    p.write_bytes(raw)
    p.chmod(0o600)
    return pin, raw


def resolver_for(root, records, active):
    return PositiveReviewResolver(
        OWNER,
        root,
        tuple(records),
        lambda who, item, pin, now: (
            active["grant"] and who == OWNER and records.get(pin) == item
        ),
        lambda *args: INDEX,
        lambda *_: active["source"],
        lambda: NOW,
    )


@pytest.fixture
def batch_fixture(request, tmp_path):
    base, sessions = request.getfixturevalue("chat_fixture")
    catalog = base.catalog
    OwnerCoverageReceipt.__table__.create(sessions.kw["bind"])
    r = call(base, "tender_create", create_request(number="1" * 19))
    assert r["state"] == "COMMITTED_READBACK_PASS"
    deal = r["data"]["deal_id"]
    old_root = tmp_path / "old"
    old_root.mkdir(mode=0o700)
    new_root = tmp_path / "new"
    new_root.mkdir(mode=0o700)
    with sessions() as se:
        old_tender = chat._get(se, OWNER, deal)
        old_snapshot = analysis.get_analysis(se, OWNER, deal, catalog=catalog)
    records = {}
    old_raw = {}
    prior = []
    for fid in FIELDS:
        row = next(f for f in old_snapshot["fields"] if f["field_id"] == fid)
        t, fact = _field_target(OWNER, old_snapshot, row)
        item = PositiveReviewRecord.model_validate(
            {
                **record(fact, "QUALIFIED_CONDITION_FOUND").model_dump(
                    mode="json", by_alias=True
                ),
                "target": t.model_dump(mode="json"),
            }
        )
        pin, raw = persist(old_root, item)
        records[pin] = item
        old_raw[pin] = raw
    flags = {"grant": True, "source": True}
    old_resolver = resolver_for(old_root, records, flags)
    for i, (pin, item) in enumerate(records.items()):
        with sessions.begin() as se:
            result = apply_coverage_review(
                se,
                OWNER,
                CoverageCommand(
                    target=item.target,
                    expected_coverage_revision=i,
                    idempotency_key="old-" + str(i),
                    review_receipt_sha256=pin,
                ),
                catalog=catalog,
                now=NOW,
                authorize_review=lambda *_: True,
                resolve_review=old_resolver.resolve_review,
                verify_receipt=old_resolver.verify_receipt,
                qualify_refs=old_resolver.qualify_refs,
                source_current=old_resolver.source_current,
            )
            prior.append(result["receipt"]["receipt_sha256"])
    assert (
        update(base, deal, 1, "submit", "RECORD_SUBMITTED", submit={})["state"]
        == "COMMITTED_READBACK_PASS"
    )
    with sessions() as se:
        current_tender = chat._get(se, OWNER, deal)
        current_snapshot = analysis.get_analysis(se, OWNER, deal, catalog=catalog)

    def make_args(session, pin, cov):
        fresh_tender = chat._get(session, OWNER, deal)
        fresh_snapshot = analysis.get_analysis(session, OWNER, deal, catalog=catalog)

        def verify_preimages(who, old, fresh, pins, now):
            old_field = next(
                f for f in old_snapshot["fields"] if f["field_id"] == old.field_id
            )
            cur_field = next(
                f for f in current_snapshot["fields"] if f["field_id"] == fresh.field_id
            )
            return (
                who == OWNER
                and pins.old_tender_sha256 == _sha(old_tender)
                and pins.current_tender_sha256 == _sha(current_tender)
                and pins.old_snapshot_sha256 == _sha(old_snapshot)
                and pins.current_snapshot_sha256 == _sha(current_snapshot)
                and pins.old_field_sha256 == _sha(old_field)
                and pins.current_field_sha256 == _sha(cur_field)
            )

        def old_committed(who, item, digest, cov_digest, when):
            return verify_committed_historical_review(
                session,
                who,
                item,
                digest,
                cov_digest,
                verify_historical_admission=old_resolver.verify_admission,
                now=when,
            )

        return {
            "owner": OWNER,
            "receipt_raw": old_raw[pin],
            "receipt_sha256": pin,
            "historical_coverage_receipt_sha256": cov,
            "old_tender": old_tender,
            "old_snapshot": old_snapshot,
            "current_tender": fresh_tender,
            "current_snapshot": fresh_snapshot,
            "catalog": catalog,
            "now": NOW,
            "historical_commit_verified": old_committed,
            "verify_readback_preimages": verify_preimages,
            "source_current": lambda *_: flags["source"],
            "source_index": lambda *_: INDEX,
        }

    new_records = {}
    rows = []
    with sessions() as se:
        for (pin, item), cov in zip(records.items(), prior, strict=True):
            plan = plan_authorized_requalification(**make_args(se, pin, cov))
            assert plan["state"] == "UNCHANGED_REQUIRES_AUTHORIZED_REQUALIFICATION"
            new = PositiveReviewRecord.model_validate(
                {
                    **item.model_dump(mode="json", by_alias=True),
                    "target": plan["proposed_target"],
                    "field_review_plan_sha256": plan["requalification_plan_sha256"],
                    "source_admission_sha256": "3" * 64,
                    "independent_acceptance_sha256": "2" * 64,
                    "owner_authorization_sha256": "1" * 64,
                }
            )
            new_pin, _ = persist(new_root, new)
            new_records[new_pin] = new
            rows.append(
                {
                    "target": new.target.model_dump(mode="json"),
                    "historical_review_sha256": pin,
                    "historical_coverage_receipt_sha256": cov,
                    "old_field_sha256": plan["old_field_sha256"],
                    "current_field_sha256": plan["current_field_sha256"],
                    "field_plan_sha256": plan["requalification_plan_sha256"],
                    "new_review_sha256": new_pin,
                }
            )
    manifest = RequalificationBatchManifest(
        schema="ta.owner-coverage-requalification-batch/1",
        organization_id="arvectum",
        deal_id=deal,
        catalog_sha256=catalog.sha256,
        source_revision=REV,
        expected_registry_revision=2,
        expected_analysis_revision=0,
        expected_coverage_revision=2,
        historical_stream_receipt_sha256s=prior,
        inactive_plan_sha256="4" * 64,
        source_candidate_acceptance_sha256="5" * 64,
        bundle_independent_acceptance_sha256="2" * 64,
        owner_authorization_sha256="1" * 64,
        current_source_admission_sha256="3" * 64,
        rows=rows,
    )
    new_resolver = resolver_for(new_root, new_records, flags)
    manifest_sha = _sha(manifest.model_dump(mode="json", by_alias=True))

    def authorize_batch(who, m, digest, when):
        return (
            who == OWNER and m == manifest and digest == manifest_sha and flags["grant"]
        )

    def compose(se, who, m, row, when):
        assert who == OWNER and m == manifest
        return make_args(
            se, row.historical_review_sha256, row.historical_coverage_receipt_sha256
        )

    return {
        "sessions": sessions,
        "catalog": catalog,
        "manifest": manifest,
        "now": NOW,
        "resolver": new_resolver,
        "authorize_batch": authorize_batch,
        "authorize_review": lambda *_: flags["grant"],
        "compose_plan_inputs": compose,
        "current": current_snapshot,
        "flags": flags,
    }


def stage(session, f, **changes):
    args = {k: v for k, v in f.items() if k not in ("sessions", "current", "flags")}
    return stage_requalification_batch(session, OWNER, **(args | changes))


def test_batch_stage_then_outer_commit_exact_new_stream(batch_fixture):
    f = batch_fixture
    with f["sessions"].begin() as se:
        se.connection().exec_driver_sql("BEGIN")  # SQLite disposable outer transaction
        out = stage(se, f)
        assert (
            out["state"] == "STAGED_AWAIT_OUTER_COMMIT_AND_READBACK"
            and not out["committed"]
        )
        assert out["coverage_revision"] == 4 and out["receipt_count"] == 4
    m = f["manifest"]
    hashes = m.historical_stream_receipt_sha256s + out["new_receipt_sha256s"]
    expectation = CoverageReceiptExpectation(
        registry_revision=2,
        analysis_revision=0,
        coverage_revision=4,
        receipt_count=4,
        ordered_receipt_chain_sha256=ordered_coverage_receipt_digest(m.deal_id, hashes),
    )
    with f["sessions"]() as se:
        current = get_coverage_receipt_readback(
            se,
            OWNER,
            CoverageReceiptReadRequest(
                correlation_id="r", deal_id=m.deal_id, expectation=expectation
            ),
            catalog=f["catalog"],
            now=NOW,
        )
        assert current["expectation_state"] == "EXACT_MATCH"
        assert (
            analysis.get_analysis(se, OWNER, m.deal_id, catalog=f["catalog"])
            == f["current"]
        )
    assert count(f["sessions"], OwnerCoverageReceipt) == 4
    assert count(f["sessions"], OwnerManualTenderEvent) == 2
    with f["sessions"].begin() as se, pytest.raises(RegisterConflict):
        stage(se, f)
    assert count(f["sessions"], OwnerCoverageReceipt) == 4


def test_all_prevalidated_before_any_stage_denial(batch_fixture, monkeypatch):
    from src.modules.owner_manual_register import (
        coverage_requalification_batch as module,
    )

    f = batch_fixture

    def must_not_write(*args, **kwargs):
        pytest.fail("stage attempted before complete authorization")

    monkeypatch.setattr(module, "apply_coverage_review", must_not_write)
    calls = []

    def deny_second(*args):
        calls.append(1)
        return len(calls) == 1

    with f["sessions"].begin() as se:
        se.connection().exec_driver_sql("BEGIN")
        with pytest.raises(RegisterConflict):
            stage(se, f, authorize_review=deny_second)
    assert count(f["sessions"], OwnerCoverageReceipt) == 2


def test_mid_stage_failure_rolls_back_savepoint_even_caught(batch_fixture, monkeypatch):
    from src.modules.owner_manual_register import (
        coverage_requalification_batch as module,
    )

    f = batch_fixture
    real = module.apply_coverage_review
    calls = []

    def fail_second(*args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise RegisterConflict("injected second row failure")
        return real(*args, **kwargs)

    monkeypatch.setattr(module, "apply_coverage_review", fail_second)
    with f["sessions"].begin() as se:
        se.connection().exec_driver_sql("BEGIN")
        with pytest.raises(RegisterConflict):
            stage(se, f)
        # Intentionally catch error and let outer transaction commit:
        # the coordinator's savepoint must have removed the entire partial batch.
    assert calls == [1, 1] and count(f["sessions"], OwnerCoverageReceipt) == 2


def test_exact_owner_bundle_no_prior_grant(batch_fixture):
    f = batch_fixture
    with f["sessions"].begin() as se, pytest.raises(PermissionError):
        stage(se, f, authorize_batch=lambda *_: False)
    assert count(f["sessions"], OwnerCoverageReceipt) == 2


def test_caller_can_rollback_whole_stage_after_success(batch_fixture):
    f = batch_fixture
    with f["sessions"]() as se, se.begin():
        se.connection().exec_driver_sql("BEGIN")
        out = stage(se, f)
        assert not out["committed"] and out["coverage_revision"] == 4
        se.rollback()
    assert count(f["sessions"], OwnerCoverageReceipt) == 2


def test_manifest_absent_exact_historical_restore_prior_field_guard(batch_fixture):
    f = batch_fixture
    m = f["manifest"]
    # Changed target pins may not be relabelled unchanged, even during typed parse.
    raw = m.model_dump(mode="json", by_alias=True)
    raw["rows"][0]["current_field_sha256"] = "0" * 64
    with pytest.raises(ValueError):
        RequalificationBatchManifest.model_validate(raw)
    # Duplicate old coverage receipt pin cannot be used for different fields.
    raw = m.model_dump(mode="json", by_alias=True)
    raw["rows"][1]["historical_coverage_receipt_sha256"] = raw["rows"][0][
        "historical_coverage_receipt_sha256"
    ]
    with pytest.raises(ValueError):
        RequalificationBatchManifest.model_validate(raw)
    assert count(f["sessions"], OwnerCoverageReceipt) == 2


def test_stale_manifest_revision_held_before_composing_any_row(batch_fixture):
    f = batch_fixture
    m = f["manifest"]
    raw = m.model_dump(mode="json", by_alias=True)
    raw["expected_registry_revision"] = 3
    for row in raw["rows"]:
        row["target"]["registry_revision"] = 3
    stale = RequalificationBatchManifest.model_validate(raw)

    def forbidden_compose(*args):
        pytest.fail("stale registry should not reach composition")

    with f["sessions"].begin() as se, pytest.raises(RegisterConflict):
        stage(
            se,
            f,
            manifest=stale,
            authorize_batch=lambda *_: True,
            compose_plan_inputs=forbidden_compose,
        )
    assert count(f["sessions"], OwnerCoverageReceipt) == 2


def test_manifest_independent_authority_pin_reuse_held(batch_fixture):
    f = batch_fixture
    raw = f["manifest"].model_dump(mode="json", by_alias=True)
    raw["owner_authorization_sha256"] = raw["bundle_independent_acceptance_sha256"]
    with pytest.raises(ValueError):
        RequalificationBatchManifest.model_validate(raw)
    assert count(f["sessions"], OwnerCoverageReceipt) == 2
