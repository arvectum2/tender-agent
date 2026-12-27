"""Legacy DTR scope: preserve immutable source rows, exclude owner-managed deals."""

from sqlalchemy import func, or_, select

from src.modules.daily_tender_run.models import DailyTenderRunItem
from src.modules.deal_registry.models import Deal
from src.modules.owner_manual_register.legacy_scope import legacy_deal_ref_visible
from src.modules.owner_manual_register.models import OwnerManualTender


def visible_item():
    return legacy_deal_ref_visible(DailyTenderRunItem.deal_id)


def owner_managed(session, deal_id):
    return (
        deal_id is not None
        and session.scalar(
            select(OwnerManualTender.deal_id).where(
                OwnerManualTender.deal_id == deal_id
            )
        )
        is not None
    )


def owner_number_managed(session, registry_number):
    if not registry_number:
        return False
    return (
        session.scalar(
            select(OwnerManualTender.deal_id)
            .join(Deal, Deal.deal_id == OwnerManualTender.deal_id)
            .where(
                or_(
                    Deal.procurement_number == registry_number,
                    OwnerManualTender.facts["reported_procedure_id"].as_string()
                    == registry_number,
                )
            )
            .limit(1)
        )
        is not None
    )


def omitted_items(session, run_id):
    return session.scalar(
        select(func.count())
        .select_from(DailyTenderRunItem)
        .where(DailyTenderRunItem.run_id == run_id, ~visible_item())
    )


def legacy_digest(session, run):
    """Filter immutable stored actionable list without rewriting historical counts."""
    if not isinstance(run.digest_json, dict):
        return None
    digest = dict(run.digest_json)
    omitted = omitted_items(session, run.run_id)
    # Current owner link is the exclusion authority, not mutable historical status.
    entries = digest.get("actionable")
    if isinstance(entries, list):
        ids = {
            r.get("deal_id")
            for r in entries
            if isinstance(r, dict) and isinstance(r.get("deal_id"), str)
        }
        excluded = (
            set(
                session.scalars(
                    select(OwnerManualTender.deal_id).where(
                        OwnerManualTender.deal_id.in_(ids)
                    )
                )
            )
            if ids
            else set()
        )
        digest["actionable"] = [
            r
            for r in entries
            if not isinstance(r, dict) or r.get("deal_id") not in excluded
        ]
    if omitted:
        digest["owner_scoped_items_omitted"] = omitted
    return digest
