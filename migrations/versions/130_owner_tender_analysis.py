"""Add owner procurement analysis fields and audit without changing lifecycle.

Revision ID: 130_owner_tender_analysis
Revises: 129_owner_manual_register
"""

import sqlalchemy as sa

from alembic import op

revision = "130_owner_tender_analysis"
down_revision = "129_owner_manual_register"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "owner_tender_analyses",
        sa.Column("organization_id", sa.String(64), primary_key=True),
        sa.Column("deal_id", sa.String(32), primary_key=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("catalog_sha256", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "deal_id"],
            ["owner_manual_tenders.organization_id", "owner_manual_tenders.deal_id"],
        ),
        sa.CheckConstraint("revision > 0", name="ck_ota_revision"),
    )
    op.create_table(
        "owner_tender_analysis_fields",
        sa.Column("organization_id", sa.String(64), primary_key=True),
        sa.Column("deal_id", sa.String(32), primary_key=True),
        sa.Column("field_id", sa.String(100), primary_key=True),
        sa.Column("item_id", sa.String(128), primary_key=True),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("extracted", sa.JSON(), nullable=False),
        sa.Column("owner_override", sa.JSON(none_as_null=True)),
        sa.Column("effective_state", sa.String(20), nullable=False),
        sa.Column("updated_revision", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "deal_id"],
            ["owner_tender_analyses.organization_id", "owner_tender_analyses.deal_id"],
        ),
        sa.CheckConstraint("updated_revision > 0", name="ck_otaf_revision"),
        sa.CheckConstraint(
            "effective_state IN ('KNOWN','UNKNOWN','NOT_APPLICABLE','CONFLICT')",
            name="ck_otaf_state",
        ),
    )
    op.create_index(
        "ix_otaf_lookup",
        "owner_tender_analysis_fields",
        ["organization_id", "field_id", "effective_state", "deal_id"],
    )
    op.create_table(
        "owner_tender_analysis_events",
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column("organization_id", sa.String(64), nullable=False),
        sa.Column("deal_id", sa.String(32), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.String(128), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("operation", sa.String(32), nullable=False),
        sa.Column("request", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "deal_id"],
            ["owner_tender_analyses.organization_id", "owner_tender_analyses.deal_id"],
        ),
        sa.UniqueConstraint(
            "organization_id", "idempotency_key", name="uq_ota_event_request"
        ),
        sa.UniqueConstraint(
            "organization_id", "deal_id", "revision", name="uq_ota_event_revision"
        ),
        sa.CheckConstraint("revision > 0", name="ck_ota_event_revision"),
    )


def downgrade():
    # Test/development reversal only. Production rollback must disable the
    # new reader/writer and retain the audit; do not discard sole records.
    op.drop_table("owner_tender_analysis_events")
    op.drop_index("ix_otaf_lookup", table_name="owner_tender_analysis_fields")
    op.drop_table("owner_tender_analysis_fields")
    op.drop_table("owner_tender_analyses")
