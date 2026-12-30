import hashlib
from copy import deepcopy
from dataclasses import replace

import pytest

from src.modules.owner_manual_register.analysis_schemas import FactValue
from src.modules.owner_manual_register.analysis_service import _field_view
from src.modules.owner_manual_register.chat_service import _json_bytes
from src.modules.owner_manual_register.coverage_requalification import (
    compare_historical_positive,
    plan_authorized_requalification,
)
from tests.test_owner_analysis_coverage import CATALOG, NOW, OWNER
from tests.test_owner_chat_service import fixture as chat_fixture  # noqa: F401
from tests.test_owner_coverage_stream import stream as coverage_fixture  # noqa: F401
from tests.test_owner_positive_review_custody import INDEX, KEY, record


def fixture():
    item = record(FactValue(state="UNKNOWN"), "QUALIFIED_CONDITION_FOUND")
    raw = _json_bytes(item.model_dump(mode="json", by_alias=True)) + b"\n"
    old = {
        "organization_id": "arvectum",
        "deal_id": item.target.deal_id,
        "revision": 1,
        "archived": False,
        "source": "OWNER_REPORTED",
        "reported_procedure_id": item.procedure_id,
        "law": "44",
        "reported_lot": None,
        "title": "Fixture procurement",
        "customer_name": "Fixture buyer",
        "nmc_kopecks": 10000,
        "currency": "RUB",
        "source_url": "https://example.test/proc",
        "reported_eis_url": None,
        "reported_etp_url": None,
        "reported_source": None,
        "service_kind": "WEB_MAINTENANCE",
        "identity": {
            "manual_id": "test",
            "lot_confirmed": False,
            "native_id": None,
            "namespace": None,
            "authority_id": None,
            "lot_id": None,
        },
    }
    old_snap = {
        "deal_id": item.target.deal_id,
        "catalog_sha256": CATALOG.sha256,
        "catalog_version": CATALOG.version,
        "registry_revision": 1,
        "analysis_revision": 9,
        "fields": [_field_view(CATALOG.lookup(item.target.field_id, None))],
    }
    return {
        "receipt_raw": raw,
        "receipt_sha256": hashlib.sha256(raw).hexdigest(),
        "historical_coverage_receipt_sha256": "f" * 64,
        "old_tender": old,
        "old_snapshot": old_snap,
        "current_tender": {**deepcopy(old), "revision": 2},
        "current_snapshot": {
            **deepcopy(old_snap),
            "registry_revision": 2,
            "analysis_revision": 10,
        },
        "catalog": CATALOG,
        "source_index": deepcopy(INDEX),
        "now": NOW,
    }


def test_unchanged_requalified_but_no_new_authority():
    f = fixture()
    old = deepcopy(f, {id(CATALOG): CATALOG})
    out = compare_historical_positive(**f)
    assert out["state"] == "UNCHANGED_REQUIRES_AUTHORIZED_REQUALIFICATION"
    assert out["old_field_sha256"] == out["current_field_sha256"]
    assert out["proposed_target"]["registry_revision"] == 2
    assert out["proposed_target"]["analysis_revision"] == 10
    assert out["source_refs_requalified"]
    assert (
        not out["historical_authorization_verified"]
        and not out["new_review_authorized"]
    )
    assert not out["mutation_performed"] and f == old


def test_analysis_only_existing_compatible_no_duplicate_target():
    f = fixture()
    f["current_snapshot"]["registry_revision"] = 1
    f["current_tender"]["revision"] = 1
    out = compare_historical_positive(**f)
    assert out["state"] == "EXISTING_FIELD_REVIEW_COMPATIBLE_BY_STOCK_POLICY"
    assert out["proposed_target"] is None


def test_changed_away_and_back_revision_not_identical():
    f = fixture()
    f["current_snapshot"]["fields"][0]["updated_revision"] = 10
    out = compare_historical_positive(**f)
    assert out["state"] == "HISTORICAL_FIELD_CHANGED_REQUIRES_NEW_SEMANTIC_REVIEW"
    assert out["proposed_target"] is None


def test_different_original_line_not_requalified():
    f = fixture()
    f["source_index"][("doc", "p:1", "0" * 64)] = f["source_index"].pop(KEY)
    out = compare_historical_positive(**f)
    assert (
        out["state"] == "SOURCE_REFERENCES_NOT_REQUALIFIED"
        and out["proposed_target"] is None
    )


