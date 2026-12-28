"""Session-owned, tenant-scoped owner register. No unscoped legacy route or external action."""

import base64
import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, timedelta
from uuid import UUID, uuid4, uuid5

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from src.modules.deal_registry.models import Deal
from src.modules.event_log.models import EventRecord
from src.modules.owner_manual_register.chat_legacy_attach import ChatLegacyAttachProof
from src.modules.owner_manual_register.legacy_attach import (
    LegacyAttachProof,
    verify_attach,
)
from src.modules.owner_manual_register.models import (
    OwnerContractHandoff,
    OwnerManualTender,
    OwnerManualTenderEvent,
)
from src.modules.owner_manual_register.schemas import Command, Facts
from src.modules.status_engine.service import append_initial_status_history
from src.shared.enums import DealStatus, EventSeverity

CONTRACT_NS = UUID("6d89beab-eac1-4f00-9de9-95a069f3124f")


class RegisterConflict(ValueError):
    pass


@dataclass(frozen=True)
class OwnerPrincipal:
    """Server-side authenticated identity only; never deserialize from a request."""

    organization_id: str
    actor_id: str
    role: str
    allowed_legacy_deal_ids: frozenset[str] = field(default_factory=frozenset)
    legacy_attach_proof: LegacyAttachProof | ChatLegacyAttachProof | None = None


def _authorized(principal):
    if (
        not isinstance(principal, OwnerPrincipal)
        or principal.role != "owner"
        or not principal.organization_id
        or len(principal.organization_id) > 64
        or not principal.actor_id
        or len(principal.actor_id) > 128
    ):
        raise PermissionError("owner principal required")


def _hash(value):
    return hashlib.sha256(
        json.dumps(
            value, ensure_ascii=True, separators=(",", ":"), sort_keys=True
        ).encode()
    ).hexdigest()


def _identity(facts):
    return _hash(
        {"manual_id": facts.identity.manual_id}
        if facts.identity.manual_id
        else {"identity": facts.identity.model_dump(mode="json")}
    )


def _now(clock):
    if clock.utcoffset() is None:
        raise ValueError("aware clock required")
    return clock.astimezone(UTC)


def _future(facts, now):
    for evidence in (facts.owner_place_evidence, facts.competitor_winner_evidence):
        if evidence is None:
            continue
        if evidence.result_at_utc is not None and evidence.result_at_utc > now:
            raise RegisterConflict("owner result evidence timestamp in future")
        if (
            evidence.result_date is not None
            and evidence.result_date > (now + timedelta(hours=14)).date()
        ):
            raise RegisterConflict("owner result evidence calendar date in future")
    for value in (facts.submitted_at_utc, facts.outcome_at_utc):
        if value and value > now:
            raise RegisterConflict("owner fact date in future")
    # Calendar dates are owner-reported without an assumed timezone. A date
    # beyond tomorrow anywhere on Earth is impossible, but do not impute UTC.
    for value in (facts.submitted_date, facts.outcome_date):
        if value and value > (now + timedelta(hours=14)).date():
            raise RegisterConflict("owner calendar date in future")


def _fact_json(facts):
    return facts.model_dump(mode="json")


def _typed_facts(raw):
    return Facts.model_validate_json(json.dumps(raw))


