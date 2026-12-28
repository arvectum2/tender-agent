"""Dedicated append-only owner application service; never a normal IPC grant."""

import hashlib
import json
import re
from dataclasses import dataclass

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from . import analysis_service as analysis
from . import chat_service as chat
from . import service as register
from .analysis_catalog_contract import V11_SHA, V12_SHA
from .analysis_diagnostics import safe_analysis_diagnostic
from .analysis_models import OwnerTenderAnalysisEvent, OwnerTenderAnalysisField
from .analysis_prefill_batch import apply_prefill_batch, command_payloads
from .analysis_schemas import Assertion
from .append_schemas import APPEND_REQUEST_TYPES, append_tool_catalog
from .chat_interpretation import prepare_interpretation
from .chat_schemas import CreateRequest, tool_catalog
from .models import OwnerManualTenderEvent
from .mutation_receipts import existing_receipt, stage_receipt, verified_receipt
from .prepared_append import PreparedAppendCustody, targets_of, verify_manifest
from .schemas import Command

LEGACY_APPEND_CATALOG_SHA256 = (
    "5f640f4d1525762dbb1424a301b78d60a1fd2c95929caa45385e093214f0a161"
)


@dataclass(frozen=True, slots=True)
class AppendOnlyAuthority:
    """Trusted deployment-held proof, never parsed from ordinary tool arguments."""

    subject: str
    organization_id: str
    actor_id: str
    catalog_sha256: str
    policy_sha256: str
    owner_authorization_reference: str
    historical_policy_sha256: str | None = None

    @classmethod
    def from_reviewed_policy(
        cls,
        raw,
        *,
        expected_sha256,
        verified_owner_reference,
        historical_policy_raw=None,
        historical_policy_sha256=None,
    ):
        """The caller independently verifies actual owner consent and configuration."""
        if (
            type(raw) is not bytes
            or not 0 < len(raw) <= 16384
            or hashlib.sha256(raw).hexdigest() != expected_sha256
        ):
            raise PermissionError("append policy integrity")

        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate policy key")
                result[key] = value
            return result

        p = json.loads(raw, object_pairs_hook=unique)
        if (
            type(p) is not dict
            or raw != chat._json_bytes(p) + b"\n"
            or set(p)
            != {
                "schema",
                "subject",
                "organization_id",
                "owner_actor_id",
                "analysis_catalog_sha256",
                "base_tool_catalog_sha256",
                "append_tool_catalog_sha256",
                "operations",
                "owner_authorization_reference",
            }
            or p["schema"] != "tender.arc-append-policy/1"
            or p["subject"] != "arc-owner"
            or p["organization_id"] != "arvectum"
            or type(p["owner_actor_id"]) is not str
            or not 0 < len(p["owner_actor_id"]) <= 128
            or p["analysis_catalog_sha256"] not in (V11_SHA, V12_SHA)
            or p["base_tool_catalog_sha256"] != chat._sha(tool_catalog())
            or p["append_tool_catalog_sha256"] != chat._sha(append_tool_catalog())
            or p["operations"] != sorted(APPEND_REQUEST_TYPES)
            or type(verified_owner_reference) is not str
            or not 0 < len(verified_owner_reference) <= 256
            or p["owner_authorization_reference"] != verified_owner_reference
        ):
            raise PermissionError("exact reviewed append scope required")
        if (historical_policy_raw is None) != (historical_policy_sha256 is None):
            raise PermissionError("complete historical policy proof required")
        if historical_policy_raw is not None:
            if (
                type(historical_policy_raw) is not bytes
                or not 0 < len(historical_policy_raw) <= 16384
                or hashlib.sha256(historical_policy_raw).hexdigest()
                != historical_policy_sha256
                or historical_policy_sha256 == expected_sha256
            ):
                raise PermissionError("historical policy integrity denied")
            legacy = json.loads(historical_policy_raw, object_pairs_hook=unique)
            # The sole admitted predecessor differs only by the exact original
            # three-tool catalogue hash. It is never a live write authority.
            if (
                type(legacy) is not dict
                or historical_policy_raw != chat._json_bytes(legacy) + b"\n"
                or legacy
                != {**p, "append_tool_catalog_sha256": LEGACY_APPEND_CATALOG_SHA256}
            ):
                raise PermissionError("historical policy scope mismatch")
        return cls(
            p["subject"],
            p["organization_id"],
            p["owner_actor_id"],
            p["analysis_catalog_sha256"],
            expected_sha256,
            verified_owner_reference,
            historical_policy_sha256,
        )


