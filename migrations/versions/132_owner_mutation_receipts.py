"""Add private immutable owner mutation preimages and receipts; no data rewrite."""

import sqlalchemy as sa

from alembic import op

revision = "132_owner_mutation_receipts"
down_revision = "131_owner_analysis_catalog_v12"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "owner_mutation_preimages",
        sa.Column("backup_id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(64), nullable=False),
        sa.Column("deal_id", sa.String(32), nullable=False),
        sa.Column("actor_id", sa.String(128), nullable=False),
        sa.Column("operation", sa.String(64), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("registry_revision", sa.Integer(), nullable=False),
        sa.Column("analysis_revision", sa.Integer(), nullable=True),
        sa.Column("snapshot_sha256", sa.String(64), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "deal_id"],
            ["owner_manual_tenders.organization_id", "owner_manual_tenders.deal_id"],
        ),
        sa.UniqueConstraint(
            "organization_id", "deal_id", "backup_id", name="uq_omp_scope_backup"
        ),
        sa.CheckConstraint(
            "registry_revision > 0 AND (analysis_revision IS NULL OR analysis_revision >= 0)",
            name="ck_omp_revision",
        ),
    )
    op.create_table(
        "owner_mutation_receipts",
        sa.Column("receipt_id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(64), nullable=False),
        sa.Column("deal_id", sa.String(32), nullable=False),
        sa.Column("actor_id", sa.String(128), nullable=False),
        sa.Column("lane", sa.String(16), nullable=False),
        sa.Column("operation", sa.String(64), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("catalog_sha256", sa.String(64), nullable=False),
        sa.Column("policy_sha256", sa.String(64), nullable=True),
        sa.Column("backup_id", sa.String(36), nullable=True),
        sa.Column("change_kind", sa.String(24), nullable=False),
        sa.Column("before_revision", sa.Integer(), nullable=False),
        sa.Column("after_revision", sa.Integer(), nullable=False),
        sa.Column("domain_receipt", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "deal_id"],
            ["owner_manual_tenders.organization_id", "owner_manual_tenders.deal_id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "deal_id", "backup_id"],
            [
                "owner_mutation_preimages.organization_id",
                "owner_mutation_preimages.deal_id",
                "owner_mutation_preimages.backup_id",
            ],
        ),
        sa.UniqueConstraint(
            "organization_id",
            "lane",
            "operation",
            "idempotency_key",
            name="uq_omr_request",
        ),
        sa.CheckConstraint(
            "(lane = 'APPEND' AND policy_sha256 IS NOT NULL AND backup_id IS NULL) OR (lane = 'PROTECTED' AND backup_id IS NOT NULL AND policy_sha256 IS NULL)",
            name="ck_omr_lane",
        ),
        sa.CheckConstraint(
            "before_revision >= 0 AND ((lane = 'APPEND' AND change_kind = 'NO_CHANGE' AND after_revision = before_revision) OR (change_kind <> 'NO_CHANGE' AND after_revision > before_revision))",
            name="ck_omr_revision",
        ),
    )


def downgrade():
    conn = op.get_bind()
    if conn.dialect.name != "postgresql" or not conn.in_transaction():
        raise RuntimeError("online PostgreSQL rollback required")
    conn.execute(
        sa.text(
            "LOCK TABLE owner_mutation_receipts, owner_mutation_preimages IN ACCESS EXCLUSIVE MODE"
        )
    )
    for table in ("owner_mutation_receipts", "owner_mutation_preimages"):
        if conn.execute(sa.text(f"SELECT 1 FROM {table} LIMIT 1")).first() is not None:
            raise RuntimeError(
                "owner mutation evidence exists; preserve it and forward repair"
            )
    op.drop_table("owner_mutation_receipts")
    op.drop_table("owner_mutation_preimages")
