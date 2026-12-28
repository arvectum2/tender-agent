"""Tenant-scoped owner analysis with independent revision and immutable audit."""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import and_, false, select
from sqlalchemy.orm import Session

from src.modules.deal_registry.models import Deal

from .analysis_catalog import Catalog, load_catalog_by_sha
from .analysis_catalog_contract import catalog_compatible_predecessor
from .analysis_models import (
    OwnerTenderAnalysis,
    OwnerTenderAnalysisEvent,
    OwnerTenderAnalysisField,
)
from .analysis_schemas import (
    AnalysisCommand,
    Assertion,
    EvidenceRef,
    FactValue,
    FilterQuery,
    typed_value,
)
from .models import OwnerManualTender
from .schemas import Facts, RecordRanking
from .service import OwnerPrincipal, RegisterConflict, _authorized

MAX_FIELDS_PER_DEAL = 5000
MAX_QUERY_DEALS = 1000


@dataclass(frozen=True, slots=True)
class ExtractionPrincipal:
    """Server-side qualified source preparation actor; never mounted by owner UI."""

    organization_id: str
    actor_id: str
    role: str = "analysis_extractor"
    admitted_source_revisions: frozenset[str] = frozenset()
    admitted_verified_assertions: frozenset[str] = frozenset()
    admitted_derivation_parent_pins: frozenset[str] = frozenset()
    supersedes_source_revisions: frozenset[tuple[str, str]] = frozenset()


def _hash(value):
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    ).hexdigest()


def _clock(value):
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("aware clock required")
    return value.astimezone(UTC)


def _principal(principal, *, extract=False):
    if extract:
        if (
            type(principal) is not ExtractionPrincipal
            or principal.role != "analysis_extractor"
            or not principal.organization_id
            or len(principal.organization_id) > 64
            or not principal.actor_id
            or len(principal.actor_id) > 128
        ):
            raise PermissionError("qualified extraction principal required")
    else:
        _authorized(principal)
    return principal.organization_id


def _anchor(session, org, deal_id, *, lock=False, mutable=False):
    q = (
        select(OwnerManualTender)
        .join(Deal, Deal.deal_id == OwnerManualTender.deal_id)
        .where(
            OwnerManualTender.organization_id == org,
            OwnerManualTender.deal_id == deal_id,
            Deal.is_deleted.is_(False),
        )
    )
    if lock:
        q = q.with_for_update(of=OwnerManualTender).execution_options(
            populate_existing=True
        )
    row = session.scalar(q.execution_options(populate_existing=True))
    if row is None:
        raise LookupError("owner tender not found")
    if mutable and row.archived_at is not None:
        raise RegisterConflict("archived tender analysis is read-only")
    return row


def _head(session, org, deal_id, catalog, *, lock=False):
    q = select(OwnerTenderAnalysis).where(
        OwnerTenderAnalysis.organization_id == org,
        OwnerTenderAnalysis.deal_id == deal_id,
    )
    if lock:
        q = q.with_for_update().execution_options(populate_existing=True)
    h = session.scalar(q.execution_options(populate_existing=True))
    if h is not None and h.catalog_sha256 != catalog.sha256:
        raise RegisterConflict("analysis catalog change requires explicit migration")
    return h


def _unknown():
    return {
        "state": "UNKNOWN",
        "value": None,
        "origin": None,
        "verification": "UNVERIFIED",
        "verified": False,
        "evidence_refs": [],
        "source_revision": None,
        "as_of_utc": None,
        "assertion_ids": [],
        "owner_override_id": None,
        "review_required": True,
    }


def _time(value):
    return datetime.fromisoformat(value)


def _semantic(kind, value):
    if kind == "DECIMAL":
        return Decimal(value)
    if kind == "MONEY":
        return (value["currency"], value["minor"])
    if kind == "DATE":
        return date.fromisoformat(value)
    if kind == "DATETIME":
        return _time(value).astimezone(UTC)
    return value


def _claim_key(spec, fact):
    return (
        fact.state,
        _semantic(spec.kind, fact.value) if fact.state == "KNOWN" else None,
    )