def _never_known_registry(session, row, deal, fields):
    if row.archived_at is not None or register._handoffs(session, row, lock=True):
        raise register.RegisterConflict("protected registry/handoff history")
    current = {
        k: (deal.customer_name if k == "customer_name" else row.facts.get(k))
        for k in fields
    }
    if all(current[k] == value for k, value in fields.items()):
        return False
    if any(value is not None for value in current.values()):
        raise register.RegisterConflict("existing fact requires protected review")
    history = list(
        session.scalars(
            select(OwnerManualTenderEvent)
            .where(
                OwnerManualTenderEvent.organization_id == row.organization_id,
                OwnerManualTenderEvent.deal_id == row.deal_id,
            )
            .order_by(OwnerManualTenderEvent.revision)
        )
    )
    if [e.revision for e in history] != list(range(1, row.revision + 1)):
        raise register.RegisterConflict("registry history incomplete")
    if any(
        type(e.result) is not dict
        or any(k not in e.result or e.result[k] is not None for k in fields)
        for e in history
    ):
        raise register.RegisterConflict(
            "historically known field requires protected review"
        )
    return True


def _noop(deal_id, revision, stream):
    return {
        "stream": stream,
        "deal_id": deal_id,
        "committed_revision": revision,
        "event_ids": [],
        "event_pins": [],
        "changed_fields": [],
        "replayed": False,
    }


def _semantic_assertion(spec, assertion):
    a = Assertion.model_validate(assertion)
    fact = analysis._normal_fact(spec, a.fact).model_dump(mode="json")
    refs = sorted(
        (
            e.kind,
            e.ref_id,
            e.artifact_sha256 or "",
            e.locator or "",
            e.source_revision or "",
        )
        for e in a.evidence_refs
    )
    return a.origin, a.verification, a.source_revision, fact, refs


def _new_analysis_rows(session, *, org, deal_id, catalog, prepared, head_revision):
    new = []
    for item in prepared["extraction_candidates"]:
        field, occurrence = item["field_id"], item["item_id"]
        spec = catalog.lookup(field, occurrence)
        incoming = item["assertions"]
        if (
            len(incoming) != 1
            or incoming[0]["origin"] != "INFERRED"
            or incoming[0]["verification"] != "UNVERIFIED"
        ):
            raise PermissionError("append requires one unverified inference")
        row = session.get(
            OwnerTenderAnalysisField,
            (org, deal_id, field, occurrence or ""),
            populate_existing=True,
        )
        if row is not None:
            if not 1 <= row.updated_revision <= head_revision:
                raise register.RegisterConflict("analysis field/head mismatch")
            if (
                row.owner_override is None
                and len(row.extracted) == 1
                and row.effective_state == incoming[0]["state"]
                and _semantic_assertion(spec, row.extracted[0])
                == _semantic_assertion(spec, incoming[0])
            ):
                continue
            raise register.RegisterConflict(
                "stored analysis occurrence requires protected review"
            )
        # Missing current row must not resurrect a historically cleared field.
        q = (
            select(OwnerTenderAnalysisEvent.event_id)
            .where(
                OwnerTenderAnalysisEvent.organization_id == org,
                OwnerTenderAnalysisEvent.deal_id == deal_id,
                OwnerTenderAnalysisEvent.request["command"]["field_id"].as_string()
                == field,
                OwnerTenderAnalysisEvent.request["command"]["item_id"]
                .as_string()
                .is_(None)
                if occurrence is None
                else OwnerTenderAnalysisEvent.request["command"]["item_id"].as_string()
                == occurrence,
            )
            .limit(1)
        )
        if session.scalar(q) is not None:
            raise register.RegisterConflict(
                "historical analysis occurrence requires protected review"
            )
        new.append(item)
    return new


