"""Rebind exact append-only analysis catalog identity; no lifecycle or event rewrite.

Revision ID: 131_owner_analysis_catalog_v12
Revises: 130_owner_tender_analysis
"""

import sqlalchemy as sa

from alembic import op

revision = "131_owner_analysis_catalog_v12"
down_revision = "130_owner_tender_analysis"
branch_labels = None
depends_on = None
OLD_SHA = "d6be20c906b5acd4f74fcca6d56544430fa92fb85d90c16f8a24611f9cb70eeb"
NEW_SHA = "f170c8005753ee845edc63ae3f0d5212eedcec42be4077d55834f83ef00432a0"
# Frozen migration metadata from exact v1.1 source: field -> kind, repeatable.
OLD_FIELDS = {
    "procedure.title": ("TEXT", False),
    "procedure.law": ("ENUM", False),
    "procedure.authority": ("ID", False),
    "procedure.namespace": ("ID", False),
    "procedure.number": ("ID", False),
    "procedure.lot_id": ("ID", False),
    "procedure.source_url": ("URI", False),
    "procedure.method": ("ENUM", False),
    "procedure.published_at": ("DATETIME", False),
    "procedure.deadline_at": ("DATETIME", False),
    "procedure.status": ("ENUM", False),
    "procedure.revision": ("ID", False),
    "customer.name": ("TEXT", False),
    "customer.inn": ("ID", False),
    "customer.kpp": ("ID", False),
    "customer.region": ("TEXT", False),
    "customer.city": ("TEXT", False),
    "delivery.region": ("TEXT", False),
    "delivery.city": ("TEXT", False),
    "delivery.address": ("TEXT", False),
    "delivery.mode": ("ENUM", False),
    "delivery.onsite_visits": ("INTEGER", False),
    "scope.service_kind": ("ENUM", False),
    "scope.subject_class": ("ENUM", False),
    "scope.site_count": ("INTEGER", False),
    "scope.cms": ("TEXT", False),
    "scope.period_start": ("DATE", False),
    "scope.period_end": ("DATE", False),
    "scope.acceptance_basis": ("ENUM", False),
    "domain.required": ("BOOLEAN", False),
    "domain.responsibility": ("ENUM", False),
    "domain.registrar": ("TEXT", False),
    "domain.renewal_date": ("DATE", False),
    "domain.cost": ("MONEY", False),
    "hosting.required": ("BOOLEAN", False),
    "hosting.responsibility": ("ENUM", False),
    "hosting.provider": ("TEXT", False),
    "hosting.tariff": ("TEXT", False),
    "hosting.storage_gib": ("DECIMAL", False),
    "hosting.cost": ("MONEY", False),
    "tls.required": ("BOOLEAN", False),
    "tls.responsibility": ("ENUM", False),
    "tls.certificate_kind": ("ENUM", False),
    "tls.expiry_date": ("DATE", False),
    "tls.cost": ("MONEY", False),
    "licenses.required": ("BOOLEAN", False),
    "licenses.responsibility": ("ENUM", False),
    "licenses.cost": ("MONEY", False),
    "backup.required": ("BOOLEAN", False),
    "backup.frequency_hours": ("INTEGER", False),
    "backup.frequency_text": ("TEXT", False),
    "backup.integrity_check_frequency_hours": ("INTEGER", False),
    "backup.retention_days": ("INTEGER", False),
    "backup.restore_rto_minutes": ("INTEGER", False),
    "backup.rpo_minutes": ("INTEGER", False),
    "sla.service_hours": ("TEXT", False),
    "sla.calendar_ref": ("ID", False),
    "sla.urgent_response_minutes": ("INTEGER", False),
    "sla.ordinary_response_minutes": ("INTEGER", False),
    "sla.urgent_resolution_minutes": ("INTEGER", False),
    "sla.ordinary_resolution_minutes": ("INTEGER", False),
    "sla.response_time_basis": ("ENUM", False),
    "sla.resolution_time_basis": ("ENUM", False),
    "sla.channel_email": ("BOOLEAN", False),
    "sla.channel_phone": ("BOOLEAN", False),
    "sla.coverage_24x7": ("BOOLEAN", False),
    "sla.reporting_interval_days": ("INTEGER", False),
    "sla.acceptance_days": ("INTEGER", False),
    "sla.acceptance_time_basis": ("ENUM", False),
    "qual.experience_required": ("BOOLEAN", False),
    "qual.experience_contract_count": ("INTEGER", False),
    "qual.experience_min_amount": ("MONEY", False),
    "qual.staff_required": ("BOOLEAN", False),
    "qual.license_required": ("BOOLEAN", False),
    "qual.dealer_required": ("BOOLEAN", False),
    "qual.registry_required": ("BOOLEAN", False),
    "qual.certificates_required": ("BOOLEAN", False),
    "economics.nmc": ("MONEY", False),
    "economics.offer": ("MONEY", False),
    "economics.award": ("MONEY", False),
    "economics.vat_included": ("BOOLEAN", False),
    "economics.vat_rate": ("DECIMAL", False),
    "economics.payment_days": ("INTEGER", False),
    "economics.payment_time_basis": ("ENUM", False),
    "economics.application_security": ("MONEY", False),
    "economics.performance_security": ("MONEY", False),
    "economics.advance": ("MONEY", False),
    "economics.direct_cost": ("MONEY", False),
    "economics.margin": ("MONEY", False),
    "decision.owner_decision": ("ENUM", False),
    "decision.owner_outcome": ("ENUM", False),
    "decision.ai_recommendation": ("ENUM", False),
    "decision.risk_level": ("ENUM", False),
    "decision.review_note": ("TEXT", False),
    "position.name": ("TEXT", True),
    "position.article": ("ID", True),
    "position.code": ("ID", True),
    "position.quantity": ("DECIMAL", True),
    "position.unit": ("ID", True),
    "position.brand": ("TEXT", True),
    "position.model": ("TEXT", True),
    "position.unit_price": ("MONEY", True),
    "position.total_price": ("MONEY", True),
    "license_item.product": ("TEXT", True),
    "license_item.quantity": ("DECIMAL", True),
    "license_item.term_days": ("INTEGER", True),
    "license_item.cost": ("MONEY", True),
    "cost_item.category": ("ENUM", True),
    "cost_item.description": ("TEXT", True),
    "cost_item.amount": ("MONEY", True),
    "cost_item.responsibility": ("ENUM", True),
    "requirement_item.kind": ("ENUM", True),
    "requirement_item.mandatory": ("BOOLEAN", True),
    "requirement_item.description": ("TEXT", True),
    "requirement_item.verification": ("ENUM", True),
    "sla_rule.kind": ("ENUM", True),
    "sla_rule.duration": ("INTEGER", True),
    "sla_rule.unit": ("ENUM", True),
    "sla_rule.trigger": ("ENUM", True),
    "sla_rule.completion": ("ENUM", True),
    "backup.files_required": ("BOOLEAN", False),
    "backup.database_required": ("BOOLEAN", False),
    "backup.files_size_bytes": ("INTEGER", False),
    "backup.database_size_bytes": ("INTEGER", False),
    "backup.responsibility": ("ENUM", False),
    "backup.custody": ("ENUM", False),
    "backup.location": ("ENUM", False),
    "backup.storage_region": ("TEXT", False),
    "backup.retention_type": ("ENUM", False),
    "site_item.endpoint_url": ("URI", True),
    "site_item.hostname": ("ID", True),
    "site_item.role": ("ENUM", True),
    "site_item.cms": ("TEXT", True),
    "site_item.cms_version": ("TEXT", True),
    "sla.service_timezone": ("ID", False),
    "sla.reporting_due_day": ("INTEGER", False),
    "sla.reporting_trigger": ("ENUM", False),
    "sla.reporting_time_basis": ("ENUM", False),
    "sla.acceptance_trigger": ("ENUM", False),
    "sla_rule.calendar_ref": ("ID", True),
    "economics.billing_due_day": ("INTEGER", False),
    "economics.billing_interval_days": ("INTEGER", False),
    "economics.billing_trigger": ("ENUM", False),
    "economics.billing_time_basis": ("ENUM", False),
    "economics.payment_trigger": ("ENUM", False),
}