def _effective(spec, extracted, override):
    if override is not None:
        f = FactValue.model_validate(override["fact"])
        spec.validate(f)
        return {
            **_unknown(),
            **f.model_dump(mode="json"),
            "origin": "OWNER",
            "evidence_refs": override["evidence_refs"],
            "as_of_utc": override["as_of_utc"],
            "override_reason": override["reason"],
            "owner_override_id": override["assertion_id"],
            "assertion_ids": [override["assertion_id"]],
            "review_required": f.state != "KNOWN",
        }
    claims = [Assertion.model_validate(x) for x in extracted]
    for a in claims:
        spec.validate(a.fact)
    if not claims:
        return _unknown()
    verified = [a for a in claims if a.origin == "DECLARED" and a.verified]
    inferred = [a for a in claims if a.origin == "INFERRED"]
    selected = verified or inferred
    if not selected:
        selected = claims
        effective = _unknown()
    else:
        effective = None
    refs = {}
    for a in selected:
        for e in a.evidence_refs:
            d = e.model_dump(mode="json")
            refs[_hash(d)] = d
    evidence = [refs[k] for k in sorted(refs)]
    revisions = {a.source_revision for a in selected}
    ids = sorted(a.assertion_id for a in selected)
    common = {
        "evidence_refs": evidence,
        "source_revision": next(iter(revisions)) if len(revisions) == 1 else None,
        "as_of_utc": max((a.observed_at_utc for a in selected), key=_time),
        "assertion_ids": ids,
    }
    if effective is not None:
        return {**effective, **common}
    keys = {_claim_key(spec, a.fact) for a in selected}
    if len(keys) != 1 or len(revisions) != 1:
        return {**_unknown(), **common, "state": "CONFLICT"}
    f = selected[0].fact
    pending_revision = any(a.source_revision not in revisions for a in claims)
    return {
        **_unknown(),
        **common,
        **f.model_dump(mode="json"),
        "origin": selected[0].origin,
        "verification": selected[0].verification,
        "verified": selected[0].verified,
        "review_required": pending_revision
        or not selected[0].verified
        or f.state != "KNOWN",
    }


def _normal_fact(spec, fact):
    spec.validate(fact)
    if fact.state == "KNOWN":
        value = typed_value(
            spec.kind,
            fact.value,
            enum_values=spec.enum_values,
            allow_negative=spec.allow_negative,
        )
        return FactValue(state="KNOWN", value=value)
    return fact


def assertion_admission_digest(
    assertion, spec, *, organization_id, deal_id, item_id=None
):
    normalized = _normal_fact(spec, assertion.fact)
    return _hash(
        {
            "organization_id": organization_id,
            "deal_id": deal_id,
            "field_id": spec.field_id,
            "item_id": item_id,
            "assertion": assertion.model_copy(
                update={"value": normalized.value}
            ).model_dump(mode="json"),
        }
    )


def derivation_parent_admission_digest(
    *,
    organization_id,
    deal_id,
    field_id,
    item_id,
    child_assertion_id,
    parent_assertion_id,
):
    return _hash(
        {
            "organization_id": organization_id,
            "deal_id": deal_id,
            "field_id": field_id,
            "item_id": item_id,
            "child_assertion_id": child_assertion_id,
            "parent_assertion_id": parent_assertion_id,
        }
    )


def _merge_extraction(principal, prior, incoming, spec, *, deal_id, item_id):
    old = [Assertion.model_validate(x) for x in prior]
    if not incoming:
        raise ValueError("explicit unknown assertion required, not empty extraction")
    if len({a.source_revision for a in incoming}) != 1:
        raise ValueError("one extraction command must bind one source revision")
    if len({a.assertion_id for a in incoming}) != len(incoming):
        raise ValueError("duplicate assertion identity")
    if old and min(_time(a.observed_at_utc) for a in incoming) < max(
        _time(a.observed_at_utc) for a in old
    ):
        raise RegisterConflict("stale source observation")
    verified_old = {
        a.source_revision for a in old if a.verified and a.origin == "DECLARED"
    }
    new_rev = incoming[0].source_revision
    verified_new = any(a.verified and a.origin == "DECLARED" for a in incoming)
    if verified_new and new_rev not in principal.admitted_source_revisions:
        raise PermissionError("source revision not independently admitted")
    if any(
        a.verified
        and assertion_admission_digest(
            a,
            spec,
            organization_id=principal.organization_id,
            deal_id=deal_id,
            item_id=item_id,
        )
        not in principal.admitted_verified_assertions
        for a in incoming
    ):
        raise PermissionError("exact verified assertion not admitted")
    same_field_parents = frozenset(a.assertion_id for a in old if a.verified)
    if any(
        parent not in same_field_parents
        and derivation_parent_admission_digest(
            organization_id=principal.organization_id,
            deal_id=deal_id,
            field_id=spec.field_id,
            item_id=item_id,
            child_assertion_id=a.assertion_id,
            parent_assertion_id=parent,
        )
        not in principal.admitted_derivation_parent_pins
        for a in incoming
        for e in a.evidence_refs
        if e.kind == "DERIVATION"
        for parent in e.parent_assertion_ids
    ):
        raise PermissionError(
            "derivation parent proof not independently admitted for this occurrence"
        )
    if verified_new and verified_old - {new_rev}:
        if not all(
            (previous, new_rev) in principal.supersedes_source_revisions
            for previous in verified_old - {new_rev}
        ):
            raise RegisterConflict("source revision supersession unproven")
        old = [a for a in old if a.source_revision == new_rev]
    by_id = {a.assertion_id: a for a in old}
    for a in incoming:
        if a.assertion_id in by_id and a != by_id[a.assertion_id]:
            raise RegisterConflict("reused assertion identity changed")
        by_id[a.assertion_id] = a
    if len(by_id) > 64:
        raise RegisterConflict(
            "current assertion bound reached; qualified reconciliation required"
        )
    return [a.model_dump(mode="json") for a in by_id.values()]


