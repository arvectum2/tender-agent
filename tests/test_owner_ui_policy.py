"""Authenticated owner UI transaction policy; no simulated ARC grant."""

import pytest
from sqlalchemy import func, select

from src.modules.owner_manual_register import chat_service as chat
from src.modules.owner_manual_register import owner_ui_policy as ui
from src.modules.owner_manual_register.analysis_models import OwnerTenderAnalysisEvent
from src.modules.owner_manual_register.analysis_schemas import AnalysisCommand
from src.modules.owner_manual_register.models import (
    OwnerContractHandoff,
    OwnerManualTenderEvent,
)
from src.modules.owner_manual_register.mutation_models import (
    OwnerMutationPreimage,
    OwnerMutationReceipt,
)
from src.modules.owner_manual_register.schemas import Command
from src.modules.owner_manual_register.service import OwnerPrincipal, RegisterConflict
from tests.test_owner_append_policy import fixture  # noqa: F401
from tests.test_owner_chat_service import NOW

OWNER = OwnerPrincipal("arvectum", "fixture-owner", "owner")


def registry(base, svc, sessions, raw, *, append=False):
    c = Command.model_validate_json(chat._json_bytes(raw))
    with sessions() as s, s.begin():
        staged = ui.stage_owner_ui_registry(
            s,
            OWNER,
            c,
            catalog=base.catalog,
            clock=NOW,
            append_missing=append,
            append_authority=svc.authority,
        )
    with sessions() as s, s.begin():
        result = ui.verify_owner_ui_readback(s, OWNER, staged, base.catalog)
    return result, staged


def create(base, svc, sessions):
    return registry(
        base,
        svc,
        sessions,
        {
            "operation": "CREATE",
            "expected_revision": 0,
            "idempotency_key": "ui-create",
            "create": {
                "title": "Owner UI fixture",
                "facts": {
                    "identity": {"manual_id": "fixture-ui"},
                    "law": "44",
                    "service_kind": "WEB_MAINTENANCE",
                    "reported_procedure_id": "12345",
                },
            },
        },
    )[0]


def edit(d, rev, key, fields):
    return {
        "operation": "EDIT",
        "deal_id": d,
        "expected_revision": rev,
        "idempotency_key": key,
        "correction_reason": "fixture owner action",
        "edit": fields,
    }


def test_direct_owner_create_fill_protected_replace_and_noop(fixture):  # noqa: F811 - imported pytest fixture
    base, svc, sessions, _ = fixture
    created = create(base, svc, sessions)
    d = created["deal_id"]
    assert created["change_kind"] == "CREATE" and created["preimage_backup"] == {
        "state": "NOT_REQUIRED"
    }
    a, _ = registry(
        base, svc, sessions, edit(d, 1, "fill", {"notes": "first"}), append=True
    )
    assert a["change_kind"] == "FILL_MISSING" and a["preimage_backup"] == {
        "state": "NOT_REQUIRED"
    }
    b, _ = registry(
        base, svc, sessions, edit(d, 2, "no-op", {"notes": "first"}), append=True
    )
    assert b["change_kind"] == "NO_CHANGE" and not b["event_ids"]
    assert registry(
        base, svc, sessions, edit(d, 2, "no-op", {"notes": "first"}), append=True
    )[0]["replayed"]
    with pytest.raises(RegisterConflict):
        registry(
            base, svc, sessions, edit(d, 2, "bad", {"notes": "changed"}), append=True
        )
    c, _ = registry(base, svc, sessions, edit(d, 2, "protected", {"notes": "changed"}))
    assert (
        c["preimage_backup"]["state"] == "VERIFIED"
        and c["tender"]["notes"] == "changed"
    )
    with sessions() as s:
        b = s.get(OwnerMutationPreimage, c["preimage_backup"]["receipt_id"])
        assert b.snapshot["registry"]["facts"]["notes"] == "first"
        assert s.scalar(select(func.count()).select_from(OwnerManualTenderEvent)) == 3
        assert s.scalar(select(func.count()).select_from(OwnerMutationReceipt)) == 4
        assert s.scalar(select(func.count()).select_from(OwnerContractHandoff)) == 0


