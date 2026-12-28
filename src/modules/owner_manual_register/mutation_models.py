"""Immutable private preimage and mutation receipt rows in the existing TA DB."""

from datetime import datetime

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.shared.db.base import Base


class OwnerMutationPreimage(Base):
    __tablename__ = "owner_mutation_preimages"
    backup_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    deal_id: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    operation: Mapped[str] = mapped_column(String(64), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    registry_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    analysis_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "deal_id"],
            ["owner_manual_tenders.organization_id", "owner_manual_tenders.deal_id"],
        ),
        UniqueConstraint(
            "organization_id", "deal_id", "backup_id", name="uq_omp_scope_backup"
        ),
        CheckConstraint(
            "registry_revision > 0 AND (analysis_revision IS NULL OR analysis_revision >= 0)",
            name="ck_omp_revision",
        ),
    )


class OwnerMutationReceipt(Base):
    __tablename__ = "owner_mutation_receipts"
    receipt_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    deal_id: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    lane: Mapped[str] = mapped_column(String(16), nullable=False)
    operation: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    catalog_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    backup_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    change_kind: Mapped[str] = mapped_column(String(24), nullable=False)
    before_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    after_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    domain_receipt: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "deal_id"],
            ["owner_manual_tenders.organization_id", "owner_manual_tenders.deal_id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "deal_id", "backup_id"],
            [
                "owner_mutation_preimages.organization_id",
                "owner_mutation_preimages.deal_id",
                "owner_mutation_preimages.backup_id",
            ],
        ),
        UniqueConstraint(
            "organization_id",
            "lane",
            "operation",
            "idempotency_key",
            name="uq_omr_request",
        ),
        CheckConstraint(
            "(lane = 'APPEND' AND policy_sha256 IS NOT NULL AND backup_id IS NULL) OR (lane = 'PROTECTED' AND backup_id IS NOT NULL AND policy_sha256 IS NULL)",
            name="ck_omr_lane",
        ),
        CheckConstraint(
            "before_revision >= 0 AND ((lane = 'APPEND' AND change_kind = 'NO_CHANGE' AND after_revision = before_revision) OR (change_kind <> 'NO_CHANGE' AND after_revision > before_revision))",
            name="ck_omr_revision",
        ),
    )