def _field_view(spec, row=None):
    if row is None:
        return {
            "field_id": spec.field_id,
            "item_id": None,
            "kind": spec.kind,
            "extracted": [],
            "owner_override": None,
            "effective": _unknown(),
            "updated_revision": 0,
        }
    if row.kind != spec.kind:
        raise RegisterConflict("stored field kind differs from catalog")
    current = _effective(spec, row.extracted, row.owner_override)
    if current["state"] != row.effective_state:
        raise RegisterConflict("stored effective state inconsistent")
    return {
        "field_id": row.field_id,
        "item_id": row.item_id or None,
        "kind": row.kind,
        "extracted": row.extracted,
        "owner_override": row.owner_override,
        "effective": current,
        "updated_revision": row.updated_revision,
    }


def _canonical_view(spec, anchor, deal):
    base = _field_view(spec)
    path = spec.canonical_projection
    if path.startswith("facts."):
        value = anchor.facts
        for component in path.split(".")[1:]:
            value = value.get(component) if isinstance(value, dict) else None
    else:
        value = getattr(deal, path)
    if value is None or value == "UNKNOWN":
        return {
            **base,
            "canonical_projection": path,
            "registry_revision": anchor.revision,
        }
    if path in ("facts.owner_place", "facts.competitor_winner_kopecks"):
        value_name, evidence_name, stages = (
            (
                "owner_place",
                "owner_place_evidence",
                {"PUBLISHED_RANKING", "FINAL_PROTOCOL"},
            )
            if path == "facts.owner_place"
            else (
                "competitor_winner_kopecks",
                "competitor_winner_evidence",
                {"FINAL_PROTOCOL", "PUBLISHED_WINNER_RESULT"},
            )
        )
        try:
            pair = RecordRanking.model_validate_json(
                json.dumps(
                    {value_name: value, evidence_name: anchor.facts.get(evidence_name)},
                    allow_nan=False,
                )
            )
            proof = getattr(pair, evidence_name)
            if (
                proof is None
                or proof.stage not in stages
                or (
                    value_name == "owner_place"
                    and anchor.facts.get("submitted") is not True
                )
            ):
                raise ValueError("incomplete reported result evidence")
            if value_name == "owner_place":
                # Reuse exact owner-domain chronology, including mixed date/instant
                # precision. A corrupt historical raw rank is not a known value.
                Facts.model_validate_json(json.dumps(anchor.facts, allow_nan=False))
        except (TypeError, ValueError):
            return {
                **base,
                "canonical_projection": path,
                "registry_revision": anchor.revision,
                "canonical_evidence_state": "MISSING_OR_INVALID_OWNER_ATTESTATION",
            }
        value = {"minor": value, "currency": "RUB"} if spec.kind == "MONEY" else value
        fact = FactValue(state="KNOWN", value=value)
        spec.validate(fact)
        evidence = proof.model_dump(mode="json")
        return {
            **base,
            "canonical_projection": path,
            "registry_revision": anchor.revision,
            "canonical_evidence_state": "OWNER_ATTESTED_NOT_VERIFIED",
            "canonical_evidence": evidence,
            "effective": {
                **_unknown(),
                **fact.model_dump(mode="json"),
                "origin": "OWNER",
                "verification": "UNVERIFIED",
                "review_required": True,
                "as_of_utc": evidence["result_at_utc"],
            },
        }
    if spec.kind == "MONEY":
        value = {"minor": value, "currency": "RUB"}
    fact = FactValue(state="KNOWN", value=value)
    spec.validate(fact)
    return {
        **base,
        "canonical_projection": path,
        "registry_revision": anchor.revision,
        "effective": {
            **_unknown(),
            **fact.model_dump(mode="json"),
            "origin": "OWNER",
            "review_required": False,
            "as_of_utc": anchor.updated_at.isoformat(),
        },
    }