@pytest.mark.parametrize(
    "case", ["tampered", "wrong_old_rev", "wrong_source", "missing_lot", "wrong_manual"]
)
def test_preimage_scope_fail_closed(case):
    f = fixture()
    if case == "tampered":
        f["receipt_raw"] += b" "
    elif case == "wrong_old_rev":
        f["old_snapshot"]["registry_revision"] = 2
        f["old_tender"]["revision"] = 2
    elif case == "wrong_source":
        f["current_tender"]["reported_procedure_id"] = "2" * 19
    elif case == "missing_lot":
        del f["current_tender"]["identity"]["lot_id"]
    else:
        f["current_tender"]["identity"]["manual_id"] = "other"
    with pytest.raises((ValueError, PermissionError)):
        compare_historical_positive(**f)


def authorized_fixture():
    f = fixture()
    idx = f.pop("source_index")
    authorization = {
        "historical_commit_verified": lambda *args: True,
        "verify_readback_preimages": lambda *args: True,
        "source_current": lambda *args: True,
        "source_index": lambda *args: idx,
    }
    return {**f, **authorization, "owner": OWNER}


def test_canonical_owner_and_current_source_rechecked():
    f = authorized_fixture()
    out = plan_authorized_requalification(**f)
    assert (
        out["historical_authorization_verified"] and out["readback_preimages_verified"]
    )
    assert not out["new_review_authorized"]
    for owner in (
        replace(OWNER, actor_id="wrong"),
        replace(OWNER, organization_id="sionika"),
        replace(OWNER, role="reader"),
    ):
        with pytest.raises(PermissionError):
            plan_authorized_requalification(**{**f, "owner": owner})
    for key in (
        "historical_commit_verified",
        "verify_readback_preimages",
        "source_current",
    ):
        calls = []

        def revoke(*args, calls=calls):
            calls.append(1)
            return len(calls) == 1

        with pytest.raises(PermissionError):
            plan_authorized_requalification(**{**f, key: revoke})


def test_no_historical_grant_no_plan():
    f = authorized_fixture()
    with pytest.raises(PermissionError):
        plan_authorized_requalification(
            **{**f, "historical_commit_verified": lambda *args: False}
        )


def test_historical_canonical_stream_read_only(request, tmp_path):
    from src.modules.owner_manual_register import analysis_service as analysis
    from src.modules.owner_manual_register.coverage_models import OwnerCoverageReceipt
    from src.modules.owner_manual_register.coverage_requalification import (
        verify_committed_historical_review,
    )
    from src.modules.owner_manual_register.coverage_service import (
        CoverageCommand,
        _field_target,
        apply_coverage_review,
    )
    from src.modules.owner_manual_register.positive_review_custody import (
        PositiveReviewRecord,
        PositiveReviewResolver,
    )
    from src.modules.owner_manual_register.service import OwnerPrincipal
    from tests.test_owner_chat_service import count

    base, sessions, deal, *_ = request.getfixturevalue("coverage_fixture")
    owner = OwnerPrincipal("arvectum", "owner-fixture", "owner")
    with sessions() as se:
        snap = analysis.get_analysis(se, owner, deal, catalog=base.catalog)
        target, fact = _field_target(
            owner,
            snap,
            next(f for f in snap["fields"] if f["field_id"] == "domain.required"),
        )
    item = PositiveReviewRecord.model_validate(
        {
            **record(fact, "QUALIFIED_CONDITION_FOUND").model_dump(
                mode="json", by_alias=True
            ),
            "target": target.model_dump(mode="json"),
        }
    )
    raw = _json_bytes(item.model_dump(mode="json", by_alias=True)) + b"\n"
    pin = hashlib.sha256(raw).hexdigest()
    tmp_path.chmod(0o700)
    p = tmp_path / (pin + ".json")
    p.write_bytes(raw)
    p.chmod(0o600)
    resolver = PositiveReviewResolver(
        owner,
        tmp_path,
        (pin,),
        lambda *_: True,
        lambda *args: INDEX,
        lambda *_: True,
        lambda: NOW,
    )
    cmd = CoverageCommand(
        target=target,
        expected_coverage_revision=0,
        idempotency_key="positive-historical-test",
        review_receipt_sha256=pin,
    )
    with sessions.begin() as se:
        result = apply_coverage_review(
            se,
            owner,
            cmd,
            catalog=base.catalog,
            now=NOW,
            authorize_review=lambda *_: True,
            resolve_review=resolver.resolve_review,
            verify_receipt=resolver.verify_receipt,
            qualify_refs=resolver.qualify_refs,
            source_current=resolver.source_current,
        )
    cov = result["receipt"]["receipt_sha256"]
    before = count(sessions, OwnerCoverageReceipt)
    with sessions() as se:
        assert verify_committed_historical_review(
            se,
            owner,
            item,
            pin,
            cov,
            verify_historical_admission=lambda *_: True,
            now=NOW,
        )
        for wrong_pin, grant in (("0" * 64, True), (cov, False)):
            with pytest.raises(PermissionError):
                verify_committed_historical_review(
                    se,
                    owner,
                    item,
                    pin,
                    wrong_pin,
                    verify_historical_admission=lambda *_, grant=grant: grant,
                    now=NOW,
                )
    assert count(sessions, OwnerCoverageReceipt) == before == 1