class OwnerAppendService:
    """Separate opt-in authority; existing ChatTenderService.invoke is unchanged."""

    def __init__(self, base, authority, *, prepared_batches=None):
        if (
            type(base) is not chat.ChatTenderService
            or base.read_only_fallback
            or not base.require_preimage_backup
            or type(authority) is not AppendOnlyAuthority
            or (
                prepared_batches is not None
                and type(prepared_batches) is not PreparedAppendCustody
            )
            or (authority.subject, authority.organization_id, authority.actor_id)
            != (
                base.binding.subject,
                base.binding.organization_id,
                base.binding.actor_id,
            )
            or authority.subject != "arc-owner"
            or authority.organization_id != "arvectum"
            or authority.catalog_sha256 != base.catalog.sha256
            or not re.fullmatch(r"[0-9a-f]{64}", authority.policy_sha256)
            or (
                authority.historical_policy_sha256 is not None
                and (
                    type(authority.historical_policy_sha256) is not str
                    or not re.fullmatch(
                        r"[0-9a-f]{64}", authority.historical_policy_sha256
                    )
                    or authority.historical_policy_sha256 == authority.policy_sha256
                )
            )
        ):
            raise PermissionError("exact server-bound append authority required")
        self.base = base
        self.authority = authority
        self.prepared_batches = prepared_batches

    def _create(self, session, owner, req, now):
        # Narrow request cannot contain lifecycle, native/legacy identity or AWM.
        typed = CreateRequest.model_validate_json(
            chat._json_bytes(req.model_dump(mode="json"))
        )
        return self.base._create(session, owner, typed, now), "CREATE"

    def _missing(self, session, owner, req, now):
        fields = req.fields.model_dump(mode="json", exclude_unset=True)
        command = Command.model_validate_json(
            chat._json_bytes(
                {
                    "operation": "EDIT",
                    "deal_id": req.deal_id,
                    "expected_revision": req.expected_revision,
                    "idempotency_key": req.idempotency_key,
                    "correction_reason": req.reason,
                    "edit": fields,
                }
            )
        )
        prior = chat._event_by_key(
            session,
            OwnerManualTenderEvent,
            owner.organization_id,
            command.idempotency_key,
        )
        if prior is not None:
            return chat._registry_stage(session, owner, command, now), "FILL_MISSING"
        row, deal = register._row(session, owner.organization_id, req.deal_id)
        if row.revision != req.expected_revision:
            raise register.RegisterConflict("stale registry revision")
        if not _never_known_registry(session, row, deal, fields):
            return _noop(req.deal_id, row.revision, "registry"), "NO_CHANGE"
        return chat._registry_stage(session, owner, command, now), "FILL_MISSING"

    def _analysis(self, session, owner, req, now):
        org, deal = owner.organization_id, req.deal_id
        batch = "append-interpretation:" + chat._sha([org, req.idempotency_key])
        batch_sha = chat._sha(req.model_dump(mode="json", exclude={"correlation_id"}))
        register.lock_owner_reported_number(session, org, batch)
        anchor = analysis._anchor(session, org, deal, lock=True)
        prior = list(
            session.scalars(
                select(OwnerTenderAnalysisEvent)
                .where(
                    OwnerTenderAnalysisEvent.organization_id == org,
                    OwnerTenderAnalysisEvent.request["command"][
                        "source_batch_id"
                    ].as_string()
                    == batch,
                )
                .order_by(OwnerTenderAnalysisEvent.revision)
                .limit(chat.MAX_PREFILL_FIELDS + 1)
            )
        )
        if prior:
            if req.prepared_batch_id is not None:
                # Prepared executions are only replayable via their committed
                # immutable mutation receipt, never recovered from a partial
                # domain event chain or from an expired packet.
                raise register.RegisterConflict("prepared receipt missing")
            if (
                len(prior) > chat.MAX_PREFILL_FIELDS
                or any(
                    e.deal_id != deal
                    or e.operation != "REPLACE_EXTRACTION"
                    or e.request["command"].get("source_batch_sha256") != batch_sha
                    for e in prior
                )
                or [e.revision for e in prior]
                != list(
                    range(
                        req.expected_revision + 1,
                        req.expected_revision + 1 + len(prior),
                    )
                )
            ):
                raise register.RegisterConflict("append batch identity conflict")
            return {
                "stream": "analysis",
                "deal_id": deal,
                "committed_revision": prior[-1].revision,
                "event_ids": [e.event_id for e in prior],
                "event_pins": [chat._sha(e.result) for e in prior],
                "replayed": True,
                "changed_fields": [
                    {
                        "field_id": e.request["command"]["field_id"],
                        "item_id": e.request["command"]["item_id"],
                    }
                    for e in prior
                ],
            }, "FILL_MISSING"
        if anchor.revision != req.expected_registry_revision:
            raise register.RegisterConflict("stale registry revision")
        analysis._anchor(session, org, deal, mutable=True)
        head = analysis._head(session, org, deal, self.base.catalog, lock=True)
        revision = head.revision if head else 0
        if revision != req.expected_revision:
            raise register.RegisterConflict("stale analysis revision")
        e = OwnerTenderAnalysisEvent
        count, first, last = session.execute(
            select(
                func.count(e.event_id), func.min(e.revision), func.max(e.revision)
            ).where(e.organization_id == org, e.deal_id == deal)
        ).one()
        if (
            count != revision
            or (revision and (first != 1 or last != revision))
            or (not revision and (first is not None or last is not None))
        ):
            raise register.RegisterConflict("analysis history incomplete")
        if (
            revision == 0
            and session.scalar(
                select(OwnerTenderAnalysisField.field_id)
                .where(
                    OwnerTenderAnalysisField.organization_id == org,
                    OwnerTenderAnalysisField.deal_id == deal,
                )
                .limit(1)
            )
            is not None
        ):
            raise register.RegisterConflict("analysis field without history")
        facts, interpretation = anchor.facts, req.interpretation
        manifest = None
        if interpretation is None:
            if self.prepared_batches is None:
                raise PermissionError("prepared append resolver unavailable")
            interpretation, manifest = self.prepared_batches.resolve(
                owner=owner,
                request=req,
                catalog=self.base.catalog,
                policy_sha256=self.authority.policy_sha256,
                now=now,
            )
        identity = facts.get("identity") or {}
        if (
            not identity.get("manual_id")
            or any(
                identity.get(k) is not None
                for k in ("native_id", "authority_id", "namespace", "lot_id")
            )
            or identity.get("lot_confirmed") is not False
            or facts.get("reported_lot") is not None
            or facts.get("law") != interpretation.law
            or chat._number(facts) != interpretation.procedure_id
        ):
            raise PermissionError(
                "held source does not bind owner procedure-only record"
            )
        prepared, extractor = prepare_interpretation(
            interpretation=interpretation,
            catalog=self.base.catalog,
            source_documents=self.base.source_documents,
            organization_id=org,
            deal_id=deal,
            actor_id=owner.actor_id,
            now=now,
        )
        if manifest is not None and targets_of(prepared) != manifest["targets"]:
            raise PermissionError("prepared targets do not match requalified source")
        manifest_data = {"prepared_manifest": manifest} if manifest is not None else {}
        new = _new_analysis_rows(
            session,
            org=org,
            deal_id=deal,
            catalog=self.base.catalog,
            prepared=prepared,
            head_revision=revision,
        )
        if not new:
            return {**_noop(deal, revision, "analysis"), **manifest_data}, "NO_CHANGE"
        prepared = {**prepared, "extraction_candidates": new}
        kwargs = {
            "catalog_raw": self.base.catalog_raw,
            "deal_id": deal,
            "batch_id": batch,
            "expected_revision": revision,
            "batch_scope_sha256": batch_sha,
        }
        payloads = command_payloads(prepared, organization_id=org, **kwargs)
        result = apply_prefill_batch(
            session, extractor, prepared, catalog=self.base.catalog, clock=now, **kwargs
        )
        events = [
            chat._event_by_key(
                session, OwnerTenderAnalysisEvent, org, p["idempotency_key"]
            )
            for p in payloads
        ]
        if (
            result["state"] != "STAGED_AWAIT_OUTER_COMMIT_AND_READBACK"
            or any(e is None for e in events)
            or result["event_ids"] != [e.event_id for e in events]
        ):
            raise register.RegisterConflict("append analysis evidence mismatch")
        return {
            **manifest_data,
            "stream": "analysis",
            "deal_id": deal,
            "committed_revision": result["analysis_revision"],
            "event_ids": [e.event_id for e in events],
            "event_pins": [chat._sha(e.result) for e in events],
            "replayed": False,
            "changed_fields": [
                {"field_id": p["field_id"], "item_id": p["item_id"]} for p in payloads
            ],
        }, "FILL_MISSING"

    def invoke(self, *, operation, request, principal, policy_sha256):
        correlation, commit_started = None, False
        diagnostic_stage = None
        try:
            if (
                type(operation) is not str
                or operation not in APPEND_REQUEST_TYPES
                or type(request) is not dict
            ):
                return chat._response(None, None, "INVALID_REQUEST")
            raw_correlation = request.get("correlation_id")
            if type(raw_correlation) is str and re.fullmatch(
                r"[A-Za-z0-9:_-]{1,128}", raw_correlation
            ):
                correlation = raw_correlation
            if policy_sha256 != self.authority.policy_sha256:
                raise PermissionError("append policy not admitted")
            owner = self.base._principal(principal, write=True)
            diagnostic_stage = "REQUEST_SCHEMA"
            raw = chat._json_bytes(request)
            if not 0 < len(raw) <= chat.MAX_REQUEST_BYTES:
                raise ValueError("bounded append request")
            req = APPEND_REQUEST_TYPES[operation].model_validate_json(raw)
            correlation = req.correlation_id
            diagnostic_stage = "ANALYSIS_VALIDATION"
            fn = {
                "tender_create_append_only": self._create,
                "tender_add_missing": self._missing,
                "tender_analysis_add_unknown": self._analysis,
            }[operation]
            receipt_id = None
            with self.base.sessions() as session, session.begin():
                prior = existing_receipt(
                    session,
                    owner,
                    "APPEND",
                    operation,
                    req,
                    self.base.catalog,
                    policy_sha=self.authority.policy_sha256,
                    historical_policy_sha=(
                        None
                        if operation == "tender_analysis_add_unknown"
                        and req.prepared_batch_id is not None
                        else self.authority.historical_policy_sha256
                    ),
                )
                if prior is not None:
                    receipt = {**prior.domain_receipt, "replayed": True}
                    kind, receipt_id = prior.change_kind, prior.receipt_id
                else:
                    now = self.base.clock()
                    receipt, kind = fn(session, owner, req, now)
                    receipt_id = stage_receipt(
                        session,
                        owner,
                        "APPEND",
                        operation,
                        req,
                        self.base.catalog,
                        receipt,
                        kind,
                        now,
                        policy_sha=self.authority.policy_sha256,
                    )
                if operation == "tender_analysis_add_unknown":
                    if req.prepared_batch_id is not None:
                        manifest = verify_manifest(
                            req, receipt.get("prepared_manifest")
                        )
                        allowed = {
                            (x["field_id"], x["item_id"]) for x in manifest["targets"]
                        }
                        changed = [
                            (x["field_id"], x["item_id"])
                            for x in receipt["changed_fields"]
                        ]
                        if (
                            len(changed) != len(set(changed))
                            or not set(changed) <= allowed
                            or len(changed) != len(receipt["event_ids"])
                        ):
                            raise register.RegisterConflict(
                                "prepared target receipt mismatch"
                            )
                    elif "prepared_manifest" in receipt:
                        raise register.RegisterConflict(
                            "direct receipt contains prepared manifest"
                        )
                # Receipt-only no-op is also a durable idempotency claim.
                commit_started = True
            with self.base.sessions() as session, session.begin():
                if receipt_id is not None:
                    verified_receipt(session, owner, receipt_id, lane="APPEND")
                result = chat._readback(session, owner, receipt, self.base.catalog)
            result.update(
                change_kind=kind,
                before_revision=receipt["committed_revision"]
                - len(receipt["event_ids"]),
                after_revision=receipt["committed_revision"],
                preimage_backup={"state": "NOT_REQUIRED"},
            )
            return chat._response(
                operation,
                correlation,
                "READBACK_PASS" if kind == "NO_CHANGE" else "COMMITTED_READBACK_PASS",
                result,
            )
        except Exception as exc:  # noqa: BLE001 - existing typed redacted failure contract
            if commit_started:
                return chat._response(
                    operation, correlation, "HOLD_RECONCILE_NO_REPLAY"
                )
            if isinstance(exc, chat.DuplicateReview):
                return chat._response(
                    operation,
                    correlation,
                    "DUPLICATE_REVIEW",
                    {"candidates": exc.candidates},
                )
            if isinstance(exc, PermissionError):
                return chat._response(operation, correlation, "DENIED")
            if type(exc) is LookupError:
                return chat._response(operation, correlation, "NOT_FOUND")
            if isinstance(exc, (register.RegisterConflict, IntegrityError)):
                return chat._response(operation, correlation, "CONFLICT")
            if isinstance(exc, (ValidationError, ValueError, TypeError, OverflowError)):
                data = None
                if (
                    operation == "tender_analysis_add_unknown"
                    and diagnostic_stage is not None
                ):
                    data = {
                        "diagnostic": safe_analysis_diagnostic(
                            exc, stage=diagnostic_stage, catalog=self.base.catalog
                        )
                    }
                return chat._response(operation, correlation, "INVALID_REQUEST", data)
            return chat._response(operation, correlation, "HOLD_RECONCILE_NO_REPLAY")