def get_analysis(
    session: Session, principal: OwnerPrincipal, deal_id: str, *, catalog: Catalog
):
    org = _principal(principal)
    anchor = _anchor(session, org, deal_id)
    canonical_revision = anchor.revision
    deal = session.scalar(
        select(Deal)
        .where(Deal.deal_id == deal_id, Deal.is_deleted.is_(False))
        .execution_options(populate_existing=True)
    )
    head = _head(session, org, deal_id, catalog)
    revision = head.revision if head else 0
    rows = session.scalars(
        select(OwnerTenderAnalysisField)
        .where(
            OwnerTenderAnalysisField.organization_id == org,
            OwnerTenderAnalysisField.deal_id == deal_id,
        )
        .order_by(OwnerTenderAnalysisField.field_id, OwnerTenderAnalysisField.item_id)
        .limit(MAX_FIELDS_PER_DEAL + 1)
        .execution_options(populate_existing=True)
    ).all()
    if (
        deal is None
        or len(rows) > MAX_FIELDS_PER_DEAL
        or (head is None and rows)
        or any(r.updated_revision > revision for r in rows)
    ):
        raise RegisterConflict("analysis field bound or orphan")
    current = {
        (r.field_id, r.item_id): _field_view(
            catalog.lookup(r.field_id, r.item_id or None), r
        )
        for r in rows
    }
    for spec in catalog.fields.values():
        key = (spec.field_id, "")
        if spec.canonical_projection is not None:
            if key in current:
                raise RegisterConflict(
                    "canonical projection must not be separately stored"
                )
            current[key] = _canonical_view(spec, anchor, deal)
        elif spec.group is None and key not in current:
            current[key] = _field_view(spec)
    # Prevent mixed revisions even in a caller's default READ COMMITTED transaction.
    fresh = _head(session, org, deal_id, catalog)
    if (fresh.revision if fresh else 0) != revision or _anchor(
        session, org, deal_id
    ).revision != canonical_revision:
        raise RegisterConflict("analysis changed during read; refresh")
    return {
        "deal_id": deal_id,
        "analysis_revision": revision,
        "registry_revision": canonical_revision,
        "catalog_version": catalog.version,
        "catalog_sha256": catalog.sha256,
        "fields": [current[key] for key in sorted(current)],
    }


def _replay_analysis_result(
    session, principal, command, *, catalog, spec, data, prior, fingerprint
):
    """Authenticate one immutable receipt, including the exact known predecessor.

    The current command/policy is already validated. Do not regenerate a receipt,
    silently rewrite an old fingerprint, or replay current values as history.
    """
    result = prior.result
    request = prior.request
    if type(result) is not dict or type(request) is not dict:
        raise RegisterConflict("analysis idempotency receipt inconsistent")
    previous_sha = result.get("catalog_sha256")
    field = result.get("field")
    if (
        prior.organization_id != principal.organization_id
        or prior.deal_id != command.deal_id
        or prior.actor_id != principal.actor_id
        or prior.operation != command.operation
        or prior.idempotency_key != command.idempotency_key
        or prior.revision != command.expected_revision + 1
        or result.get("deal_id") != command.deal_id
        or result.get("analysis_revision") != prior.revision
        or result.get("event_id") != prior.event_id
        or type(field) is not dict
        or field.get("field_id") != command.field_id
        or field.get("item_id") != command.item_id
        or field.get("kind") != spec.kind
        or field.get("updated_revision") != prior.revision
        or type(request.get("command")) is not dict
        or _hash(request["command"]) != _hash(data)
    ):
        raise RegisterConflict("analysis idempotency conflict")
    # Only a matching active header may replay, regardless of prior revision.
    head = _head(
        session, principal.organization_id, command.deal_id, catalog, lock=True
    )
    if head is None or head.revision < prior.revision:
        raise RegisterConflict("analysis idempotency receipt inconsistent")
    if previous_sha != catalog.sha256:
        if type(previous_sha) is not str or not catalog_compatible_predecessor(
            catalog.sha256, previous_sha
        ):
            raise RegisterConflict("analysis idempotency conflict")
        historical = load_catalog_by_sha(previous_sha)
        admitted_current = load_catalog_by_sha(catalog.sha256)
        # Exact frozen catalogues only; field metadata must be unchanged.
        if (
            catalog != admitted_current
            or historical.fields.get(command.field_id) != spec
        ):
            raise RegisterConflict("analysis idempotency conflict")
        fingerprint = _hash(
            {
                "actor": principal.actor_id,
                "role": principal.role,
                "catalog": previous_sha,
                "request": data,
            }
        )
    if prior.request_sha256 != fingerprint:
        raise RegisterConflict("analysis idempotency conflict")
    return result


