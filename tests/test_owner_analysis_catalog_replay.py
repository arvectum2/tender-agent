"""Exact immutable v1.1 idempotency replay through a new catalog, no DB I/O outside fixture."""

from copy import deepcopy

import pytest
from sqlalchemy import select, update

from src.modules.owner_manual_register.analysis_catalog import load_catalog_version
from src.modules.owner_manual_register.analysis_models import (
    OwnerTenderAnalysis,
    OwnerTenderAnalysisEvent,
    OwnerTenderAnalysisField,
)
from src.modules.owner_manual_register.analysis_service import apply_analysis_command
from src.modules.owner_manual_register.models import OwnerManualTender
from src.modules.owner_manual_register.service import OwnerPrincipal, RegisterConflict
from tests.test_owner_tender_analysis import (
    CAT,
    NOW,
    OTHER,
    OWNER,
    apply,
    assertion,
    command,
    create,
    extract,
)
from tests.test_owner_tender_analysis import db as _fixture_db

db = _fixture_db

NEW = load_catalog_version("1.2.0")


def rebind(db):
    with db.begin():
        db.execute(update(OwnerTenderAnalysis).values(catalog_sha256=NEW.sha256))


def invoke(db, c, principal=OWNER, catalog=NEW):
    with db.begin():
        return apply_analysis_command(db, principal, c, catalog=catalog, clock=NOW)


def snapshot(db):
    with db.begin():
        models = (
            OwnerManualTender,
            OwnerTenderAnalysis,
            OwnerTenderAnalysisField,
            OwnerTenderAnalysisEvent,
        )
        return [
            sorted(
                [
                    deepcopy(
                        {f.name: getattr(row, f.name) for f in m.__table__.columns}
                    )
                    for row in db.scalars(select(m))
                ],
                key=repr,
            )
            for m in models
        ]


def test_old_exact_replay_returns_original_after_new_override_and_new_event(db):
    d = create(db, "fixture-a")
    first = extract(db, d, assertion())
    c = command(d, "backup.required", False, rev=1, key="old-override")
    old = apply(db, c)
    rebind(db)
    new = invoke(db, command(d, "backup.required", True, rev=2, key="new-override"))
    assert (
        new["catalog_sha256"] == NEW.sha256
        and new["field"]["effective"]["value"] is True
    )
    assert (
        old["field"]["effective"]["value"] is False
        and old["catalog_sha256"] == CAT.sha256
    )
    before = snapshot(db)
    assert invoke(db, c) == old
    assert (
        invoke(db, command(d, "backup.required", True, rev=2, key="new-override"))
        == new
    )
    assert before == snapshot(db)
    assert first["analysis_revision"] == 1


def test_changed_body_actor_deal_or_revision_denied_without_mutation(db):
    d = create(db, "fixture-b")
    d2 = create(db, "fixture-c")
    c = command(d, "backup.required", False, key="old")
    old = apply(db, c)
    rebind(db)
    before = snapshot(db)
    for changed, actor in (
        (command(d, "backup.required", True, key="old"), OWNER),
        (command(d, "backup.required", False, rev=1, key="old"), OWNER),
        (command(d, "hosting.required", False, key="old"), OWNER),
        (command(d2, "backup.required", False, key="old"), OWNER),
        (c.model_copy(update={"reason": "Different reason"}), OWNER),
        (c, OwnerPrincipal("arvectum", "different-owner", "owner")),
        (c, OTHER),
    ):
        with pytest.raises((RegisterConflict, PermissionError, LookupError)):
            invoke(db, changed, actor)
        assert snapshot(db) == before
    assert invoke(db, c) == old


@pytest.mark.parametrize(
    "change",
    [
        "unknown_catalog",
        "reverse_receipt",
        "receipt_revision",
        "request_command",
        "result_field",
        "request_hash",
    ],
)
def test_inconsistent_historical_receipt_fails_closed(db, change):
    d = create(db, "fixture-d")
    c = command(d, "backup.required", False, key="old")
    apply(db, c)
    rebind(db)
    with db.begin():
        event = db.scalar(
            select(OwnerTenderAnalysisEvent).where(
                OwnerTenderAnalysisEvent.deal_id == d
            )
        )
        result = deepcopy(event.result)
        req = deepcopy(event.request)
        if change == "unknown_catalog":
            result["catalog_sha256"] = "f" * 64
        elif change == "reverse_receipt":
            result["catalog_sha256"] = NEW.sha256
        elif change == "receipt_revision":
            result["analysis_revision"] = 3
        elif change == "request_command":
            req["command"]["reason"] = "inconsistent"
        elif change == "result_field":
            result["field"]["field_id"] = "hosting.required"
        else:
            event.request_sha256 = "b" * 64
        event.result = result
        event.request = req
    before = snapshot(db)
    with pytest.raises(RegisterConflict):
        invoke(db, c)
    assert snapshot(db) == before


def test_wrong_active_catalog_denied_and_no_reverse_replay(db):
    d = create(db, "fixture-e")
    c = command(d, "backup.required", False, key="old")
    apply(db, c)
    with pytest.raises(RegisterConflict):
        invoke(db, c)
    rebind(db)
    with pytest.raises(RegisterConflict):
        invoke(db, c, catalog=CAT)
    fresh = command(d, "hosting.required", True, rev=1, key="new")
    invoke(db, fresh)
    before = snapshot(db)
    with pytest.raises(RegisterConflict):
        invoke(db, fresh, catalog=CAT)
    assert before == snapshot(db)
