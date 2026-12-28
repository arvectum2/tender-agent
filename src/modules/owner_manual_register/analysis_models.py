"""Additive owner analysis storage, independent of canonical lifecycle."""

from datetime import datetime

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.shared.db.base import Base, utcnow


class OwnerTenderAnalysis(Base):
    __tablename__ = "owner_tender_analyses"
    organization_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    deal_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    catalog_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "deal_id"],
            ["owner_manual_tenders.organization_id", "owner_manual_tenders.deal_id"],
        ),
        CheckConstraint("revision > 0", name="ck_ota_revision"),
    )


class OwnerTenderAnalysisField(Base):
    __tablename__ = "owner_tender_analysis_fields"
    organization_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    deal_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    field_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    # Scalar is the empty key; repeatable groups use a stable occurrence ID.
    item_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    extracted: Mapped[list] = mapped_column(JSON, nullable=False)
    owner_override: Mapped[dict | None] = mapped_column(
        JSON(none_as_null=True), nullable=True
    )
    effective_state: Mapped[str] = mapped_column(String(20), nullable=False)
    updated_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "deal_id"],
            ["owner_tender_analyses.organization_id", "owner_tender_analyses.deal_id"],
        ),
        CheckConstraint("updated_revision > 0", name="ck_otaf_revision"),
        CheckConstraint(
            "effective_state IN ('KNOWN','UNKNOWN','NOT_APPLICABLE','CONFLICT')",
            name="ck_otaf_state",
        ),
        Index(
            "ix_otaf_lookup",
            "organization_id",
            "field_id",
            "effective_state",
            "deal_id",
        ),
    )


class OwnerTenderAnalysisEvent(Base):
    __tablename__ = "owner_tender_analysis_events"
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
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "deal_id"],
            ["owner_tender_analyses.organization_id", "owner_tender_analyses.deal_id"],
        ),
        UniqueConstraint(
            "organization_id", "idempotency_key", name="uq_ota_event_request"
        ),
        UniqueConstraint(
            "organization_id", "deal_id", "revision", name="uq_ota_event_revision"
        ),
        CheckConstraint("revision > 0", name="ck_ota_event_revision"),
    )
