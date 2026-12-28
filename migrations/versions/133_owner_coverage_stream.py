"""Add independent immutable coverage receipt stream; no data rewrite."""

import sqlalchemy as sa

from alembic import op

revision = "133_owner_coverage_stream"
down_revision = "132_owner_mutation_receipts"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "owner_coverage_receipts",
        sa.Column("receipt_id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(64), nullable=False),
        sa.Column("deal_id", sa.String(32), nullable=False),
        sa.Column("actor_id", sa.String(128), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("before_revision", sa.Integer(), nullable=False),
        sa.Column("after_revision", sa.Integer(), nullable=False),
        sa.Column("change_kind", sa.String(16), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("previous_sha256", sa.String(64), nullable=True),
        sa.Column("receipt_sha256", sa.String(64), nullable=False),
        sa.Column("request", sa.JSON(), nullable=False),
        sa.Column("projection", sa.JSON(), nullable=False),
        sa.Column("observed_at_utc", sa.String(48), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "deal_id"],
            ["owner_manual_tenders.organization_id", "owner_manual_tenders.deal_id"],
        ),
        sa.UniqueConstraint(
            "organization_id", "idempotency_key", name="uq_ocr_request"
        ),
        sa.UniqueConstraint(
            "organization_id", "deal_id", "sequence", name="uq_ocr_sequence"
        ),
        sa.CheckConstraint(
            "sequence > 0 AND before_revision >= 0", name="ck_ocr_sequence"
        ),
        sa.CheckConstraint(
            "(change_kind = 'REVIEW' AND after_revision = before_revision + 1) OR "
            "(change_kind = 'NO_CHANGE' AND after_revision = before_revision)",
            name="ck_ocr_revision",
        ),
    )


def downgrade():
    conn = op.get_bind()
    if conn.dialect.name != "postgresql" or not conn.in_transaction():
        raise RuntimeError("online PostgreSQL rollback required")
    conn.execute(sa.text("LOCK TABLE owner_coverage_receipts IN ACCESS EXCLUSIVE MODE"))
    if (
        conn.execute(sa.text("SELECT 1 FROM owner_coverage_receipts LIMIT 1")).first()
        is not None
    ):
        raise RuntimeError("coverage evidence exists; preserve it and forward repair")
    op.drop_table("owner_coverage_receipts")