# These owner-lifecycle values are projected, never stored as analysis rows.
OLD_CANONICAL_FIELDS = frozenset(
    [
        "procedure.title",
        "procedure.law",
        "procedure.authority",
        "procedure.namespace",
        "procedure.number",
        "procedure.lot_id",
        "procedure.source_url",
        "customer.name",
        "scope.service_kind",
        "economics.nmc",
        "economics.offer",
        "economics.award",
        "decision.owner_decision",
        "decision.owner_outcome",
    ]
)

HEADER = sa.table(
    "owner_tender_analyses",
    sa.column("organization_id", sa.String()),
    sa.column("deal_id", sa.String()),
    sa.column("revision", sa.Integer()),
    sa.column("catalog_sha256", sa.String()),
)
FIELD = sa.table(
    "owner_tender_analysis_fields",
    sa.column("organization_id", sa.String()),
    sa.column("deal_id", sa.String()),
    sa.column("field_id", sa.String()),
    sa.column("item_id", sa.String()),
    sa.column("kind", sa.String()),
    sa.column("updated_revision", sa.Integer()),
)
EVENT = sa.table(
    "owner_tender_analysis_events",
    sa.column("organization_id", sa.String()),
    sa.column("deal_id", sa.String()),
    sa.column("revision", sa.Integer()),
    sa.column("result", sa.JSON()),
)


