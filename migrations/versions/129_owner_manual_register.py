"""Add owner-attested tender facts and durable handoff to canonical deals.

Revision ID: 129_owner_manual_register
Revises: 128_add_tender_async_index_receipts
"""

import sqlalchemy as sa

from alembic import op

revision = "129_owner_manual_register"
down_revision = "128_add_tender_async_index_receipts"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "owner_manual_tenders",
        sa.Column(
            "deal_id", sa.String(32), sa.ForeignKey("deals.deal_id"), primary_key=True
        ),
        sa.Column("organization_id", sa.String(64), nullable=False),
        sa.Column("identity_sha256", sa.String(64), nullable=False),
        sa.Column("legacy_origin_sha256", sa.String(64), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("facts", sa.JSON(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "organization_id", "identity_sha256", name="uq_owner_tender_identity"
        ),
        sa.UniqueConstraint(
            "organization_id", "deal_id", name="uq_owner_tender_org_deal"
        ),
        sa.UniqueConstraint(
            "organization_id",
            "legacy_origin_sha256",
            name="uq_owner_tender_legacy_origin",
        ),
        sa.CheckConstraint("revision > 0", name="ck_owner_tender_revision"),
    )
    op.create_table(
        "owner_manual_tender_events",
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
            ["owner_manual_tenders.organization_id", "owner_manual_tenders.deal_id"],
        ),
        sa.UniqueConstraint(
            "organization_id", "idempotency_key", name="uq_owner_tender_request"
        ),
        sa.UniqueConstraint(
            "deal_id", "revision", name="uq_owner_tender_event_revision"
        ),
        sa.CheckConstraint("revision > 0", name="ck_owner_tender_event_revision"),
    )
    op.create_table(
        "owner_contract_handoffs",
        sa.Column("handoff_event_id", sa.String(36), primary_key=True),
        sa.Column(
            "owner_event_id",
            sa.String(36),
            sa.ForeignKey("owner_manual_tender_events.event_id"),
            nullable=False,
        ),
        sa.Column("organization_id", sa.String(64), nullable=False),
        sa.Column("deal_id", sa.String(32), nullable=False),
        sa.Column("owner_outcome_revision", sa.Integer(), nullable=False),
        sa.Column("contract_id", sa.String(36), nullable=False),
        sa.Column("event_kind", sa.String(32), nullable=False),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("ack_receipt", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "deal_id"],
            ["owner_manual_tenders.organization_id", "owner_manual_tenders.deal_id"],
        ),
        sa.UniqueConstraint(
            "organization_id",
            "deal_id",
            "owner_outcome_revision",
            "event_kind",
            name="uq_owner_contract_handoff_revision",
        ),
        sa.CheckConstraint(
            "state IN ('PENDING', 'REVOKED', 'ACKNOWLEDGED', 'REVIEW_REQUIRED')",
            name="ck_owner_contract_handoff_state",
        ),
    )


def downgrade():
    tables = (
        "owner_contract_handoffs",
        "owner_manual_tender_events",
        "owner_manual_tenders",
    )
    for table in tables:
        if op.get_bind().execute(sa.text(f"SELECT count(*) FROM {table}")).scalar_one():
            raise RuntimeError("refusing populated owner register downgrade")
    for table in tables:
        op.drop_table(table)