def test_direct_analysis_owner_virgin_only_and_backup(fixture):  # noqa: F811 - imported pytest fixture
    base, svc, sessions, _ = fixture
    d = create(base, svc, sessions)["deal_id"]

    def call(raw, append=False):
        c = AnalysisCommand.model_validate(raw)
        with sessions() as s, s.begin():
            staged = ui.stage_owner_ui_analysis(
                s,
                OWNER,
                c,
                catalog=base.catalog,
                clock=NOW,
                append_missing=append,
                append_authority=svc.authority,
            )
        with sessions() as s, s.begin():
            return ui.verify_owner_ui_readback(s, OWNER, staged, base.catalog)

    q = {
        "deal_id": d,
        "expected_revision": 0,
        "expected_registry_revision": 1,
        "idempotency_key": "first",
        "operation": "SET_OVERRIDE",
        "field_id": "domain.required",
        "fact": {"state": "KNOWN", "value": False},
        "reason": "owner fixture",
    }
    x = call(q, True)
    assert (
        x["preimage_backup"] == {"state": "NOT_REQUIRED"} and x["after_revision"] == 1
    )
    same = {**q, "idempotency_key": "same", "expected_revision": 1}
    assert call(same, True)["change_kind"] == "NO_CHANGE"
    with pytest.raises(RegisterConflict):
        call(
            {
                **same,
                "idempotency_key": "bad",
                "fact": {"state": "KNOWN", "value": True},
            },
            True,
        )
    replaced = call(
        {
            **same,
            "idempotency_key": "protected",
            "fact": {"state": "KNOWN", "value": True},
        }
    )
    assert replaced["preimage_backup"]["state"] == "VERIFIED"
    with sessions() as s:
        b = s.get(OwnerMutationPreimage, replaced["preimage_backup"]["receipt_id"])
        assert (
            b.snapshot["analysis"]["fields"][0]["owner_override"]["fact"]["value"]
            is False
        )
        assert s.scalar(select(func.count()).select_from(OwnerTenderAnalysisEvent)) == 2
        assert s.scalar(select(func.count()).select_from(OwnerContractHandoff)) == 0


def test_explicit_prepare_remains_caller_owned_and_rollback(fixture):  # noqa: F811 - imported pytest fixture
    base, svc, sessions, _ = fixture
    d = create(base, svc, sessions)["deal_id"]
    registry(
        base,
        svc,
        sessions,
        {
            "operation": "RECORD_SUBMITTED",
            "deal_id": d,
            "expected_revision": 1,
            "idempotency_key": "sub",
            "submit": {"offer_kopecks": 120000},
        },
    )
    registry(
        base,
        svc,
        sessions,
        {
            "operation": "RECORD_OUTCOME",
            "deal_id": d,
            "expected_revision": 2,
            "idempotency_key": "won",
            "outcome": {"owner_outcome": "WON", "award_kopecks": 120000},
        },
    )
    with sessions() as s:
        assert s.scalar(select(func.count()).select_from(OwnerContractHandoff)) == 0
    cmd = Command.model_validate(
        {
            "operation": "REQUEST_AWM_PREPARE",
            "deal_id": d,
            "expected_revision": 3,
            "idempotency_key": "prepare",
        }
    )
    with pytest.raises(RuntimeError), sessions() as s, s.begin():
        staged = ui.stage_owner_ui_registry(
            s, OWNER, cmd, catalog=base.catalog, clock=NOW
        )
        assert staged["original_result"]["handoffs"][0]["state"] == "PENDING"
        raise RuntimeError("synthetic downstream failure")
    with sessions() as s:
        assert s.scalar(select(func.count()).select_from(OwnerContractHandoff)) == 0
    result, staged = registry(
        base, svc, sessions, cmd.model_dump(mode="json", exclude_unset=True)
    )
    assert (
        result["preimage_backup"]["state"] == "VERIFIED"
        and staged["original_result"]["handoffs"][0]["state"] == "PENDING"
    )


def test_noop_historical_original_never_relabels_current_facts(fixture):  # noqa: F811
    base, svc, sessions, _ = fixture
    d = create(base, svc, sessions)["deal_id"]
    registry(
        base, svc, sessions, edit(d, 1, "first-fill", {"notes": "old"}), append=True
    )
    q = edit(d, 2, "historical-noop", {"notes": "old"})
    registry(base, svc, sessions, q, append=True)
    registry(base, svc, sessions, edit(d, 2, "later-protected", {"notes": "new"}))
    result, staged = registry(base, svc, sessions, q, append=True)
    assert (
        result["replayed"]
        and result["before_revision"] == result["after_revision"] == 2
        and result["current_revision"] == 3
    )
    assert (
        staged["original_result"]["revision"] == 2
        and staged["original_result"]["notes"] == "old"
    )
    assert result["tender"]["revision"] == 3 and result["tender"]["notes"] == "new"


def test_append_authority_exact_owner_subject_org_and_policy(fixture):  # noqa: F811
    from dataclasses import replace

    base, svc, sessions, _ = fixture
    c = Command.model_validate(
        {
            "operation": "CREATE",
            "expected_revision": 0,
            "idempotency_key": "scope",
            "create": {
                "title": "Fixture",
                "facts": {"identity": {"manual_id": "scope"}, "law": "44"},
            },
        }
    )
    other = OwnerPrincipal("sionika", "fixture-other", "owner")
    for principal, authority in (
        (
            other,
            replace(
                svc.authority,
                subject="wrong-subject",
                organization_id="sionika",
                actor_id="fixture-other",
            ),
        ),
        (OWNER, replace(svc.authority, subject="other")),
        (OWNER, replace(svc.authority, policy_sha256="bad")),
        (OWNER, replace(svc.authority, owner_authorization_reference="")),
    ):
        with pytest.raises(PermissionError), sessions() as s, s.begin():
            ui.stage_owner_ui_registry(
                s,
                principal,
                c,
                catalog=base.catalog,
                clock=NOW,
                append_authority=authority,
            )
    with sessions() as s:
        assert s.scalar(select(func.count()).select_from(OwnerManualTenderEvent)) == 0
