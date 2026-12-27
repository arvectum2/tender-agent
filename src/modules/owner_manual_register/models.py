"""Owner-attested facts linked to canonical deals, separate from execution evidence."""

from datetime import datetime

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.shared.db.base import Base, utcnow


class OwnerManualTender(Base):
    __tablename__ = "owner_manual_tenders"
    deal_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("deals.deal_id"), primary_key=True
    )
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    identity_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    legacy_origin_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    facts: Mapped[dict] = mapped_column(JSON, nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    __table_args__ = (
        UniqueConstraint(
            "organization_id", "identity_sha256", name="uq_owner_tender_identity"
        ),
        UniqueConstraint("organization_id", "deal_id", name="uq_owner_tender_org_deal"),
        UniqueConstraint(
            "organization_id",
            "legacy_origin_sha256",
            name="uq_owner_tender_legacy_origin",
        ),
        CheckConstraint("revision > 0", name="ck_owner_tender_revision"),
    )


class OwnerManualTenderEvent(Base):
    __tablename__ = "owner_manual_tender_events"
    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    deal_id: Mapped[str] = mapped_column(String(32), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    operation: Mapped[str] = mapped_column(String(32), nullable=False)
    request: Mapped[dict] = mapped_column(JSON, nullable=False)
    result: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "deal_id"],
            ["owner_manual_tenders.organization_id", "owner_manual_tenders.deal_id"],
        ),
        UniqueConstraint(
            "organization_id", "idempotency_key", name="uq_owner_tender_request"
        ),
        UniqueConstraint("deal_id", "revision", name="uq_owner_tender_event_revision"),
        CheckConstraint("revision > 0", name="ck_owner_tender_event_revision"),
    )


class OwnerContractHandoff(Base):
    __tablename__ = "owner_contract_handoffs"
    handoff_event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_event_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("owner_manual_tender_events.event_id"), nullable=False
    )
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    deal_id: Mapped[str] = mapped_column(String(32), nullable=False)
    owner_outcome_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    contract_id: Mapped[str] = mapped_column(String(36), nullable=False)
    event_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    ack_receipt: Mapped[dict | None] = mapped_column(
        JSON(none_as_null=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "deal_id"],
            ["owner_manual_tenders.organization_id", "owner_manual_tenders.deal_id"],
        ),
        UniqueConstraint(
            "organization_id",
            "deal_id",
            "owner_outcome_revision",
            "event_kind",
            name="uq_owner_contract_handoff_revision",
        ),
        CheckConstraint(
            "state IN ('PENDING', 'REVOKED', 'ACKNOWLEDGED', 'REVIEW_REQUIRED')",
            name="ck_owner_contract_handoff_state",
        ),
    )