def _scope(table):
    return sa.and_(
        table.c.organization_id == HEADER.c.organization_id,
        table.c.deal_id == HEADER.c.deal_id,
    )


def _rebind(conn, *, forward):
    """Caller owns one exclusive transactional migration; only mutate header hash."""
    before, after = (OLD_SHA, NEW_SHA) if forward else (NEW_SHA, OLD_SHA)
    if conn.execute(
        sa.select(sa.func.count())
        .select_from(HEADER)
        .where(HEADER.c.catalog_sha256 != before)
    ).scalar_one():
        raise RuntimeError("unknown or mixed analysis catalog preimage")
    rows = conn.execute(
        sa.select(
            FIELD.c.field_id, FIELD.c.kind, (FIELD.c.item_id != "").label("repeated")
        ).distinct()
    )
    for field, kind, repeated in rows:
        if field in OLD_CANONICAL_FIELDS or OLD_FIELDS.get(field) != (kind, repeated):
            raise RuntimeError("non-v1.1 field history; no destructive rebind")
    # Existing revision chain and references must remain intact; no new events
    # or fields may silently disappear on downgrade.
    for table, row_revision in (
        (FIELD, FIELD.c.updated_revision),
        (EVENT, EVENT.c.revision),
    ):
        invalid = conn.execute(
            sa.select(sa.func.count())
            .select_from(table.outerjoin(HEADER, _scope(table)))
            .where(
                sa.or_(
                    HEADER.c.revision.is_(None),
                    row_revision < 1,
                    row_revision > HEADER.c.revision,
                )
            )
        ).scalar_one()
        if invalid:
            raise RuntimeError("analysis revision/reference inconsistency")
    # Existing unique(org,deal,revision) constraint plus exact count/min/max
    # proves every revision 1..header.revision exists; never synthesize events.
    chain = conn.execute(
        sa.select(
            HEADER.c.revision,
            sa.func.count(EVENT.c.revision),
            sa.func.min(EVENT.c.revision),
            sa.func.max(EVENT.c.revision),
        )
        .select_from(HEADER.outerjoin(EVENT, _scope(EVENT)))
        .group_by(HEADER.c.organization_id, HEADER.c.deal_id, HEADER.c.revision)
    )
    if any(
        revision < 1 or count != revision or first != 1 or last != revision
        for revision, count, first, last in chain
    ):
        raise RuntimeError("analysis event chain incomplete; no destructive rebind")
    # Only exact old event receipt identity is eligible in BOTH directions.
    # A new-catalog event is history and prevents downgrade, even on old fields.
    hashes = conn.execute(
        sa.select(EVENT.c.result["catalog_sha256"].as_string()).distinct()
    )
    if any(value != OLD_SHA for (value,) in hashes):
        raise RuntimeError("non-v1.1 event history; no destructive rebind")
    count = conn.execute(sa.select(sa.func.count()).select_from(HEADER)).scalar_one()
    result = conn.execute(
        sa.update(HEADER)
        .where(HEADER.c.catalog_sha256 == before)
        .values(catalog_sha256=after)
    )
    if result.rowcount != count:
        raise RuntimeError("catalog header rebind count mismatch")


def _migration(*, forward):
    conn = op.get_bind()
    if conn.dialect.name != "postgresql" or not conn.in_transaction():
        raise RuntimeError("catalog rebind requires an online PostgreSQL transaction")
    # Deployment additionally must hold the one-writer application quiescence;
    # a lock protects the preflight/update from concurrent application writers.
    conn.execute(
        sa.text(
            "LOCK TABLE owner_tender_analyses, owner_tender_analysis_fields, owner_tender_analysis_events IN ACCESS EXCLUSIVE MODE"
        )
    )
    _rebind(conn, forward=forward)


def upgrade():
    _migration(forward=True)


def downgrade():
    _migration(forward=False)
