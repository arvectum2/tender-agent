"""Transaction-owned private custody for append and confirmed replacement evidence."""

import re
from uuid import uuid4

from sqlalchemy import select

from . import analysis_service as analysis
from . import chat_service as chat
from . import service as register
from .analysis_models import OwnerTenderAnalysisField
from .mutation_models import OwnerMutationPreimage, OwnerMutationReceipt


def request_digest(req):
    return chat._sha(req.model_dump(mode="json", exclude={"correlation_id"}))


def request_key(req):
    return (
        req.command.idempotency_key if hasattr(req, "command") else req.idempotency_key
    )


def existing_receipt(
    session,
    owner,
    lane,
    operation,
    req,
    catalog,
    *,
    policy_sha=None,
    historical_policy_sha=None,
):
    allowed_policy_hashes = {policy_sha}
    if historical_policy_sha is not None:
        if (
            lane != "APPEND"
            or type(policy_sha) is not str
            or not re.fullmatch(r"[0-9a-f]{64}", policy_sha)
            or type(historical_policy_sha) is not str
            or not re.fullmatch(r"[0-9a-f]{64}", historical_policy_sha)
            or historical_policy_sha == policy_sha
        ):
            raise PermissionError("historical append replay scope denied")
        allowed_policy_hashes.add(historical_policy_sha)
    key = request_key(req)
    register.lock_owner_reported_number(
        session, owner.organization_id, "mutation:" + chat._sha([lane, operation, key])
    )
    row = session.scalar(
        select(OwnerMutationReceipt)
        .where(
            OwnerMutationReceipt.organization_id == owner.organization_id,
            OwnerMutationReceipt.lane == lane,
            OwnerMutationReceipt.operation == operation,
            OwnerMutationReceipt.idempotency_key == key,
        )
        .execution_options(populate_existing=True)
    )
    if row is not None and (
        row.actor_id != owner.actor_id
        or row.request_sha256 != request_digest(req)
        or row.catalog_sha256 != catalog.sha256
        or row.policy_sha256 not in allowed_policy_hashes
    ):
        raise register.RegisterConflict("mutation receipt identity conflict")
    return row


def stage_preimage(session, owner, operation, req, catalog, now):
    """Capture recoverable bytes under the same parent lock before any write."""
    is_analysis = operation in {
        "tender_analysis_update",
        "tender_analysis_prefill",
        "amc_analysis_update",
    }
    target = req.command if hasattr(req, "command") else req
    row, deal = register._row(session, owner.organization_id, target.deal_id)
    expected = (
        req.expected_registry_revision if is_analysis else target.expected_revision
    )
    if row.revision != expected:
        raise register.RegisterConflict("stale registry revision before backup")
    handoffs = register._handoffs(session, row, lock=True)
    snapshot = {
        "schema": "ta.owner-mutation-preimage/1",
        "organization_id": owner.organization_id,
        "deal_id": row.deal_id,
        "registry_revision": row.revision,
        "registry": {
            "facts": row.facts,
            "title": deal.title,
            "customer_name": deal.customer_name,
            "archived_at": row.archived_at.isoformat() if row.archived_at else None,
            "identity_sha256": row.identity_sha256,
            "legacy_origin_sha256": row.legacy_origin_sha256,
            "native_workflow_status": deal.current_status,
            "handoffs": [
                {
                    "handoff_event_id": h.handoff_event_id,
                    "owner_event_id": h.owner_event_id,
                    "contract_id": h.contract_id,
                    "owner_outcome_revision": h.owner_outcome_revision,
                    "event_kind": h.event_kind,
                    "state": h.state,
                    "payload": h.payload,
                    "ack_receipt": h.ack_receipt,
                }
                for h in handoffs
            ],
        },
    }
    analysis_revision = None
    if is_analysis:
        head = analysis._head(
            session, owner.organization_id, row.deal_id, catalog, lock=True
        )
        analysis_revision = head.revision if head else 0
        if analysis_revision != target.expected_revision:
            raise register.RegisterConflict("stale analysis revision before backup")
        fields = list(
            session.scalars(
                select(OwnerTenderAnalysisField)
                .where(
                    OwnerTenderAnalysisField.organization_id == owner.organization_id,
                    OwnerTenderAnalysisField.deal_id == row.deal_id,
                )
                .order_by(
                    OwnerTenderAnalysisField.field_id, OwnerTenderAnalysisField.item_id
                )
                .limit(analysis.MAX_FIELDS_PER_DEAL + 1)
            )
        )
        if len(fields) > analysis.MAX_FIELDS_PER_DEAL:
            raise register.RegisterConflict("backup exceeds analysis bound")
        snapshot["analysis"] = {
            "revision": analysis_revision,
            "catalog_sha256": catalog.sha256,
            "fields": [
                {
                    "field_id": f.field_id,
                    "item_id": f.item_id,
                    "kind": f.kind,
                    "extracted": f.extracted,
                    "owner_override": f.owner_override,
                    "effective_state": f.effective_state,
                    "updated_revision": f.updated_revision,
                }
                for f in fields
            ],
        }
    raw = chat._json_bytes(snapshot)
    original_sha = chat._sha(snapshot)
    if len(raw) > 16 * 1024 * 1024:
        raise register.RegisterConflict("backup exceeds bounded private custody")
    backup = OwnerMutationPreimage(
        backup_id=str(uuid4()),
        organization_id=owner.organization_id,
        deal_id=row.deal_id,
        actor_id=owner.actor_id,
        operation=operation,
        request_sha256=request_digest(req),
        registry_revision=row.revision,
        analysis_revision=analysis_revision,
        snapshot_sha256=original_sha,
        snapshot=json_clone(raw),
        created_at=now,
    )
    session.add(backup)
    session.flush()
    reread = session.get(
        OwnerMutationPreimage, backup.backup_id, populate_existing=True
    )
    if (
        reread is None
        or reread.snapshot_sha256 != original_sha
        or chat._sha(reread.snapshot) != original_sha
        or chat._json_bytes(reread.snapshot) != raw
    ):
        raise register.RegisterConflict("recoverable preimage not confirmed")
    return backup