def apply_analysis_command(
    session: Session,
    principal: OwnerPrincipal | ExtractionPrincipal,
    command: AnalysisCommand,
    *,
    catalog: Catalog,
    clock: datetime,
):
    """Only the caller owns transaction/commit. No lifecycle, handoff or external call."""
    if type(command) is not AnalysisCommand:
        raise TypeError("typed analysis command required")
    org = _principal(principal, extract=command.operation == "REPLACE_EXTRACTION")
    now = _clock(clock)
    spec = catalog.lookup(command.field_id, command.item_id)
    if spec.canonical_projection is not None:
        raise PermissionError("canonical projection cannot be written as analysis")
    if command.operation != "REPLACE_EXTRACTION" and not spec.owner_editable:
        raise PermissionError("canonical projection field is read-only in analysis")
    normal_fact = _normal_fact(spec, command.fact) if command.fact is not None else None
    incoming = []
    for assertion in command.assertions or []:
        normalized = _normal_fact(spec, assertion.fact)
        if _time(assertion.observed_at_utc) > now:
            raise ValueError("future extraction observation")
        incoming.append(assertion.model_copy(update={"value": normalized.value}))
        if spec.read_only_origin == "AI_ASSESSMENT" and assertion.origin != "INFERRED":
            raise ValueError("AI recommendation is inference, not declared fact")
        if (
            spec.read_only_origin == "SOURCE_OBSERVATION"
            and assertion.origin != "DECLARED"
        ):
            raise ValueError("source observation requires declared evidence")
    if any(
        _time(e.observed_at_utc) > now or e.kind == "OWNER_ATTESTATION"
        for e in command.evidence_refs
    ):
        raise ValueError("owner evidence time/origin mismatch")
    data = command.model_dump(mode="json")
    # Preserve the exact pre-chat idempotency fingerprint for old callers.
    if command.expected_registry_revision is None:
        data.pop("expected_registry_revision")
    if command.source_batch_id is None:
        data.pop("source_batch_id")
        data.pop("source_batch_sha256")
    fingerprint = _hash(
        {
            "actor": principal.actor_id,
            "role": principal.role,
            "catalog": catalog.sha256,
            "request": data,
        }
    )
    # Serialize all changes for this owner-deal, including first header creation
    # and replay. Legacy canonical status/archive lock uses the same parent.
    anchor = _anchor(session, org, command.deal_id, lock=True)
    prior = session.scalar(
        select(OwnerTenderAnalysisEvent).where(
            OwnerTenderAnalysisEvent.organization_id == org,
            OwnerTenderAnalysisEvent.idempotency_key == command.idempotency_key,
        )
    )
    if prior is not None:
        return _replay_analysis_result(
            session,
            principal,
            command,
            catalog=catalog,
            spec=spec,
            data=data,
            prior=prior,
            fingerprint=fingerprint,
        )
    if (
        command.expected_registry_revision is not None
        and anchor.revision != command.expected_registry_revision
    ):
        raise RegisterConflict("stale registry revision")
    _anchor(session, org, command.deal_id, mutable=True)
    head = _head(session, org, command.deal_id, catalog, lock=True)
    previous = head.revision if head else 0
    if previous != command.expected_revision:
        raise RegisterConflict("stale analysis revision")
    if command.item_id is not None:
        if command.operation == "REPLACE_EXTRACTION" and command.item_id.startswith(
            "manual:"
        ):
            raise PermissionError(
                "source assertion cannot impersonate manual occurrence"
            )
        if command.operation == "SET_OVERRIDE":
            related_ids = [
                f.field_id for f in catalog.fields.values() if f.group == spec.group
            ]
            existing_item = session.scalar(
                select(OwnerTenderAnalysisField.item_id)
                .where(
                    OwnerTenderAnalysisField.organization_id == org,
                    OwnerTenderAnalysisField.deal_id == command.deal_id,
                    OwnerTenderAnalysisField.field_id.in_(related_ids),
                    OwnerTenderAnalysisField.item_id == command.item_id,
                )
                .limit(1)
            )
            if existing_item is None:
                suffix = command.item_id.removeprefix("manual:")
                if (
                    not command.item_id.startswith("manual:")
                    or str(UUID(suffix)) != suffix
                ):
                    raise ValueError(
                        "new owner occurrence needs stable server-generated manual UUID"
                    )
    key = (org, command.deal_id, command.field_id, command.item_id or "")
    row = session.get(OwnerTenderAnalysisField, key, populate_existing=True)
    if row is not None and row.updated_revision > previous:
        raise RegisterConflict("stored field revision exceeds analysis head")
    before = _field_view(spec, row)
    entries = (
        _merge_extraction(
            principal,
            row.extracted if row else [],
            incoming,
            spec,
            deal_id=command.deal_id,
            item_id=command.item_id,
        )
        if command.operation == "REPLACE_EXTRACTION"
        else None
    )
    if command.operation == "CLEAR_OVERRIDE" and (
        row is None or row.owner_override is None
    ):
        raise RegisterConflict("no explicit override to clear")
    if row is None:
        from sqlalchemy import func

        count = session.scalar(
            select(func.count())
            .select_from(OwnerTenderAnalysisField)
            .where(
                OwnerTenderAnalysisField.organization_id == org,
                OwnerTenderAnalysisField.deal_id == command.deal_id,
            )
        )
        if count >= MAX_FIELDS_PER_DEAL:
            raise RegisterConflict("analysis occurrence bound reached")
    revision = previous + 1
    if head is None:
        head = OwnerTenderAnalysis(
            organization_id=org,
            deal_id=command.deal_id,
            revision=revision,
            catalog_sha256=catalog.sha256,
            updated_at=now,
        )
        session.add(head)
        session.flush()
    else:
        head.revision = revision
        head.updated_at = now
    event_id = str(uuid4())
    if row is None:
        row = OwnerTenderAnalysisField(
            organization_id=org,
            deal_id=command.deal_id,
            field_id=command.field_id,
            item_id=command.item_id or "",
            kind=spec.kind,
            extracted=[],
            owner_override=None,
            effective_state="UNKNOWN",
            updated_revision=revision,
        )
        session.add(row)
    if command.operation == "SET_OVERRIDE":
        attestation = EvidenceRef(
            kind="OWNER_ATTESTATION",
            ref_id=event_id,
            observed_at_utc=now.isoformat().replace("+00:00", "Z"),
        )
        row.owner_override = {
            "fact": normal_fact.model_dump(mode="json"),
            "actor_id": principal.actor_id,
            "reason": command.reason,
            "evidence_refs": [
                e.model_dump(mode="json") for e in [attestation, *command.evidence_refs]
            ],
            "assertion_id": event_id,
            "event_id": event_id,
            "as_of_utc": now.isoformat().replace("+00:00", "Z"),
        }
    elif command.operation == "CLEAR_OVERRIDE":
        row.owner_override = None
    else:
        row.extracted = entries
    row.effective_state = _effective(spec, row.extracted, row.owner_override)["state"]
    row.updated_revision = revision
    after = _field_view(spec, row)
    result = {
        "deal_id": command.deal_id,
        "analysis_revision": revision,
        "catalog_sha256": catalog.sha256,
        "field": after,
        "event_id": event_id,
    }
    session.add(
        OwnerTenderAnalysisEvent(
            event_id=event_id,
            organization_id=org,
            deal_id=command.deal_id,
            revision=revision,
            actor_id=principal.actor_id,
            idempotency_key=command.idempotency_key,
            request_sha256=fingerprint,
            operation=command.operation,
            request={"command": data, "before": before},
            result=result,
            created_at=now,
        )
    )
    session.flush()
    return result


