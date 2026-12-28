"""Independent append-only field coverage receipts; no analysis/lifecycle changes."""

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKeyConstraint,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from src.shared.db.base import Base


class OwnerCoverageReceipt(Base):
    __tablename__ = "owner_coverage_receipts"
    receipt_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    deal_id: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    before_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    after_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    change_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    receipt_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    request: Mapped[dict] = mapped_column(JSON, nullable=False)
    projection: Mapped[dict] = mapped_column(JSON, nullable=False)
    observed_at_utc: Mapped[str] = mapped_column(String(48), nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "deal_id"],
            ["owner_manual_tenders.organization_id", "owner_manual_tenders.deal_id"],
        ),
        UniqueConstraint("organization_id", "idempotency_key", name="uq_ocr_request"),
        UniqueConstraint(
            "organization_id", "deal_id", "sequence", name="uq_ocr_sequence"
        ),
        CheckConstraint(
            "sequence > 0 AND before_revision >= 0", name="ck_ocr_sequence"
        ),
        CheckConstraint(
            "(change_kind = 'REVIEW' AND after_revision = before_revision + 1) OR "
            "(change_kind = 'NO_CHANGE' AND after_revision = before_revision)",
            name="ck_ocr_revision",
        ),
    )
