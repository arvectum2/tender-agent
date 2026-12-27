"""Synthetic existing DTR children remain stored, not owner-private legacy projections."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from src.modules.daily_tender_run.models import DailyTenderRun, DailyTenderRunItem
from src.modules.daily_tender_run.owner_scope import (
    legacy_digest,
    omitted_items,
    owner_discovery_managed,
)
from src.modules.daily_tender_run.post_go import advance_post_decision_items
from src.modules.daily_tender_run.service import (
    list_daily_tender_run_items,
    to_run_response,
)
from src.modules.deal_registry.models import Deal
from src.modules.owner_manual_register.models import OwnerManualTender
from src.shared.db.base import Base


@pytest.fixture
def db():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    models = (Deal, OwnerManualTender, DailyTenderRun, DailyTenderRunItem)
    Base.metadata.create_all(engine, tables=[m.__table__ for m in models])
    t = datetime(2026, 12, 27, tzinfo=UTC)
    with Session(engine) as s:
        for did in ("attached", "other"):
            s.add(
                Deal(
                    deal_id=did,
                    title="Synthetic",
                    procurement_number=did,
                    initial_source_type="manual_entry",
                    direction_type="OTHER",
                    domain_type="other",
                    current_status="NEW",
                )
            )
        s.flush()
        s.add(
            OwnerManualTender(
                deal_id="attached",
                organization_id="arvectum",
                identity_sha256="a" * 64,
                legacy_origin_sha256="b" * 64,
                revision=1,
                facts={"reported_procedure_id": "reported-only"},
                created_at=t,
                updated_at=t,
            )
        )
        s.add(
            DailyTenderRun(
                run_id="r",
                profile_id="p",
                profile_version="v",
                profile_snapshot_json={},
                status="WAITING_HUMAN",
                current_stage="WAIT_HUMAN",
                started_at=t,
                counts_json={"discovered": 3, "needs_manager": 2},
                digest_json={
                    "counts": {"discovered": 3},
                    "actionable": [
                        {"deal_id": "attached", "title": "private-link"},
                        {"deal_id": "other", "title": "ordinary"},
                    ],
                },
            )
        )
        s.flush()
        for did, st in [
            ("attached", "MANAGER_READY"),
            ("other", "MANAGER_READY"),
            (None, "DISCOVERED"),
        ]:
            s.add(
                DailyTenderRunItem(
                    run_id="r",
                    registry_number=did or "unlinked",
                    source="synthetic",
                    title=did or "unlinked",
                    source_fingerprint="b" * 64,
                    deal_id=did,
                    status=st,
                )
            )
        s.commit()
        yield s
    engine.dispose()


def test_read_scope_and_immutable_digest(db):
    run = db.scalar(select(DailyTenderRun))
    old = run.digest_json
    assert {i.registry_number for i in list_daily_tender_run_items(db, "r")} == {
        "other",
        "unlinked",
    }
    assert omitted_items(db, "r") == 1
    assert legacy_digest(db, run)["actionable"] == [
        {"deal_id": "other", "title": "ordinary"}
    ]
    assert legacy_digest(db, run)["owner_scoped_items_omitted"] == 1
    response = to_run_response(db, run)
    assert {i.registry_number for i in response.items} == {"other", "unlinked"}
    assert response.digest["owner_scoped_items_omitted"] == 1
    assert response.counts["discovered"] == 3
    assert run.digest_json == old
    assert len(list(db.scalars(select(DailyTenderRunItem)))) == 3


def test_prevent_old_action_and_rediscovery(db, monkeypatch):
    import src.modules.daily_tender_run.post_go as worker

    seen = []
    monkeypatch.setattr(
        worker, "_advance_item", lambda s, item: seen.append(item.deal_id)
    )
    monkeypatch.setattr(worker, "_ACTIVE_STATUSES", {"MANAGER_READY"})
    advance_post_decision_items(db, db.scalar(select(DailyTenderRun)))
    assert seen == ["other"]
    scope = {
        "registry_number": "attached",
        "law": "44fz",
        "source": "synthetic",
        "profile_id": "p",
    }
    assert owner_discovery_managed(db, **scope)
    for change in (
        {"registry_number": "reported-only"},
        {"registry_number": "other"},
        {"law": "223fz"},
        {"source": "other"},
        {"profile_id": "another"},
    ):
        assert not owner_discovery_managed(db, **{**scope, **change})
    prior = db.get(OwnerManualTender, "attached")
    prior.organization_id = "sionika"
    db.flush()
    assert not owner_discovery_managed(db, **scope)
    prior.organization_id = "arvectum"
    prior.legacy_origin_sha256 = None
    db.flush()
    assert not owner_discovery_managed(db, **scope)
    assert (
        db.scalar(
            select(DailyTenderRunItem.status).where(
                DailyTenderRunItem.deal_id == "attached"
            )
        )
        == "MANAGER_READY"
    )


def test_exact_legacy_attach_only_with_bound_source(db):
    import json
    from dataclasses import replace

    from src.modules.event_log.models import EventRecord
    from src.modules.owner_manual_register.legacy_attach import (
        GUARDED_DEPENDENCIES,
        LegacyAttachProof,
        canonical_create,
        deal_preimage,
        digest,
        verify_attach,
    )
    from src.modules.owner_manual_register.models import (
        OwnerContractHandoff,
        OwnerManualTenderEvent,
    )
    from src.modules.owner_manual_register.schemas import Command
    from src.modules.owner_manual_register.service import (
        OwnerPrincipal,
        apply_owner_command,
    )
    from src.modules.status_engine.models import DealStatusHistory
    from tests.test_owner_manual_register import create

    engine = db.get_bind()
    Base.metadata.create_all(
        engine,
        tables=[
            m.__table__
            for m in (
                OwnerManualTenderEvent,
                OwnerContractHandoff,
                DealStatusHistory,
                EventRecord,
            )
        ],
    )
    deal = db.scalar(select(Deal).where(Deal.deal_id == "other"))
    raw = create(
        reported_procedure_id="other",
        legacy_origin={
            "snapshot_sha256": "c" * 64,
            "sheet_key": "synthetic",
            "row_number": 5,
        },
    ).model_dump(mode="json")
    raw["create"]["title"] = "Different historical abbreviation"
    raw["create"]["customer_name"] = "Different historical buyer"
    original = Command.model_validate_json(json.dumps(raw))
    counts = {k: 1 for k in GUARDED_DEPENDENCIES}
    counts["public.unknown.deal_id"] = 0
    proof = LegacyAttachProof(
        organization_id="arvectum",
        deal_id="other",
        source_snapshot_sha256="c" * 64,
        source_sheet_key="synthetic",
        source_row=5,
        original_create_sha256=digest(
            original.model_dump(mode="json", exclude_unset=True)
        ),
        owner_facts_sha256=digest(original.create.facts.model_dump(mode="json")),
        idempotency_key=original.idempotency_key,
        canonical_deal_sha256=deal_preimage(deal),
        dependency_census_sha256=digest(counts),
        dependency_counts=tuple(counts.items()),
        owner_confirmation_ref_sha256="d" * 64,
    )
    assert proof.valid()
    cmd = canonical_create(original, proof=proof, deal=deal)
    assert (
        cmd.create.title == deal.title
        and cmd.create.customer_name == deal.customer_name
    )
    assert cmd.create.facts == original.create.facts
    bad = replace(
        proof,
        dependency_counts=tuple({**counts, "public.unknown.deal_id": 1}.items()),
        dependency_census_sha256=digest({**counts, "public.unknown.deal_id": 1}),
    )
    assert not bad.valid()
    altered = cmd.model_dump(mode="json")
    altered["create"]["facts"]["notes"] = "unreviewed"
    altered = Command.model_validate_json(json.dumps(altered))
    with pytest.raises(ValueError):
        verify_attach(proof, org="arvectum", deal=deal, command=altered)
    with pytest.raises(ValueError):
        verify_attach(proof, org="sionika", deal=deal, command=cmd)
    with pytest.raises(ValueError):
        apply_owner_command(
            db,
            OwnerPrincipal("arvectum", "owner", "owner", frozenset({"other"})),
            cmd,
            clock=datetime(2026, 12, 27, tzinfo=UTC),
        )
    db.rollback()
    out = apply_owner_command(
        db,
        OwnerPrincipal("arvectum", "owner", "owner", frozenset({"other"}), proof),
        cmd,
        clock=datetime(2026, 12, 27, tzinfo=UTC),
    )
    db.commit()
    assert (
        out["deal_id"] == "other"
        and out["title"] == "Synthetic"
        and out["handoffs"] == []
    )
    assert len(list(db.scalars(select(Deal)))) == 2
    assert len(list(db.scalars(select(DailyTenderRunItem)))) == 3
    assert {x.registry_number for x in list_daily_tender_run_items(db, "r")} == {
        "unlinked"
    }