def list_analysis_history(
    session: Session, principal: OwnerPrincipal, deal_id: str, *, limit=100
):
    org = _principal(principal)
    _anchor(session, org, deal_id)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("history limit")
    events = session.scalars(
        select(OwnerTenderAnalysisEvent)
        .where(
            OwnerTenderAnalysisEvent.organization_id == org,
            OwnerTenderAnalysisEvent.deal_id == deal_id,
        )
        .order_by(OwnerTenderAnalysisEvent.revision.desc())
        .limit(limit)
    ).all()
    return [
        {
            "event_id": e.event_id,
            "analysis_revision": e.revision,
            "operation": e.operation,
            "field_id": e.request["command"]["field_id"],
            "item_id": e.request["command"]["item_id"],
            "reason": e.request["command"]["reason"],
            "actor_id": e.actor_id,
            "created_at": e.created_at.isoformat(),
        }
        for e in events
    ]


_BASIS = {
    "sla.urgent_response_minutes": "sla.response_time_basis",
    "sla.ordinary_response_minutes": "sla.response_time_basis",
    "sla.urgent_resolution_minutes": "sla.resolution_time_basis",
    "sla.ordinary_resolution_minutes": "sla.resolution_time_basis",
    "sla.acceptance_days": "sla.acceptance_time_basis",
    "sla.reporting_interval_days": "sla.reporting_time_basis",
    "economics.billing_interval_days": "economics.billing_time_basis",
}


def _related_unit(spec):
    if spec.field_id in _BASIS:
        return _BASIS[spec.field_id]
    return spec.unit if spec.unit and "." in spec.unit else None


def _query_values(spec, predicate, catalog):
    op = predicate.operator
    if op not in spec.filter_ops:
        raise ValueError("operator not admitted for field")
    if op == "STATE":
        if predicate.unit is not None:
            raise ValueError("state filter does not compare units")
        return ()
    relative = _related_unit(spec)
    if relative:
        if predicate.unit is None:
            raise ValueError("explicit comparable unit/time basis required")
        unit_field = catalog.fields[relative]
        unit_field.validate(FactValue(state="KNOWN", value=predicate.unit))
    elif predicate.unit is not None and predicate.unit != spec.unit:
        raise ValueError("unit differs from catalog")
    if op in ("IN", "BETWEEN"):
        values = predicate.value
        if (
            type(values) is not list
            or (op == "BETWEEN" and len(values) != 2)
            or (op == "IN" and not 1 <= len(values) <= 32)
        ):
            raise ValueError("operator requires bounded exact value array")
    else:
        values = [predicate.value]
    normalized = [
        _normal_fact(spec, FactValue(state="KNOWN", value=v)).value for v in values
    ]
    if op == "BETWEEN":
        low, high = (_semantic(spec.kind, v) for v in normalized)
        if spec.kind == "MONEY" and low[0] != high[0]:
            raise ValueError("range currency mismatch")
        if low > high:
            raise ValueError("reversed range")
    return normalized