def synthetic_new_admitted():
    from src.modules.owner_manual_register.positive_review_custody import (
        PositiveReviewRecord,
    )

    f = authorized_fixture()
    plan = plan_authorized_requalification(**f)
    old = record(FactValue(state="UNKNOWN"), "QUALIFIED_CONDITION_FOUND")
    new = PositiveReviewRecord.model_validate(
        {
            **old.model_dump(mode="json", by_alias=True),
            "target": plan["proposed_target"],
            "field_review_plan_sha256": plan["requalification_plan_sha256"],
            "owner_authorization_sha256": "1" * 64,
            "independent_acceptance_sha256": "2" * 64,
        }
    )
    return f, old, new


def check_new(f, new, verify=lambda *_: True):
    from src.modules.owner_manual_register.coverage_requalification import (
        check_requalified_receipt,
    )

    raw = _json_bytes(new.model_dump(mode="json", by_alias=True)) + b"\n"
    return check_requalified_receipt(
        new_receipt_raw=raw,
        new_receipt_sha256=hashlib.sha256(raw).hexdigest(),
        verify_new_admission=verify,
        plan_inputs=f,
    )


def test_separately_admitted_new_review_exact_plan_still_no_write():
    f, _, new = synthetic_new_admitted()
    out = check_new(f, new)
    assert (
        out["new_receipt_admission_verified"]
        and not out["write_authorized"]
        and not out["mutation_performed"]
    )


@pytest.mark.parametrize(
    "change",
    ["old_approval", "old_acceptance", "old_plan", "condition", "mapped_source"],
)
def test_no_reusing_old_approval_or_silent_semantic_change(change):
    f, old, new = synthetic_new_admitted()
    changes = {
        "old_approval": {"owner_authorization_sha256": old.owner_authorization_sha256},
        "old_acceptance": {
            "independent_acceptance_sha256": old.independent_acceptance_sha256
        },
        "old_plan": {"field_review_plan_sha256": old.field_review_plan_sha256},
        "condition": {"condition_summary": "Измененное условие."},
        "mapped_source": {"mapping_review_sha256": "3" * 64},
    }[change]
    with pytest.raises(PermissionError):
        check_new(f, new.model_copy(update=changes))


def test_new_admission_must_be_independently_verified_before_and_after():
    f, _, new = synthetic_new_admitted()
    calls = []

    def revoke(*args):
        calls.append(1)
        return len(calls) == 1

    with pytest.raises(PermissionError):
        check_new(f, new, verify=revoke)


@pytest.mark.parametrize(
    "key,value",
    [
        ("nmc_kopecks", 123),
        ("title", "A different scope"),
        ("customer_name", "Other customer"),
        ("source_url", "https://example.test/other"),
    ],
)
def test_source_sensitive_registry_change_holds_even_for_identical_field(key, value):
    f = fixture()
    f["current_tender"][key] = value
    with pytest.raises(PermissionError):
        compare_historical_positive(**f)


def test_required_independent_exact_readback_preimage_callback():
    from src.modules.owner_manual_register.chat_service import _sha

    f = authorized_fixture()
    expected_old = _sha(f["old_snapshot"])
    expected_current = _sha(f["current_snapshot"])
    calls = []

    def verifier(owner, old, fresh, pins, now):
        calls.append(pins)
        assert (
            owner == OWNER
            and old.registry_revision == 1
            and fresh.registry_revision == 2
        )
        assert pins.old_tender_sha256 == _sha(f["old_tender"])
        assert pins.current_tender_sha256 == _sha(f["current_tender"])
        assert (
            pins.old_addresses == pins.current_addresses == (("domain.required", None),)
        )
        return (
            pins.old_snapshot_sha256 == expected_old
            and pins.current_snapshot_sha256 == expected_current
        )

    f["verify_readback_preimages"] = verifier
    out = plan_authorized_requalification(**f)
    assert len(calls) == 2 and calls[0] == calls[1]
    assert out["readback_preimages_verified"]
    f["current_snapshot"]["untrusted_extra"] = "tampered"
    with pytest.raises(PermissionError):
        plan_authorized_requalification(**f)
    f.pop("verify_readback_preimages")
    with pytest.raises(TypeError):
        plan_authorized_requalification(**f)


def test_readback_mutation_by_callback_held_even_if_callback_true():
    f = authorized_fixture()

    def mutate(*args):
        f["current_snapshot"]["untrusted_extra"] = "callback modified"
        return True

    f["verify_readback_preimages"] = mutate
    with pytest.raises(PermissionError):
        plan_authorized_requalification(**f)
