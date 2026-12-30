"""Add source edition links without rewriting or deduplicating prior originals."""

import sqlalchemy as sa

from alembic import op

revision = "134_document_edition_links"
down_revision = "133_owner_coverage_stream"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "procurement_document_edition_links",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tender_id", sa.String(36), nullable=False),
        sa.Column("edition_key", sa.String(64), nullable=False),
        sa.Column("attachment_key", sa.String(64), nullable=False),
        sa.Column("original_sha256", sa.String(64), nullable=False),
        sa.Column("original_size", sa.Integer(), nullable=False),
        sa.Column("source_page_sha256", sa.String(64), nullable=False),
        sa.Column("receipt_sha256", sa.String(64), nullable=False),
        sa.Column("manifest_sha256", sa.String(64), nullable=False),
        sa.Column("observation", sa.JSON(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ("tender_id", "original_sha256"),
            ("procurement_tender_documents.tender_id", "procurement_tender_documents.sha256"),
            ondelete="RESTRICT", onupdate="RESTRICT", name="fk_pdel_canonical_original",
        ),
        sa.ForeignKeyConstraint(("source_page_sha256",), ("procurement_raw_artifacts.sha256",), ondelete="RESTRICT"),
        sa.UniqueConstraint("tender_id", "edition_key", "attachment_key", name="uq_pdel_edition_attachment"),
        sa.CheckConstraint("original_size > 0", name="ck_pdel_original_size"),
    )
    op.create_index("ix_pdel_original", "procurement_document_edition_links", ["tender_id", "original_sha256"])


def downgrade():
    conn = op.get_bind()
    if conn.dialect.name != "postgresql" or not conn.in_transaction():
        raise RuntimeError("online PostgreSQL rollback required")
    conn.execute(sa.text("LOCK TABLE procurement_document_edition_links IN ACCESS EXCLUSIVE MODE"))
    if conn.execute(sa.text("SELECT 1 FROM procurement_document_edition_links LIMIT 1")).first() is not None:
        raise RuntimeError("edition links exist; preserve them and forward repair")
    op.drop_table("procurement_document_edition_links")