def _effective_match(spec, predicate, expected, value, unit_value):
    effective = value["effective"]
    if predicate.operator == "STATE":
        return effective["state"] == predicate.value
    if effective["state"] != "KNOWN":
        return False
    if effective["origin"] == "INFERRED" and not predicate.include_inferred:
        return False
    if effective["review_required"] and effective["origin"] != "INFERRED":
        return False
    if _related_unit(spec):
        if unit_value is None:
            return False
        u = unit_value["effective"]
        if (
            u["state"] != "KNOWN"
            or u["value"] != predicate.unit
            or u["review_required"]
        ):
            return False
    current = _semantic(spec.kind, effective["value"])
    targets = [_semantic(spec.kind, v) for v in expected]
    # Different currencies are not comparable; IN may explicitly list several currencies.
    if (
        spec.kind == "MONEY"
        and predicate.operator != "IN"
        and any(x[0] != current[0] for x in targets)
    ):
        return False
    if predicate.operator == "EQ":
        return current == targets[0]
    if predicate.operator == "IN":
        return current in targets
    if predicate.operator == "CONTAINS":
        return targets[0].casefold() in current.casefold()
    if predicate.operator == "LE":
        return current <= targets[0]
    if predicate.operator == "GE":
        return current >= targets[0]
    if predicate.operator == "BETWEEN":
        return targets[0] <= current <= targets[1]
    raise ValueError("unsupported filter operation")


def _matches(snapshot, prepared, catalog, *, matcher=_effective_match):
    fields = {(x["field_id"], x["item_id"]): x for x in snapshot["fields"]}
    groups = {}
    for spec, pred, values in prepared:
        groups.setdefault(spec.group, []).append((spec, pred, values))
    for group, predicates in groups.items():
        if group is None:
            items = [None]
        else:
            items = sorted(
                {
                    item
                    for (fid, item) in fields
                    if item is not None and catalog.fields[fid].group == group
                }
            )
            # No observed occurrence is unknown coverage, not a negative item.
            if not items:
                if all(
                    p.operator == "STATE" and p.value == "UNKNOWN"
                    for _, p, _ in predicates
                ):
                    continue
                return False

        def one(item, predicates=predicates):
            for spec, pred, values in predicates:
                field = fields.get((spec.field_id, item), {"effective": _unknown()})
                relative = _related_unit(spec)
                unit = fields.get((relative, item)) if relative else None
                if not matcher(spec, pred, values, field, unit):
                    return False
            return True

        if not any(one(item) for item in items):
            return False
    return True


def _sort_policy(query, catalog):
    if query.sort_field_id is None:
        return None
    spec = catalog.fields.get(query.sort_field_id)
    if spec is None or spec.group is not None:
        raise ValueError("sort requires a scalar catalog field")
    relative = _related_unit(spec)
    if relative:
        if query.sort_unit is None:
            raise ValueError("sort requires explicit comparable unit/time basis")
        catalog.fields[relative].validate(
            FactValue(state="KNOWN", value=query.sort_unit)
        )
    elif query.sort_unit is not None and query.sort_unit != spec.unit:
        raise ValueError("sort unit differs from catalog")
    if (spec.kind == "MONEY") != (query.sort_currency is not None):
        raise ValueError("money sort requires one explicit currency")
    return spec