def json_clone(raw):
    import json

    return json.loads(raw)


def stage_receipt(
    session,
    owner,
    lane,
    operation,
    req,
    catalog,
    domain,
    kind,
    now,
    *,
    policy_sha=None,
    backup=None,
):
    noop = lane == "APPEND" and kind == "NO_CHANGE"
    if (
        domain.get("replayed")
        or len(domain["event_ids"]) != len(domain["event_pins"])
        or (
            noop
            and (domain["event_ids"] or domain["changed_fields"] or backup is not None)
        )
        or (not noop and not domain["event_ids"])
    ):
        raise register.RegisterConflict(
            "mutation receipt requires exact events or no-op"
        )
    after = domain["committed_revision"]
    before = after - len(domain["event_ids"])
    if lane == "PROTECTED" and (
        backup is None
        or backup.deal_id != domain["deal_id"]
        or backup.request_sha256 != request_digest(req)
        or before
        != (
            backup.analysis_revision
            if domain["stream"] == "analysis"
            else backup.registry_revision
        )
    ):
        raise register.RegisterConflict("mutation does not bind exact backup preimage")
    row = OwnerMutationReceipt(
        receipt_id=str(uuid4()),
        organization_id=owner.organization_id,
        deal_id=domain["deal_id"],
        actor_id=owner.actor_id,
        lane=lane,
        operation=operation,
        idempotency_key=request_key(req),
        request_sha256=request_digest(req),
        catalog_sha256=catalog.sha256,
        policy_sha256=policy_sha,
        backup_id=backup.backup_id if backup else None,
        change_kind=kind,
        before_revision=before,
        after_revision=after,
        domain_receipt=domain,
        created_at=now,
    )
    session.add(row)
    session.flush()
    return row.receipt_id


def verified_receipt(session, owner, receipt_id, *, lane):
    row = session.get(OwnerMutationReceipt, receipt_id, populate_existing=True)
    if (
        row is None
        or row.organization_id != owner.organization_id
        or row.actor_id != owner.actor_id
        or row.lane != lane
    ):
        raise register.RegisterConflict("mutation evidence receipt not confirmed")
    domain = row.domain_receipt
    if (
        domain["deal_id"] != row.deal_id
        or domain["committed_revision"] != row.after_revision
        or row.after_revision - row.before_revision != len(domain["event_ids"])
        or len(domain["event_ids"]) != len(domain["event_pins"])
        or (
            row.change_kind == "NO_CHANGE"
            and (lane != "APPEND" or domain["event_ids"] or domain["changed_fields"])
        )
        or (row.change_kind != "NO_CHANGE" and not domain["event_ids"])
    ):
        raise register.RegisterConflict("mutation evidence event binding mismatch")
    backup_state = {"state": "NOT_REQUIRED"}
    if lane == "PROTECTED":
        backup = session.get(
            OwnerMutationPreimage, row.backup_id, populate_existing=True
        )
        if (
            backup is None
            or (
                backup.organization_id,
                backup.deal_id,
                backup.actor_id,
                backup.request_sha256,
            )
            != (row.organization_id, row.deal_id, row.actor_id, row.request_sha256)
            or chat._sha(backup.snapshot) != backup.snapshot_sha256
        ):
            raise register.RegisterConflict("recoverable backup readback not confirmed")
        backup_state = {
            "state": "VERIFIED",
            "receipt_id": backup.backup_id,
            "sha256": backup.snapshot_sha256,
            "registry_revision": backup.registry_revision,
            "analysis_revision": backup.analysis_revision,
        }
    return row, backup_state