def _row(session, org, deal_id):
    row = session.scalar(
        select(OwnerManualTender)
        .where(
            OwnerManualTender.organization_id == org,
            OwnerManualTender.deal_id == deal_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise LookupError("owner tender not found")
    deal = session.scalar(
        select(Deal)
        .where(Deal.deal_id == row.deal_id, Deal.is_deleted.is_(False))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if deal is None:
        raise RegisterConflict("canonical deal absent")
    return row, deal


def _view(row, deal, handoffs):
    return {
        "deal_id": deal.deal_id,
        "organization_id": row.organization_id,
        "revision": row.revision,
        "title": deal.title,
        "customer_name": deal.customer_name,
        **row.facts,
        # Legacy rows can lack these optional JSON keys. A read projects an
        # explicit unknown without rewriting historical row or audit bytes.
        "owner_place": row.facts.get("owner_place"),
        "owner_place_evidence": row.facts.get("owner_place_evidence"),
        "competitor_winner_kopecks": row.facts.get("competitor_winner_kopecks"),
        "competitor_winner_evidence": row.facts.get("competitor_winner_evidence"),
        "currency": "RUB",
        "source": "OWNER_REPORTED",
        "archived": row.archived_at is not None,
        "native_workflow_status": deal.current_status,
        "handoffs": [
            {
                "handoff_event_id": h.handoff_event_id,
                "contract_id": h.contract_id,
                "event_kind": h.event_kind,
                "state": h.state,
                "owner_outcome_revision": h.owner_outcome_revision,
            }
            for h in handoffs
        ],
    }


def _handoffs(session, row, *, lock=False):
    query = (
        select(OwnerContractHandoff)
        .where(
            OwnerContractHandoff.organization_id == row.organization_id,
            OwnerContractHandoff.deal_id == row.deal_id,
        )
        .order_by(OwnerContractHandoff.owner_outcome_revision)
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return list(session.scalars(query))


def list_owner_tenders(
    session: Session, principal: OwnerPrincipal, *, include_archived=False
):
    _authorized(principal)
    query = (
        select(OwnerManualTender, Deal)
        .join(Deal, Deal.deal_id == OwnerManualTender.deal_id)
        .where(
            OwnerManualTender.organization_id == principal.organization_id,
            Deal.is_deleted.is_(False),
        )
    )
    if not include_archived:
        query = query.where(OwnerManualTender.archived_at.is_(None))
    return [
        _view(row, deal, _handoffs(session, row))
        for row, deal in session.execute(query.order_by(OwnerManualTender.deal_id))
    ]


def lock_owner_reported_number(session, org, number):
    """Serialize ordinary same-number registrations across owner entry surfaces."""
    if number and session.get_bind().dialect.name == "postgresql":
        key = int.from_bytes(
            hashlib.sha256(("owner-number:" + _hash([org, number])).encode()).digest()[
                :8
            ],
            "big",
            signed=True,
        )
        session.execute(select(func.pg_advisory_xact_lock(key)))


def _check_owner_number(session, org, facts, *, exclude_deal_id=None):
    number = facts.identity.native_id or facts.reported_procedure_id
    if not number:
        return
    lock_owner_reported_number(session, org, number)
    query = (
        select(OwnerManualTender)
        .where(
            OwnerManualTender.organization_id == org,
            or_(
                OwnerManualTender.facts["identity"]["native_id"].as_string() == number,
                OwnerManualTender.facts["reported_procedure_id"].as_string() == number,
            ),
        )
        .execution_options(populate_existing=True)
    )
    if exclude_deal_id:
        query = query.where(OwnerManualTender.deal_id != exclude_deal_id)
    rows = list(session.scalars(query.limit(1001)))
    if len(rows) > 1000:
        raise RegisterConflict("owner source identity needs reconciliation")
    for row in rows:
        existing = row.facts.get("identity") or {}
        incoming = facts.identity
        # Only independently confirmed different lots of the same exact source
        # can share a procedure number. An unresolved manual number is not proof.
        if not (
            incoming.native_id
            and existing.get("native_id") == incoming.native_id
            and existing.get("authority_id") == incoming.authority_id
            and existing.get("namespace") == incoming.namespace
            and existing.get("lot_confirmed") is True
            and incoming.lot_confirmed
            and existing.get("lot_id") != incoming.lot_id
        ):
            raise RegisterConflict(
                "owner procedure identity needs duplicate reconciliation"
            )


def _create(session, principal, command, now):
    creation = command.create
    facts = creation.facts
    _future(facts, now)
    if not creation.attach_deal_id:
        _check_owner_number(session, principal.organization_id, facts)
    origin_sha = (
        _hash(facts.legacy_origin.model_dump(mode="json"))
        if facts.legacy_origin
        else None
    )
    if origin_sha is not None and session.scalar(
        select(OwnerManualTender.deal_id).where(
            OwnerManualTender.organization_id == principal.organization_id,
            OwnerManualTender.legacy_origin_sha256 == origin_sha,
        )
    ):
        raise RegisterConflict("legacy source row already registered")
    if session.scalar(
        select(OwnerManualTender.deal_id).where(
            OwnerManualTender.organization_id == principal.organization_id,
            OwnerManualTender.identity_sha256 == _identity(facts),
        )
    ):
        raise RegisterConflict("source identity already registered")
    if creation.attach_deal_id:
        if creation.attach_deal_id not in principal.allowed_legacy_deal_ids:
            raise PermissionError("existing legacy deal not bound to owner")
        deal = session.scalar(
            select(Deal)
            .where(Deal.deal_id == creation.attach_deal_id, Deal.is_deleted.is_(False))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            deal is None
            or session.get(OwnerManualTender, creation.attach_deal_id) is not None
        ):
            raise RegisterConflict("legacy deal unavailable")
        verify_attach(
            principal.legacy_attach_proof,
            org=principal.organization_id,
            deal=deal,
            command=command,
        )
        if (
            facts.identity.native_id
            and deal.procurement_number != facts.identity.native_id
        ):
            raise RegisterConflict("legacy number conflicts with source identity")
        if deal.title != creation.title or deal.customer_name != creation.customer_name:
            raise RegisterConflict(
                "attach must preserve canonical title and customer; edit separately"
            )
    else:
        native_id = facts.identity.native_id
        reported_id = native_id or facts.reported_procedure_id
        if reported_id and session.scalar(
            select(Deal.deal_id)
            .outerjoin(OwnerManualTender, OwnerManualTender.deal_id == Deal.deal_id)
            .where(
                Deal.procurement_number == reported_id,
                Deal.is_deleted.is_(False),
                OwnerManualTender.deal_id.is_(None),
            )
            .limit(1)
        ):
            raise RegisterConflict(
                "unscoped legacy identity requires explicit reconciliation"
            )
        deal = Deal(
            deal_id="DL-M-"
            + base64.b32encode(uuid4().bytes).decode("ascii").rstrip("="),
            title=creation.title,
            customer_name=creation.customer_name,
            procurement_number=native_id,
            procurement_channel="MANUAL",
            initial_source_type="manual_entry",
            direction_type="SERVICE"
            if facts.service_kind == "WEB_MAINTENANCE"
            else "OTHER",
            domain_type=facts.service_kind,
            current_status=DealStatus.NEW,
        )
        session.add(deal)
        session.flush()
        append_initial_status_history(
            session, deal_id=deal.deal_id, to_status=DealStatus.NEW
        )
        session.add(
            EventRecord(
                event_id="EVT-M-" + uuid4().hex,
                deal_id=deal.deal_id,
                event_code="deal_created",
                source_module_id="M-001",
                severity=EventSeverity.INFO,
            )
        )
    row = OwnerManualTender(
        deal_id=deal.deal_id,
        organization_id=principal.organization_id,
        identity_sha256=_identity(facts),
        legacy_origin_sha256=origin_sha,
        revision=1,
        facts=_fact_json(facts),
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    session.flush()
    return row, deal, facts


def _precision_changes(model, prefix):
    changes = model.model_dump(mode="json", exclude_unset=True)
    instant, calendar = prefix + "_at_utc", prefix + "_date"
    if changes.get(instant) is not None and calendar not in changes:
        changes[calendar] = None
    if changes.get(calendar) is not None and instant not in changes:
        changes[instant] = None
    return changes


def _ranking_changes(model):
    changes = model.model_dump(mode="json", exclude_unset=True)
    for value_field, evidence_field in (
        ("owner_place", "owner_place_evidence"),
        ("competitor_winner_kopecks", "competitor_winner_evidence"),
    ):
        if value_field in changes and changes[value_field] is None:
            # Explicit clearing retracts current attestation, preserving the
            # immutable prior event. Never erase because outcome changed.
            changes[evidence_field] = None
    return changes


def _update(row, deal, command, now):
    if row.revision != command.expected_revision:
        raise RegisterConflict("stale revision")
    facts = _typed_facts(row.facts)
    raw = dict(row.facts)
    op = command.operation
    if row.archived_at is not None and op != "RESTORE":
        raise RegisterConflict("restore archived record before editing")
    if op == "EDIT":
        changes = command.edit.model_dump(mode="json", exclude_unset=True)
        if not changes:
            raise RegisterConflict("empty edit")
        if "title" in changes:
            title = changes.pop("title")
            if title is None:
                raise RegisterConflict("title cannot be cleared")
            deal.title = title
        if "customer_name" in changes:
            deal.customer_name = changes.pop("customer_name")
        if "service_kind" in changes and facts.owner_outcome == "WON":
            raise RegisterConflict(
                "won service correction requires explicit outcome correction"
            )
        if (
            any(
                k in changes and changes[k] != raw[k]
                for k in ("reported_contract_state", "reported_contract_kopecks")
            )
            and not command.correction_reason
        ):
            raise RegisterConflict(
                "historical contract fact correction requires reason"
            )
        raw.update(changes)
    elif op == "RECORD_SUBMITTED":
        if facts.submitted and not command.correction_reason:
            raise RegisterConflict("submission correction requires reason")
        raw.update(_precision_changes(command.submit, "submitted"))
        raw["submitted"] = True
    elif op == "RETRACT_SUBMISSION":
        if (
            not facts.submitted
            or facts.owner_outcome != "PENDING"
            or not command.correction_reason
        ):
            raise RegisterConflict(
                "retraction requires submitted fact, pending outcome and correction reason"
            )
        raw.update(
            submitted=False,
            submitted_at_utc=None,
            submitted_date=None,
            offer_kopecks=None,
        )
    elif op == "RECORD_DECISION":
        raw.update(command.decision.model_dump(mode="json"))
    elif op == "RECORD_OUTCOME":
        if facts.owner_outcome != "PENDING" and not command.correction_reason:
            raise RegisterConflict("outcome correction requires reason")
        if command.outcome.owner_outcome != facts.owner_outcome:
            raw.update(outcome_at_utc=None, outcome_date=None, award_kopecks=None)
        changes = _precision_changes(command.outcome, "outcome")
        changes.pop("ranking", None)
        raw.update(changes)
        if command.outcome.ranking is not None:
            raw.update(_ranking_changes(command.outcome.ranking))
    elif op == "RECORD_RANKING":
        raw.update(_ranking_changes(command.ranking))
    elif op == "REQUEST_AWM_PREPARE":
        if (
            row.organization_id != "arvectum"
            or facts.owner_outcome != "WON"
            or facts.service_kind != "WEB_MAINTENANCE"
            or facts.reported_contract_state is not None
        ):
            raise RegisterConflict(
                "explicit AWM prepare requires owner-attested web win and no historical signed/active status"
            )
    elif op == "ARCHIVE":
        row.archived_at = now
    elif op == "RESTORE":
        if row.archived_at is None:
            raise RegisterConflict("record is not archived")
        row.archived_at = None
    updated = _typed_facts(raw)
    _future(updated, now)
    row.facts = _fact_json(updated)
    row.revision += 1
    row.updated_at = now
    deal.updated_at = now
    return updated


def _new_intent(row, deal, facts, event_id, kind, now):
    ident = str(uuid4())
    contract_id = str(
        uuid5(
            CONTRACT_NS,
            json.dumps(
                [row.organization_id, row.deal_id],
                ensure_ascii=True,
                separators=(",", ":"),
            ),
        )
    )
    payload = {
        "destination": "AWM_PREPARE",
        "service_kind": "WEB_MAINTENANCE",
        "outcome": facts.owner_outcome,
        "source": "OWNER_REPORTED",
        "organization_id": row.organization_id,
        "deal_id": row.deal_id,
        "handoff_event_id": ident,
        "owner_outcome_revision": row.revision,
        "contract_id": contract_id,
        "title": deal.title,
        "customer_name": deal.customer_name,
        "amount_kopecks": facts.award_kopecks,
        "currency": "RUB",
    }
    return OwnerContractHandoff(
        handoff_event_id=ident,
        owner_event_id=event_id,
        organization_id=row.organization_id,
        deal_id=row.deal_id,
        owner_outcome_revision=row.revision,
        contract_id=contract_id,
        event_kind=kind,
        state=(
            "REVIEW_REQUIRED"
            if kind == "AWM_PREPARE"
            and (
                len(deal.title) > 1024
                or (deal.customer_name is not None and len(deal.customer_name) > 1024)
                or (facts.award_kopecks is not None and facts.award_kopecks > 10**12)
            )
            else "PENDING"
        ),
        payload=payload,
        created_at=now,
    )


def _update_intents(row, deal, facts, previous, intents, event_id, now, *, command):
    if row.organization_id != "arvectum" or facts.service_kind != "WEB_MAINTENANCE":
        return
    new_won = facts.owner_outcome == "WON"
    active = [
        h
        for h in intents
        if h.event_kind == "AWM_PREPARE"
        and h.state in {"PENDING", "ACKNOWLEDGED", "REVIEW_REQUIRED"}
    ]
    archive = command.operation == "ARCHIVE"
    changed_seed = any(
        h.payload["title"] != deal.title
        or h.payload["customer_name"] != deal.customer_name
        or h.payload["amount_kopecks"] != facts.award_kopecks
        for h in active
    )
    if (
        not new_won
        or archive
        or changed_seed
        or facts.reported_contract_state is not None
    ):
        uncertain = False
        for h in active:
            if h.state == "PENDING" or (
                h.state == "REVIEW_REQUIRED" and h.ack_receipt is None
            ):
                h.state = "REVOKED"
            elif not archive:
                h.state = "REVIEW_REQUIRED"
                uncertain = True
        if uncertain:
            intents.append(
                _new_intent(row, deal, facts, event_id, "AWM_OUTCOME_CORRECTION", now)
            )
        # No automatic re-prepare after a change: owner must click again.
        return
    explicit_request = command.operation == "REQUEST_AWM_PREPARE"
    if explicit_request:
        if active:
            raise RegisterConflict(
                "preparation already requested; refresh exact owner record"
            )
        intents.append(_new_intent(row, deal, facts, event_id, "AWM_PREPARE", now))


def apply_owner_command(
    session: Session, principal: OwnerPrincipal, command: Command, *, clock
):
    """Caller owns one transaction; any exception must roll back. No commit here."""
    _authorized(principal)
    now = _now(clock)
    request = command.model_dump(mode="json", exclude_unset=True)
    fingerprint = _hash({"actor": principal.actor_id, "request": request})
    replay = session.scalar(
        select(OwnerManualTenderEvent).where(
            OwnerManualTenderEvent.organization_id == principal.organization_id,
            OwnerManualTenderEvent.idempotency_key == command.idempotency_key,
        )
    )
    if replay is not None:
        if replay.request_sha256 != fingerprint:
            raise RegisterConflict("idempotency conflict")
        return replay.result
    previous = None
    if command.operation == "CREATE":
        row, deal, facts = _create(session, principal, command, now)
        intents = []
    else:
        row, deal = _row(session, principal.organization_id, command.deal_id)
        previous = _typed_facts(row.facts)
        intents = _handoffs(session, row, lock=True)
        facts = _update(row, deal, command, now)
        if facts.reported_procedure_id != previous.reported_procedure_id:
            _check_owner_number(
                session, principal.organization_id, facts, exclude_deal_id=row.deal_id
            )
    event_id = str(uuid4())
    _update_intents(
        row,
        deal,
        facts,
        previous,
        intents,
        event_id,
        now,
        command=command,
    )
    result = _view(row, deal, intents)
    event = OwnerManualTenderEvent(
        event_id=event_id,
        organization_id=row.organization_id,
        deal_id=row.deal_id,
        revision=row.revision,
        actor_id=principal.actor_id,
        idempotency_key=command.idempotency_key,
        request_sha256=fingerprint,
        operation=command.operation,
        request=request,
        result=result,
        created_at=now,
    )
    session.add(event)
    session.flush()
    for intent in intents:
        session.add(intent)
    session.flush()
    return result


def list_owner_history(session: Session, principal: OwnerPrincipal, deal_id: str):
    """Bounded owner audit metadata; no raw request/evidence payload or other tenants."""
    _authorized(principal)
    # History is a pure scoped read; do not take legacy mutation locks.
    anchor = session.scalar(
        select(OwnerManualTender.deal_id)
        .join(Deal, Deal.deal_id == OwnerManualTender.deal_id)
        .where(
            OwnerManualTender.organization_id == principal.organization_id,
            OwnerManualTender.deal_id == deal_id,
            Deal.is_deleted.is_(False),
        )
    )
    if anchor is None:
        raise LookupError("owner tender not found")
    events = session.scalars(
        select(OwnerManualTenderEvent)
        .where(
            OwnerManualTenderEvent.organization_id == principal.organization_id,
            OwnerManualTenderEvent.deal_id == deal_id,
        )
        .order_by(OwnerManualTenderEvent.revision.desc())
        .limit(200)
    )
    return [
        {
            "revision": event.revision,
            "operation": event.operation,
            "created_at": event.created_at.isoformat(),
            "source": "OWNER_REPORTED",
            "correction_reason": event.request.get("correction_reason"),
        }
        for event in events
    ]