def _search_snapshots(session, org, query, catalog, wanted):
    """One joined read snapshot (no per-deal query fan-out)."""
    eligible = (
        select(OwnerManualTender.deal_id)
        .join(Deal, Deal.deal_id == OwnerManualTender.deal_id)
        .where(OwnerManualTender.organization_id == org, Deal.is_deleted.is_(False))
    )
    if not query.include_archived:
        eligible = eligible.where(OwnerManualTender.archived_at.is_(None))
    if query.after_deal_id is not None and query.sort_field_id is None:
        eligible = eligible.where(OwnerManualTender.deal_id > query.after_deal_id)
    eligible = (
        eligible.order_by(OwnerManualTender.deal_id)
        .limit(MAX_QUERY_DEALS + 1)
        .cte("eligible_deals")
    )
    head = OwnerTenderAnalysis
    field = OwnerTenderAnalysisField
    # Include all fields within a requested repeated section to distinguish
    # absent coverage from an observed occurrence with a missing field.
    where_fields = field.field_id.in_(wanted) if wanted else false()
    q = (
        select(OwnerManualTender, Deal, head, field)
        .select_from(OwnerManualTender)
        .join(eligible, eligible.c.deal_id == OwnerManualTender.deal_id)
        .join(Deal, Deal.deal_id == OwnerManualTender.deal_id)
        .outerjoin(
            head,
            and_(
                head.organization_id == OwnerManualTender.organization_id,
                head.deal_id == OwnerManualTender.deal_id,
            ),
        )
        .outerjoin(
            field,
            and_(
                field.organization_id == OwnerManualTender.organization_id,
                field.deal_id == OwnerManualTender.deal_id,
                where_fields,
            ),
        )
        .where(OwnerManualTender.organization_id == org)
        .order_by(OwnerManualTender.deal_id, field.field_id, field.item_id)
        .limit(100001)
        .execution_options(populate_existing=True)
    )
    result = session.execute(q).all()
    if len(result) > 100000:
        raise RegisterConflict("bounded field query requires narrower scope")
    snapshots = {}
    for owner, deal, h, row in result:
        if h is not None and h.catalog_sha256 != catalog.sha256:
            raise RegisterConflict("analysis catalog migration required")
        revision = h.revision if h else 0
        if row is not None and (h is None or row.updated_revision > revision):
            raise RegisterConflict("orphaned or future analysis field")
        snapshot = snapshots.get(owner.deal_id)
        if snapshot is None:
            snapshot = {
                "deal_id": owner.deal_id,
                "analysis_revision": revision,
                "registry_revision": owner.revision,
                "fields": [],
            }
            snapshots[owner.deal_id] = snapshot
            for fid in wanted:
                spec = catalog.fields[fid]
                if spec.canonical_projection is not None:
                    snapshot["fields"].append(_canonical_view(spec, owner, deal))
        if row is not None:
            spec = catalog.lookup(row.field_id, row.item_id or None)
            if spec.canonical_projection is not None:
                raise RegisterConflict("canonical field must not be separately stored")
            snapshot["fields"].append(_field_view(spec, row))
    if len(snapshots) > MAX_QUERY_DEALS:
        raise RegisterConflict("bounded analysis query requires a narrower window")
    return list(snapshots.values())


def _sort_value(snapshot, spec, query):
    fields = {(x["field_id"], x["item_id"]): x["effective"] for x in snapshot["fields"]}
    value = fields.get((spec.field_id, None), _unknown())
    if value["state"] != "KNOWN" or (
        value["review_required"] and value["origin"] != "OWNER"
    ):
        return None
    relative = _related_unit(spec)
    if relative:
        u = fields.get((relative, None), _unknown())
        if (
            u["state"] != "KNOWN"
            or u["value"] != query.sort_unit
            or u["review_required"]
        ):
            return None
    v = _semantic(spec.kind, value["value"])
    if spec.kind == "MONEY":
        return v[1] if v[0] == query.sort_currency else None
    return v.casefold() if spec.kind == "TEXT" else v


def search_analysis(
    session: Session, principal: OwnerPrincipal, query: FilterQuery, *, catalog: Catalog
):
    """Owner-only conjunction over exact typed effective values; no market claim."""
    org = _principal(principal)
    if type(query) is not FilterQuery:
        raise TypeError("typed filter query required")
    prepared = []
    wanted = set()
    for predicate in query.criteria:
        spec = catalog.fields.get(predicate.field_id)
        if spec is None:
            raise ValueError("unknown catalog field")
        prepared.append((spec, predicate, _query_values(spec, predicate, catalog)))
        wanted.add(spec.field_id)
        relative = _related_unit(spec)
        if relative:
            wanted.add(relative)
        if spec.group:
            wanted |= {
                f.field_id for f in catalog.fields.values() if f.group == spec.group
            }
    sort = _sort_policy(query, catalog)
    if sort:
        wanted.add(sort.field_id)
        relative = _related_unit(sort)
        if relative:
            wanted.add(relative)
    snapshots = _search_snapshots(session, org, query, catalog, wanted)
    matches = [s for s in snapshots if _matches(s, prepared, catalog)]
    return _search_page(matches, query, catalog, sort)


def _search_page(matches, query, catalog, sort, *, include_coverage=False):
    if sort:
        keys = [(s, _sort_value(s, sort, query)) for s in matches]
        known = [(s, v) for s, v in keys if v is not None]
        unknown = [s for s, v in keys if v is None]
        known.sort(key=lambda pair: pair[0]["deal_id"])
        known.sort(key=lambda pair: pair[1], reverse=query.sort_descending)
        matches = [s for s, _ in known] + sorted(unknown, key=lambda x: x["deal_id"])
        if query.after_deal_id is not None:
            idx = next(
                (
                    i
                    for i, s in enumerate(matches)
                    if s["deal_id"] == query.after_deal_id
                ),
                None,
            )
            if idx is None:
                raise RegisterConflict("sort cursor no longer current; refresh")
            matches = matches[idx + 1 :]
    keys = ("deal_id", "analysis_revision", "registry_revision")
    if include_coverage:
        keys += ("coverage_revision",)
    page = [{k: s[k] for k in keys} for s in matches[: query.limit]]
    return {
        "catalog_version": catalog.version,
        "catalog_sha256": catalog.sha256,
        "matched_count": len(matches),
        "rows": page,
        "next_after_deal_id": page[-1]["deal_id"] if len(matches) > len(page) else None,
    }
