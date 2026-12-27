"""Unscoped legacy projection guard; never grants scoped owner access."""

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from src.modules.deal_registry.models import Deal
from src.modules.owner_manual_register.models import OwnerManualTender
from src.shared.errors import NotFoundError, ValidationError


def legacy_deal_ref_visible(column):
    return ~exists(
        select(OwnerManualTender.deal_id).where(OwnerManualTender.deal_id == column)
    )


def legacy_deal_visible():
    return legacy_deal_ref_visible(Deal.deal_id)


def ensure_legacy_deal(session: Session, deal_id: str):
    if session.scalar(
        select(OwnerManualTender.deal_id).where(OwnerManualTender.deal_id == deal_id)
    ):
        raise NotFoundError("Deal not found in legacy scope")


def require_legacy_intake_reconciliation(session: Session, deal_id: str):
    if session.scalar(
        select(OwnerManualTender.deal_id).where(OwnerManualTender.deal_id == deal_id)
    ):
        raise ValidationError("Legacy intake requires owner-register reconciliation")


def require_reported_number_reconciliation(session: Session, number: str | None):
    if number and session.scalar(
        select(OwnerManualTender.deal_id)
        .where(OwnerManualTender.facts["reported_procedure_id"].as_string() == number)
        .limit(1)
    ):
        raise ValidationError("Legacy intake requires owner-register reconciliation")
