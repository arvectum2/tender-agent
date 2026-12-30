"""Authenticated, transaction-owned facade for ordinary chat tools.

Internal trusted adapter supplies the transport principal and exact write
approval. This module has no public route, CLI, database URL, provider client,
or authentication bypass. All data changes use the existing owner domain.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid5

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.modules.deal_registry.models import Deal

from . import analysis_service as analysis
from . import service as register
from .analysis_catalog import CATALOG_PATH, load_catalog
from .analysis_catalog_contract import V11_SHA, V12_SHA, catalog_compatible_predecessor
from .analysis_models import OwnerTenderAnalysisEvent
from .analysis_prefill_batch import apply_prefill_batch, command_payloads
from .analysis_schemas import AnalysisCommand
from .chat_interpretation import prepare_interpretation
from .chat_schemas import (
    COVERAGE_RECEIPT_READ_OPERATION,
    REQUEST_TYPES,
    WRITES,
    SearchRequest,
)
from .chat_source import market_candidates
from .models import OwnerManualTender, OwnerManualTenderEvent
from .schemas import Command, Facts, SourceIdentity

SCHEMA = "tender.owner-chat-service/1"
MAX_REQUEST_BYTES = 512_000
MAX_OWNER_SEARCH_ROWS = 5_000
MAX_PREFILL_FIELDS = 500
MANUAL_ITEM_NAMESPACE = UUID("9f095594-8fe9-4527-a674-605cde5fae9b")


@dataclass(frozen=True)
class VerifiedTransportPrincipal:
    """Constructed only by an authenticated transport adapter, never JSON body."""

    subject: str
    scopes: frozenset[str]


@dataclass(frozen=True)
class OwnerBinding:
    """Deployment-held subject-to-canonical-owner mapping."""

    subject: str
    organization_id: str
    actor_id: str


@dataclass(frozen=True)
class QualifiedPrefill:
    """Returned by an independent trusted evidence resolver, not the agent."""

    organization_id: str
    deal_id: str
    prepared: dict
    principal: analysis.ExtractionPrincipal


class DuplicateReview(ValueError):
    """Only scoped possible matches; no hidden legacy/foreign record disclosure."""

    def __init__(self, candidates):
        self.candidates = candidates
        super().__init__("possible existing owner identity")


def _json_bytes(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _sha(value):
    return hashlib.sha256(_json_bytes(value)).hexdigest()


def prefill_idempotency_key(
    deal_id, ref, expected_revision, expected_registry_revision
):
    return "prefill:" + _sha(
        [deal_id, ref, expected_revision, expected_registry_revision]
    )


def _response(operation, correlation, state, data=None):
    return {
        "schema": SCHEMA,
        "correlation_id": correlation,
        "operation": operation,
        "state": state,
        "data": data,
    }


def _base_query(org, include_archived=True):
    q = (
        select(OwnerManualTender, Deal)
        .join(Deal, Deal.deal_id == OwnerManualTender.deal_id)
        .where(OwnerManualTender.organization_id == org, Deal.is_deleted.is_(False))
        .execution_options(populate_existing=True)
    )
    return q if include_archived else q.where(OwnerManualTender.archived_at.is_(None))


def _get(session, principal, deal_id):
    row = session.execute(
        _base_query(principal.organization_id).where(
            OwnerManualTender.deal_id == deal_id
        )
    ).one_or_none()
    if row is None:
        raise LookupError("owner tender not found")
    anchor, deal = row
    return register._view(anchor, deal, register._handoffs(session, anchor))


def _summary(row, deal):
    f = row.facts
    return {
        "deal_id": row.deal_id,
        "revision": row.revision,
        "title": deal.title,
        "customer_name": deal.customer_name,
        "law": f.get("law"),
        "identity": f.get("identity"),
        "reported_procedure_id": f.get("reported_procedure_id"),
        "source_url": f.get("source_url"),
        "nmc_kopecks": f.get("nmc_kopecks"),
        "offer_kopecks": f.get("offer_kopecks"),
        "award_kopecks": f.get("award_kopecks"),
        "owner_place": f.get("owner_place"),
        "competitor_winner_kopecks": f.get("competitor_winner_kopecks"),
        "owner_decision": f.get("owner_decision"),
        "owner_outcome": f.get("owner_outcome"),
        "submitted": f.get("submitted"),
        "archived": row.archived_at is not None,
        "source": "OWNER_REPORTED",
    }


def _owner_rows(session, org, include_archived):
    rows = list(
        session.execute(
            _base_query(org, include_archived)
            .order_by(OwnerManualTender.deal_id)
            .limit(MAX_OWNER_SEARCH_ROWS + 1)
        )
    )
    if len(rows) > MAX_OWNER_SEARCH_ROWS:
        raise register.RegisterConflict(
            "owner search bound exceeded; narrow indexed search needed"
        )
    return rows


def _number(facts):
    identity = facts.get("identity") or {}
    return identity.get("native_id") or facts.get("reported_procedure_id")


def _norm(value):
    return " ".join((value or "").split()).casefold()


def _matches(request, row, deal):
    if not isinstance(request, SearchRequest):
        return True
    f = row.facts
    if request.procedure_id is not None and request.procedure_id not in {
        _number(f),
        f.get("reported_procedure_id"),
    }:
        return False
    for field in (
        "law",
        "owner_decision",
        "owner_outcome",
        "submitted",
        "owner_place",
        "competitor_winner_kopecks",
        "reported_source",
        "reported_lot",
    ):
        value = getattr(request, field)
        if value is not None and f.get(field) != value:
            return False
    identity = f.get("identity") or {}
    for field in ("authority_id", "namespace", "native_id", "lot_id", "lot_confirmed"):
        value = getattr(request, field)
        if value is not None and identity.get(field) != value:
            return False
    if request.source_url is not None and request.source_url not in {
        f.get("source_url"),
        f.get("reported_etp_url"),
        f.get("reported_eis_url"),
    }:
        return False
    if request.query is not None:
        needle = _norm(request.query)
        if not any(
            needle in _norm(v)
            for v in (
                row.deal_id,
                deal.title,
                deal.customer_name,
                _number(f),
                f.get("reported_procedure_id"),
                f.get("source_url"),
                f.get("reported_etp_url"),
                f.get("reported_eis_url"),
            )
        ):
            return False
    return True


def _list(session, principal, request, catalog):
    if isinstance(request, SearchRequest) and request.analysis_filter is not None:
        result = analysis.search_analysis(
            session, principal, request.analysis_filter, catalog=catalog
        )
        return {
            **result,
            "scope": "OWNER_REGISTER_ONLY",
            "rows": [
                {**_get(session, principal, row["deal_id"]), **row}
                for row in result["rows"]
            ],
        }
    rows = [
        _summary(r, d)
        for r, d in _owner_rows(
            session, principal.organization_id, request.include_archived
        )
        if _matches(request, r, d)
    ]
    count = len(rows)
    # Known values first, including explicit zero/false if admitted. Unknown
    # values remain last in both directions, deal ID is the stable tie-breaker.
    rows.sort(key=lambda row: row["deal_id"])
    known = [row for row in rows if row.get(request.sort_by) is not None]
    unknown = [row for row in rows if row.get(request.sort_by) is None]

    def sort_key(row):
        value = row[request.sort_by]
        return _norm(value) if isinstance(value, str) else value

    known.sort(key=sort_key, reverse=request.sort_descending)
    rows = known + unknown
    if request.after_deal_id:
        index = next(
            (
                i
                for i, row in enumerate(rows)
                if row["deal_id"] == request.after_deal_id
            ),
            None,
        )
        if index is None:
            raise register.RegisterConflict("cursor not found; refresh current scope")
        rows = rows[index + 1 :]
    page = rows[: request.limit]
    return {
        "scope": "OWNER_REGISTER_ONLY",
        "matched_count": count,
        "rows": page,
        "next_after_deal_id": page[-1]["deal_id"] if len(rows) > len(page) else None,
    }


def _event_by_key(session, model, org, key):
    return session.scalar(
        select(model)
        .where(model.organization_id == org, model.idempotency_key == key)
        .execution_options(populate_existing=True)
    )


def _candidate_matches(session, principal, facts, title, customer):
    incoming = facts.identity
    number = incoming.native_id or facts.reported_procedure_id
    hits = []
    for r, d in _owner_rows(session, principal.organization_id, True):
        existing = r.facts
        existing_number = _number(existing)
        if number and number in {
            existing_number,
            existing.get("reported_procedure_id"),
        }:
            e = existing.get("identity") or {}
            distinct_confirmed_lot = (
                incoming.native_id
                and e.get("native_id") == incoming.native_id
                and e.get("authority_id") == incoming.authority_id
                and e.get("namespace") == incoming.namespace
                and e.get("lot_confirmed") is True
                and incoming.lot_confirmed
                and e.get("lot_id") != incoming.lot_id
            )
            if distinct_confirmed_lot:
                continue
            hits.append(_summary(r, d))
        elif (
            not number
            and not existing_number
            and (_norm(d.title), _norm(d.customer_name))
            == (_norm(title), _norm(customer))
        ):
            hits.append(_summary(r, d))
    return hits[:20]


def _manual_identity(facts, title, customer):
    number = facts.reported_procedure_id
    # Repeated chat creation is stable even with fresh idempotency keys. Unknown
    # lot/scope is not asserted as source identity; duplicates require review.
    core = (
        ["number", number]
        if number
        else ["title-customer", _norm(title), _norm(customer)]
    )
    return SourceIdentity(manual_id="chat:" + _sha(core))


def _validate_registry_command(request, operation, facts=None):
    if operation == "tender_create":
        data = {
            "operation": "CREATE",
            "expected_revision": 0,
            "idempotency_key": request.idempotency_key,
            "create": {
                "title": request.title,
                "customer_name": request.customer_name,
                "facts": facts.model_dump(mode="json"),
            },
        }
    elif operation == "tender_update":
        data = request.command.model_dump(mode="json", exclude_unset=True)
    else:
        data = {
            "operation": "ARCHIVE" if operation == "tender_archive" else "RESTORE",
            "deal_id": request.deal_id,
            "expected_revision": request.expected_revision,
            "idempotency_key": request.idempotency_key,
            "correction_reason": request.correction_reason,
        }
    return Command.model_validate_json(_json_bytes(data))


def _history(session, principal, request):
    _get(session, principal, request.deal_id)
    events = session.scalars(
        select(OwnerManualTenderEvent)
        .where(
            OwnerManualTenderEvent.organization_id == principal.organization_id,
            OwnerManualTenderEvent.deal_id == request.deal_id,
        )
        .order_by(OwnerManualTenderEvent.revision.desc())
        .limit(request.limit)
    ).all()
    return {
        "registry": [
            {
                "event_id": e.event_id,
                "revision": e.revision,
                "operation": e.operation,
                "actor_id": e.actor_id,
                "occurred_at": e.created_at.isoformat(),
                "source": "OWNER_REPORTED",
                "reason": e.request.get("correction_reason"),
                "request_sha256": e.request_sha256,
            }
            for e in events
        ],
        "analysis": analysis.list_analysis_history(
            session, principal, request.deal_id, limit=request.limit
        ),
        "limit_per_stream": request.limit,
    }


def _registry_stage(session, principal, command, now):
    prior = _event_by_key(
        session,
        OwnerManualTenderEvent,
        principal.organization_id,
        command.idempotency_key,
    )
    result = register.apply_owner_command(session, principal, command, clock=now)
    event = _event_by_key(
        session,
        OwnerManualTenderEvent,
        principal.organization_id,
        command.idempotency_key,
    )
    if event is None or event.result != result:
        raise register.RegisterConflict("owner event missing")
    prev = session.scalar(
        select(OwnerManualTenderEvent).where(
            OwnerManualTenderEvent.organization_id == principal.organization_id,
            OwnerManualTenderEvent.deal_id == event.deal_id,
            OwnerManualTenderEvent.revision == event.revision - 1,
        )
    )
    before = prev.result if prev else {}
    changed = sorted(
        k
        for k in result
        if k not in {"revision", "organization_id", "deal_id"}
        and result[k] != before.get(k)
    )
    return {
        "stream": "registry",
        "deal_id": event.deal_id,
        "committed_revision": event.revision,
        "event_ids": [event.event_id],
        "event_pins": [_sha(event.result)],
        "changed_fields": changed,
        "replayed": prior is not None,
    }


def _analysis_stage(session, principal, command, catalog, now):
    prior = _event_by_key(
        session,
        OwnerTenderAnalysisEvent,
        principal.organization_id,
        command.idempotency_key,
    )
    result = analysis.apply_analysis_command(
        session, principal, command, catalog=catalog, clock=now
    )
    event = _event_by_key(
        session,
        OwnerTenderAnalysisEvent,
        principal.organization_id,
        command.idempotency_key,
    )
    if event is None or event.result != result:
        raise register.RegisterConflict("analysis event missing")
    changed = (
        []
        if event.request["before"] == result["field"]
        else [{"field_id": command.field_id, "item_id": command.item_id}]
    )
    return {
        "stream": "analysis",
        "deal_id": event.deal_id,
        "committed_revision": event.revision,
        "event_ids": [event.event_id],
        "event_pins": [_sha(event.result)],
        "changed_fields": changed,
        "replayed": prior is not None,
    }


def _readback(session, principal, receipt, catalog):
    org = principal.organization_id
    is_analysis = receipt["stream"] == "analysis"
    model = OwnerTenderAnalysisEvent if is_analysis else OwnerManualTenderEvent
    for eid, pin in zip(receipt["event_ids"], receipt["event_pins"], strict=True):
        e = session.scalar(
            select(model)
            .where(
                model.event_id == eid,
                model.organization_id == org,
                model.deal_id == receipt["deal_id"],
            )
            .execution_options(populate_existing=True)
        )
        if e is None or _sha(e.result) != pin:
            raise register.RegisterConflict("committed audit event not confirmed")
    current = _get(session, principal, receipt["deal_id"])
    revision = current["revision"]
    data = {"tender": current}
    if is_analysis:
        data["analysis"] = analysis.get_analysis(
            session, principal, receipt["deal_id"], catalog=catalog
        )
        revision = data["analysis"]["analysis_revision"]
    if revision < receipt["committed_revision"]:
        raise register.RegisterConflict("committed revision not visible")
    return {
        **receipt,
        **data,
        "current_revision": revision,
        "committed_revision_is_current": revision == receipt["committed_revision"],
        "no_change": not receipt["changed_fields"],
    }


class ChatTenderService:
    """Trusted server composition. Never instantiate from ordinary tool arguments."""

    def __init__(
        self,
        *,
        binding,
        session_factory,
        catalog_raw,
        clock=None,
        authorize_write=None,
        authorize_source_identity=None,
        resolve_prefill=None,
        market_reader=None,
        source_documents=None,
        read_only_fallback=False,
        require_preimage_backup=False,
        coverage_receipt_read_enabled=False,
    ):
        if type(binding) is not OwnerBinding or not all(
            (binding.subject, binding.organization_id, binding.actor_id)
        ):
            raise ValueError("exact server owner binding required")
        self.binding = binding
        self.sessions = session_factory
        self.catalog_raw = bytes(catalog_raw)
        self.catalog = load_catalog(self.catalog_raw)
        if type(read_only_fallback) is not bool:
            raise ValueError("exact fallback mode required")
        if read_only_fallback and (
            self.catalog.sha256 != V12_SHA
            or authorize_write is not None
            or authorize_source_identity is not None
            or resolve_prefill is not None
        ):
            raise ValueError(
                "fallback requires exact v1.2 catalogue and no write authority"
            )
        self._read_only_fallback = read_only_fallback
        if type(require_preimage_backup) is not bool or (
            read_only_fallback and require_preimage_backup
        ):
            raise ValueError("exact protected backup mode required")
        self.require_preimage_backup = require_preimage_backup
        if type(coverage_receipt_read_enabled) is not bool or (
            coverage_receipt_read_enabled
            and (read_only_fallback or self.catalog.sha256 != V12_SHA)
        ):
            raise ValueError("exact native coverage receipt admission required")
        self._coverage_receipt_read_enabled = coverage_receipt_read_enabled
        self.clock = clock or (lambda: datetime.now(UTC))
        self.authorize_write = authorize_write
        self.authorize_source_identity = authorize_source_identity
        self.resolve_prefill = resolve_prefill
        self.market_reader = market_reader
        self.source_documents = source_documents

    @property
    def read_only_fallback(self):
        return self._read_only_fallback

    @property
    def coverage_receipt_read_enabled(self):
        return self._coverage_receipt_read_enabled

    def _require_read_only_transaction(self, session, *, force=False):
        """Defence in depth on the actual connection, not a DB role change."""
        if type(force) is not bool:
            raise PermissionError("invalid transaction mode")
        if not self.read_only_fallback and not force:
            return
        connection = session.connection()
        if connection.dialect.name != "postgresql":
            raise PermissionError("native read-only transaction requires PostgreSQL")
        connection.exec_driver_sql("SET TRANSACTION READ ONLY")
        if (
            connection.exec_driver_sql("SHOW transaction_read_only").scalar_one()
            != "on"
        ):
            raise PermissionError("fallback transaction read-only not confirmed")

    def _principal(self, transport, *, write):
        if (
            (write and self.read_only_fallback)
            or type(transport) is not VerifiedTransportPrincipal
            or transport.subject != self.binding.subject
            or ("arc:write" if write else "arc:read") not in transport.scopes
        ):
            raise PermissionError("verified owner transport required")
        p = register.OwnerPrincipal(
            self.binding.organization_id, self.binding.actor_id, "owner"
        )
        register._authorized(p)
        return p

    def _read(self, session, principal, operation, request):
        if operation == COVERAGE_RECEIPT_READ_OPERATION:
            if not self._coverage_receipt_read_enabled:
                raise PermissionError("coverage receipt read not admitted")
            from .coverage_receipt_readback import get_coverage_receipt_readback

            return get_coverage_receipt_readback(
                session, principal, request, catalog=self.catalog, now=self.clock()
            )
        if operation in {"tender_list", "tender_search"}:
            return _list(session, principal, request, self.catalog)
        if operation == "tender_get":
            return {"tender": _get(session, principal, request.deal_id)}
        if operation == "tender_history":
            return _history(session, principal, request)
        if operation == "tender_analysis_get":
            data = {
                "tender": _get(session, principal, request.deal_id),
                "analysis": analysis.get_analysis(
                    session, principal, request.deal_id, catalog=self.catalog
                ),
            }
            if request.include_catalog:
                data["catalog"] = json.loads(self.catalog_raw)
            return data
        raise ValueError("unsupported read")

    def _create(self, session, principal, request, now):
        facts = Facts.model_validate_json(
            _json_bytes(request.facts.model_dump(mode="json"))
        )
        if facts.identity.native_id:
            if facts.reported_procedure_id not in (None, facts.identity.native_id):
                raise ValueError("source and reported procedure IDs disagree")
        else:
            facts = facts.model_copy(
                update={
                    "identity": _manual_identity(
                        facts, request.title, request.customer_name
                    )
                }
            )
        command = _validate_registry_command(request, "tender_create", facts)
        prior = _event_by_key(
            session,
            OwnerManualTenderEvent,
            principal.organization_id,
            command.idempotency_key,
        )
        if prior is None:
            if facts.identity.native_id and (
                self.authorize_source_identity is None
                or self.authorize_source_identity(principal, facts) is not True
            ):
                raise PermissionError("independent source identity proof required")
            register.lock_owner_reported_number(
                session,
                principal.organization_id,
                facts.identity.native_id or facts.reported_procedure_id,
            )
            candidates = _candidate_matches(
                session, principal, facts, request.title, request.customer_name
            )
            if candidates:
                raise DuplicateReview(candidates)
        return _registry_stage(session, principal, command, now)

    def _canonical_guard(self, session, principal, deal_id, expected):
        row = analysis._anchor(session, principal.organization_id, deal_id, lock=True)
        if row.revision != expected:
            raise register.RegisterConflict("stale registry revision")

    def _analysis_update(self, session, principal, request, now):
        c = request.command
        spec = self.catalog.fields.get(c.field_id)
        if spec is None:
            raise ValueError("unknown analysis field")
        payload = c.model_dump(mode="json")
        payload["expected_registry_revision"] = request.expected_registry_revision
        if spec.group is not None:
            generated = "manual:" + str(
                uuid5(
                    MANUAL_ITEM_NAMESPACE,
                    _sha(
                        [
                            principal.organization_id,
                            c.deal_id,
                            spec.group,
                            c.idempotency_key,
                        ]
                    ),
                )
            )
            if c.item_id is None and c.operation == "SET_OVERRIDE":
                payload["item_id"] = generated
            elif c.item_id != generated:
                current = analysis.get_analysis(
                    session, principal, c.deal_id, catalog=self.catalog
                )
                if not any(
                    f["item_id"] == c.item_id
                    and self.catalog.fields[f["field_id"]].group == spec.group
                    for f in current["fields"]
                ):
                    raise ValueError(
                        "select an existing item or omit ID to create a server item"
                    )
        command = AnalysisCommand.model_validate_json(_json_bytes(payload))
        return _analysis_stage(session, principal, command, self.catalog, now)

    def _structured_prefill(
        self, session, principal, request, now, *, historical_only=False
    ):
        interpretation = request.interpretation
        org = principal.organization_id
        if org != "arvectum":
            raise PermissionError(
                "held EIS case interpretation is not admitted for this organization"
            )
        batch_id = "chat-interpretation:" + _sha([org, request.idempotency_key])
        request_sha = _sha(request.model_dump(mode="json", exclude={"correlation_id"}))
        # Serialize this idempotency key even if another request names a
        # different deal. The shared PostgreSQL transaction lock has no data
        # side effect and requires no additional schema or role permission.
        register.lock_owner_reported_number(session, org, batch_id)
        anchor = analysis._anchor(session, org, request.deal_id, lock=True)
        prior = list(
            session.scalars(
                select(OwnerTenderAnalysisEvent)
                .where(
                    OwnerTenderAnalysisEvent.organization_id == org,
                    OwnerTenderAnalysisEvent.request["command"][
                        "source_batch_id"
                    ].as_string()
                    == batch_id,
                )
                .order_by(OwnerTenderAnalysisEvent.revision)
                .limit(MAX_PREFILL_FIELDS + 1)
            )
        )
        if prior:
            if (
                len(prior) != len(interpretation.candidates)
                or any(
                    e.deal_id != request.deal_id
                    or e.operation != "REPLACE_EXTRACTION"
                    or e.request["command"].get("source_batch_sha256") != request_sha
                    for e in prior
                )
                or [e.revision for e in prior]
                != list(
                    range(
                        request.expected_revision + 1,
                        request.expected_revision + 1 + len(prior),
                    )
                )
            ):
                raise register.RegisterConflict(
                    "structured interpretation idempotency mismatch"
                )
            return {
                "stream": "analysis",
                "deal_id": request.deal_id,
                "committed_revision": prior[-1].revision,
                "event_ids": [e.event_id for e in prior],
                "event_pins": [_sha(e.result) for e in prior],
                "replayed": True,
                "changed_fields": [
                    {
                        "field_id": e.request["command"]["field_id"],
                        "item_id": e.request["command"]["item_id"],
                    }
                    for e in prior
                ],
            }
        if historical_only:
            return None
        if anchor.revision != request.expected_registry_revision:
            raise register.RegisterConflict("stale registry revision")
        facts = anchor.facts
        identity = facts.get("identity") or {}
        # The admitted held source is procedure-wide only: no independently
        # confirmed lot/no-lot identity. Do not attach its interpretations to
        # any confirmed native source scope. The initial case is explicitly
        # manual-reported and its official current status remains unknown.
        if (
            not identity.get("manual_id")
            or any(
                identity.get(k) is not None
                for k in ("native_id", "authority_id", "namespace", "lot_id")
            )
            or identity.get("lot_confirmed") is not False
            or facts.get("reported_lot") is not None
        ):
            raise PermissionError(
                "held procedure evidence does not bind a confirmed source/lot"
            )
        if (
            facts.get("law") != interpretation.law
            or _number(facts) != interpretation.procedure_id
        ):
            raise PermissionError("held source does not match owner tender")
        prepared, extractor = prepare_interpretation(
            interpretation=interpretation,
            catalog=self.catalog,
            source_documents=self.source_documents,
            organization_id=org,
            deal_id=request.deal_id,
            actor_id=principal.actor_id,
            now=now,
        )
        payloads = command_payloads(
            prepared,
            catalog_raw=self.catalog_raw,
            organization_id=org,
            deal_id=request.deal_id,
            batch_id=batch_id,
            expected_revision=request.expected_revision,
            batch_scope_sha256=request_sha,
        )
        result = apply_prefill_batch(
            session,
            extractor,
            prepared,
            catalog_raw=self.catalog_raw,
            catalog=self.catalog,
            deal_id=request.deal_id,
            batch_id=batch_id,
            expected_revision=request.expected_revision,
            clock=now,
            batch_scope_sha256=request_sha,
        )
        events = [
            _event_by_key(session, OwnerTenderAnalysisEvent, org, p["idempotency_key"])
            for p in payloads
        ]
        if (
            result["state"] != "STAGED_AWAIT_OUTER_COMMIT_AND_READBACK"
            or any(e is None for e in events)
            or result["event_ids"] != [e.event_id for e in events]
        ):
            raise register.RegisterConflict("structured interpretation audit mismatch")
        return {
            "stream": "analysis",
            "deal_id": request.deal_id,
            "committed_revision": result["analysis_revision"],
            "event_ids": result["event_ids"],
            "event_pins": [_sha(e.result) for e in events],
            "replayed": False,
            "changed_fields": [
                {"field_id": p["field_id"], "item_id": p["item_id"]} for p in payloads
            ],
        }

    def _prefill(self, session, principal, request, now, *, historical_only=False):
        if request.interpretation is not None:
            return self._structured_prefill(
                session, principal, request, now, historical_only=historical_only
            )
        if request.idempotency_key != prefill_idempotency_key(
            request.deal_id,
            request.prepared_evidence_ref,
            request.expected_revision,
            request.expected_registry_revision,
        ):
            raise ValueError(
                "prefill idempotency key must bind the immutable plan and revisions"
            )
        if self.resolve_prefill is None:
            raise PermissionError("qualified evidence resolver unavailable")
        # Trusted internal lookup, not arbitrary agent input or provider access.
        q = self.resolve_prefill(
            principal, request.deal_id, request.prepared_evidence_ref
        )
        if (
            type(q) is not QualifiedPrefill
            or q.organization_id != principal.organization_id
            or q.deal_id != request.deal_id
            or type(q.principal) is not analysis.ExtractionPrincipal
            or q.principal.organization_id != principal.organization_id
            or _sha(q.prepared) != request.prepared_evidence_ref
        ):
            raise PermissionError("qualified plan scope mismatch")
        rows = q.prepared.get("extraction_candidates")
        if type(rows) is not list or len(rows) > MAX_PREFILL_FIELDS:
            raise ValueError("bounded qualified batch required")
        if not rows:
            raise ValueError("no qualified candidates to apply")
        prior_catalog_sha = q.prepared.get("catalog_sha256")
        legacy_replay = prior_catalog_sha != self.catalog.sha256
        if legacy_replay and (
            prior_catalog_sha != V11_SHA
            or not catalog_compatible_predecessor(
                self.catalog.sha256, prior_catalog_sha
            )
        ):
            raise register.RegisterConflict("incompatible prepared catalog")
        # A known exact old plan may recover only an already committed complete
        # batch. Never use it for a new extraction under the new catalogue.
        prepared_raw = CATALOG_PATH.read_bytes() if legacy_replay else self.catalog_raw
        payloads = command_payloads(
            q.prepared,
            catalog_raw=prepared_raw,
            organization_id=principal.organization_id,
            deal_id=request.deal_id,
            batch_id=request.idempotency_key,
            expected_revision=request.expected_revision,
        )
        previous = [
            _event_by_key(
                session,
                OwnerTenderAnalysisEvent,
                principal.organization_id,
                p["idempotency_key"],
            )
            for p in payloads
        ]
        if historical_only and not any(previous):
            return None
        if legacy_replay and (
            not all(previous)
            or any(
                e.result.get("catalog_sha256") != prior_catalog_sha
                for e in previous
                if e is not None
            )
        ):
            raise register.RegisterConflict(
                "old prepared plan requires exact complete historical batch"
            )
        if not any(previous):
            self._canonical_guard(
                session, principal, request.deal_id, request.expected_registry_revision
            )
        if any(previous) and not all(previous):
            raise register.RegisterConflict(
                "partial existing prefill batch requires reconciliation"
            )
        if legacy_replay:
            commands = [AnalysisCommand.model_validate(p) for p in payloads]
            ids = []
            for command in commands:
                historic = analysis.apply_analysis_command(
                    session, q.principal, command, catalog=self.catalog, clock=now
                )
                ids.append(historic["event_id"])
            result = {
                "state": "STAGED_AWAIT_OUTER_COMMIT_AND_READBACK",
                "analysis_revision": request.expected_revision + len(ids),
                "event_ids": ids,
            }
        else:
            result = apply_prefill_batch(
                session,
                q.principal,
                q.prepared,
                catalog_raw=self.catalog_raw,
                catalog=self.catalog,
                deal_id=request.deal_id,
                batch_id=request.idempotency_key,
                expected_revision=request.expected_revision,
                clock=now,
            )
        events = [
            _event_by_key(
                session,
                OwnerTenderAnalysisEvent,
                principal.organization_id,
                p["idempotency_key"],
            )
            for p in payloads
        ]
        if (
            result["state"] != "STAGED_AWAIT_OUTER_COMMIT_AND_READBACK"
            or any(e is None for e in events)
            or result["event_ids"] != [e.event_id for e in events]
        ):
            raise register.RegisterConflict("prefill audit mismatch")
        return {
            "stream": "analysis",
            "deal_id": request.deal_id,
            "committed_revision": result["analysis_revision"],
            "event_ids": result["event_ids"],
            "event_pins": [_sha(e.result) for e in events],
            "replayed": all(previous),
            "changed_fields": [
                {"field_id": p["field_id"], "item_id": p["item_id"]} for p in payloads
            ],
        }

    def _historical_write_replay(self, session, principal, operation, request, now):
        """Exact pre-policy receipt recovery only; never start a new mutation."""
        if operation == "tender_analysis_prefill":
            result = self._prefill(
                session, principal, request, now, historical_only=True
            )
            if result is None:
                return None
        else:
            target = request.command if hasattr(request, "command") else request
            model = (
                OwnerTenderAnalysisEvent
                if operation == "tender_analysis_update"
                else OwnerManualTenderEvent
            )
            previous = _event_by_key(
                session, model, principal.organization_id, target.idempotency_key
            )
            if previous is None:
                return None
            if previous.deal_id != target.deal_id:
                raise register.RegisterConflict("historical replay target conflict")
            result = self._write(session, principal, operation, request, now)
        if not result["replayed"]:
            raise register.RegisterConflict("historical replay may not mutate")
        return result

    def _write(self, session, principal, operation, request, now):
        if self.read_only_fallback:
            raise PermissionError("fallback never writes")
        if operation == "tender_create":
            return self._create(session, principal, request, now)
        if operation == "tender_analysis_update":
            return self._analysis_update(session, principal, request, now)
        if operation == "tender_analysis_prefill":
            return self._prefill(session, principal, request, now)
        return _registry_stage(
            session, principal, _validate_registry_command(request, operation), now
        )

    def invoke(self, *, operation, request, principal, approval=None):
        """One tool request, no implicit retry. Never echo validation/DB details."""
        correlation = None
        commit_started = False
        try:
            if (
                type(operation) is not str
                or operation not in REQUEST_TYPES
                or type(request) is not dict
            ):
                return _response(None, None, "INVALID_REQUEST")
            raw_correlation = request.get("correlation_id")
            if type(raw_correlation) is str and re.fullmatch(
                r"[A-Za-z0-9:_-]{1,128}", raw_correlation
            ):
                correlation = raw_correlation
            # This is server-selected mode, never an ordinary tool argument.
            # Do not parse a write command, call an approval provider or open a
            # DB session, even if a cached tool has an otherwise valid grant.
            if self.read_only_fallback and operation in WRITES:
                return _response(operation, correlation, "DENIED")
            if operation == COVERAGE_RECEIPT_READ_OPERATION and (
                not self._coverage_receipt_read_enabled or approval is not None
            ):
                return _response(operation, correlation, "DENIED")
            raw = _json_bytes(request)
            if not 0 < len(raw) <= MAX_REQUEST_BYTES:
                return _response(operation, correlation, "INVALID_REQUEST")
            req = REQUEST_TYPES[operation].model_validate_json(raw)
            correlation = req.correlation_id
            owner = self._principal(principal, write=operation in WRITES)
            if operation in {"tender_market_candidates", "tender_source_documents"}:
                # Initial DTR source port is specifically admitted for Arvectum,
                # not a generic cross-tenant market or arbitrary file service.
                if owner.organization_id != "arvectum":
                    raise PermissionError("source scope not admitted")
                if operation == "tender_market_candidates":
                    if self.market_reader is None:
                        return _response(
                            operation,
                            correlation,
                            "READBACK_PASS",
                            {
                                "source_state": "UNAVAILABLE",
                                "scope": "ADMITTED_DTR_ONLY",
                                "current_market_complete": False,
                                "market_absence_proven": False,
                                "matched_count": None,
                                "rows": [],
                            },
                        )
                    return _response(
                        operation,
                        correlation,
                        "READBACK_PASS",
                        market_candidates(self.market_reader, req, self.clock()),
                    )
                if self.source_documents is None:
                    raise LookupError("held source not admitted")
                return _response(
                    operation,
                    correlation,
                    "READBACK_PASS",
                    self.source_documents.read(req, self.clock()),
                )
            if operation not in WRITES:
                with self.sessions() as session, session.begin():
                    if operation == COVERAGE_RECEIPT_READ_OPERATION:
                        self._require_read_only_transaction(session, force=True)
                    else:
                        self._require_read_only_transaction(session)
                    data = self._read(session, owner, operation, req)
                return _response(operation, correlation, "READBACK_PASS", data)
            # Trusted adapter independently verifies exact operation/request approval.
            # A boolean in tool arguments is never a grant.
            if (
                self.authorize_write is None
                or self.authorize_write(principal, operation, _sha(request), approval)
                is not True
            ):
                raise PermissionError("exact write authorization required")
            backup_receipt_id = None
            historical_replay = False
            with self.sessions() as session, session.begin():
                now = self.clock()
                if self.require_preimage_backup and operation != "tender_create":
                    from .mutation_receipts import (
                        existing_receipt,
                        stage_preimage,
                        stage_receipt,
                    )

                    prior = existing_receipt(
                        session, owner, "PROTECTED", operation, req, self.catalog
                    )
                    if prior is not None:
                        receipt = {**prior.domain_receipt, "replayed": True}
                        backup_receipt_id = prior.receipt_id
                    else:
                        receipt = self._historical_write_replay(
                            session, owner, operation, req, now
                        )
                        if receipt is not None:
                            historical_replay = True
                        else:
                            backup = stage_preimage(
                                session, owner, operation, req, self.catalog, now
                            )
                            receipt = self._write(session, owner, operation, req, now)
                            kind = {
                                "tender_archive": "ARCHIVE",
                                "tender_restore": "RESTORE",
                            }.get(operation, "REPLACE_EXISTING")
                            backup_receipt_id = stage_receipt(
                                session,
                                owner,
                                "PROTECTED",
                                operation,
                                req,
                                self.catalog,
                                receipt,
                                kind,
                                now,
                                backup=backup,
                            )
                else:
                    receipt = self._write(session, owner, operation, req, now)
                commit_started = True
            with self.sessions() as session, session.begin():
                result = _readback(session, owner, receipt, self.catalog)
                if backup_receipt_id is not None:
                    from .mutation_receipts import verified_receipt

                    saved, backup_state = verified_receipt(
                        session, owner, backup_receipt_id, lane="PROTECTED"
                    )
                    result.update(
                        change_kind=saved.change_kind,
                        before_revision=saved.before_revision,
                        after_revision=saved.after_revision,
                        preimage_backup=backup_state,
                    )
                elif historical_replay:
                    result.update(
                        change_kind={
                            "tender_archive": "ARCHIVE",
                            "tender_restore": "RESTORE",
                        }.get(operation, "REPLACE_EXISTING"),
                        before_revision=receipt["committed_revision"]
                        - len(receipt["event_ids"]),
                        after_revision=receipt["committed_revision"],
                        preimage_backup={"state": "HISTORICAL_UNAVAILABLE"},
                    )
            return _response(operation, correlation, "COMMITTED_READBACK_PASS", result)
        except Exception as exc:  # noqa: BLE001 - redact uncertain transaction/readback failures
            if commit_started:
                return _response(operation, correlation, "HOLD_RECONCILE_NO_REPLAY")
            if isinstance(exc, DuplicateReview):
                return _response(
                    operation,
                    correlation,
                    "DUPLICATE_REVIEW",
                    {"candidates": exc.candidates},
                )
            if isinstance(exc, PermissionError):
                return _response(operation, correlation, "DENIED")
            if type(exc) is LookupError:
                return _response(operation, correlation, "NOT_FOUND")
            if isinstance(exc, (register.RegisterConflict, IntegrityError)):
                return _response(operation, correlation, "CONFLICT")
            if isinstance(exc, (ValidationError, ValueError, TypeError, OverflowError)):
                return _response(operation, correlation, "INVALID_REQUEST")
            return _response(operation, correlation, "HOLD_RECONCILE_NO_REPLAY")
