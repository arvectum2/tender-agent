"""Transaction-owned AMC owner form policy; no fabricated ARC principal/grant.

Only the actual authenticated owner UI adapter can call these source helpers.
The caller owns the outer commit, explicit AWM prepare consumption and fresh
readback. No route/config, external call or permission change is made here.
"""

import re

from sqlalchemy import func, select

from . import analysis_service as analysis
from . import chat_service as chat
from . import service as register
from .analysis_models import OwnerTenderAnalysisEvent, OwnerTenderAnalysisField
from .analysis_schemas import AnalysisCommand
from .append_policy import AppendOnlyAuthority, _never_known_registry, _noop
from .append_schemas import MissingFields
from .models import OwnerManualTenderEvent
from .mutation_receipts import (
    existing_receipt,
    stage_preimage,
    stage_receipt,
    verified_receipt,
)
from .schemas import Command


def _append_authority(principal, catalog, authority):
    if (
        type(authority) is not AppendOnlyAuthority
        or authority.subject != "arc-owner"
        or authority.organization_id != "arvectum"
        or principal.organization_id != "arvectum"
        or type(authority.policy_sha256) is not str
        or not re.fullmatch(r"[0-9a-f]{64}", authority.policy_sha256)
        or (
            authority.historical_policy_sha256 is not None
            and (
                type(authority.historical_policy_sha256) is not str
                or not re.fullmatch(r"[0-9a-f]{64}", authority.historical_policy_sha256)
                or authority.historical_policy_sha256 == authority.policy_sha256
            )
        )
        or type(authority.owner_authorization_reference) is not str
        or not 0 < len(authority.owner_authorization_reference) <= 256
        or authority.organization_id != principal.organization_id
        or authority.actor_id != principal.actor_id
        or authority.catalog_sha256 != catalog.sha256
    ):
        raise PermissionError("reviewed owner append policy binding required")
    return authority.policy_sha256


def _neutral_create(command):
    f = command.create.facts
    if (
        command.create.attach_deal_id is not None
        or f.identity.native_id is not None
        or f.legacy_origin is not None
        or f.submitted
        or f.owner_decision != "UNDECIDED"
        or f.owner_outcome != "PENDING"
        or any(
            getattr(f, k) is not None
            for k in (
                "submitted_at_utc",
                "submitted_date",
                "offer_kopecks",
                "award_kopecks",
                "owner_place",
                "owner_place_evidence",
                "competitor_winner_kopecks",
                "competitor_winner_evidence",
                "outcome_at_utc",
                "outcome_date",
                "reported_contract_state",
                "reported_contract_kopecks",
                "complaint_status",
            )
        )
    ):
        raise PermissionError("new owner card must remain neutral")


def _original(session, principal, domain):
    if domain["event_ids"]:
        model = (
            OwnerTenderAnalysisEvent
            if domain["stream"] == "analysis"
            else OwnerManualTenderEvent
        )
        row = session.scalar(
            select(model).where(
                model.organization_id == principal.organization_id,
                model.deal_id == domain["deal_id"],
                model.event_id == domain["event_ids"][-1],
            )
        )
        if row is None or chat._sha(row.result) != domain["event_pins"][-1]:
            raise register.RegisterConflict("owner event proof absent")
        return row.result
    # A no-op receipt has no new domain event. Recover the exact historical
    # event at its committed revision rather than relabel current facts.
    model = (
        OwnerTenderAnalysisEvent
        if domain["stream"] == "analysis"
        else OwnerManualTenderEvent
    )
    previous = session.scalar(
        select(model).where(
            model.organization_id == principal.organization_id,
            model.deal_id == domain["deal_id"],
            model.revision == domain["committed_revision"],
        )
    )
    revision_key = "analysis_revision" if domain["stream"] == "analysis" else "revision"
    if (
        previous is None
        or type(previous.result) is not dict
        or previous.result.get("deal_id") != domain["deal_id"]
        or previous.result.get(revision_key) != domain["committed_revision"]
    ):
        raise register.RegisterConflict("original historical no-op state unavailable")
    return previous.result


def _staged(session, principal, domain, kind, lane, receipt_id=None, historical=False):
    return {
        "domain_receipt": domain,
        "mutation_receipt_id": receipt_id,
        "change_kind": kind,
        "historical_replay": historical,
        "lane": lane,
        "original_result": _original(session, principal, domain),
    }


def _prior_stage(session, principal, prior, lane):
    return _staged(
        session,
        principal,
        {**prior.domain_receipt, "replayed": True},
        prior.change_kind,
        lane,
        prior.receipt_id,
    )


def stage_owner_ui_registry(
    session,
    principal,
    command,
    *,
    catalog,
    clock,
    append_missing=False,
    append_authority=None,
):
    register._authorized(principal)
    if (
        type(command) is not Command
        or type(append_missing) is not bool
        or not session.in_transaction()
    ):
        raise PermissionError("typed caller-owned owner transaction required")
    is_append = command.operation == "CREATE" or append_missing
    lane = "APPEND" if is_append else "PROTECTED"
    policy_sha = (
        _append_authority(principal, catalog, append_authority) if is_append else None
    )
    operation = "amc_registry_" + command.operation.lower()
    if command.operation == "CREATE":
        _neutral_create(command)
    elif append_missing and command.operation != "EDIT":
        raise PermissionError("only missing descriptive fields can append")
    fields = None
    if append_missing and command.operation == "EDIT":
        fields = command.edit.model_dump(mode="json", exclude_unset=True)
        MissingFields.model_validate_json(chat._json_bytes(fields))
    prior = existing_receipt(
        session,
        principal,
        lane,
        operation,
        command,
        catalog,
        policy_sha=policy_sha,
        historical_policy_sha=append_authority.historical_policy_sha256
        if is_append
        else None,
    )
    if prior is not None:
        return _prior_stage(session, principal, prior, lane)
    now = clock
    old = chat._event_by_key(
        session,
        OwnerManualTenderEvent,
        principal.organization_id,
        command.idempotency_key,
    )
    if old is not None:
        # Exact immutable pre-policy replay only. An old protected event cannot
        # acquire an append receipt or silently become an unconfirmed write.
        if is_append and command.operation != "CREATE":
            raise register.RegisterConflict(
                "old operation requires historical readback"
            )
        domain = chat._registry_stage(session, principal, command, now)
        if not domain["replayed"]:
            raise register.RegisterConflict("historical replay mutated")
        kind = (
            "CREATE"
            if command.operation == "CREATE"
            else {"ARCHIVE": "ARCHIVE", "RESTORE": "RESTORE"}.get(
                command.operation, "REPLACE_EXISTING"
            )
        )
        return _staged(session, principal, domain, kind, lane, historical=True)
    backup = None
    if command.operation == "CREATE":
        c = command.create
        register.lock_owner_reported_number(
            session,
            principal.organization_id,
            c.facts.reported_procedure_id
            or chat._sha(["manual", chat._norm(c.title), chat._norm(c.customer_name)]),
        )
        if chat._candidate_matches(
            session, principal, c.facts, c.title, c.customer_name
        ):
            raise register.RegisterConflict("possible existing owner tender")
        kind = "CREATE"
        domain = chat._registry_stage(session, principal, command, now)
    elif append_missing:
        row, deal = register._row(session, principal.organization_id, command.deal_id)
        if row.revision != command.expected_revision:
            raise register.RegisterConflict("stale registry revision")
        if _never_known_registry(session, row, deal, fields):
            kind = "FILL_MISSING"
            domain = chat._registry_stage(session, principal, command, now)
        else:
            kind = "NO_CHANGE"
            domain = _noop(row.deal_id, row.revision, "registry")
    else:
        backup = stage_preimage(session, principal, operation, command, catalog, now)
        kind = {"ARCHIVE": "ARCHIVE", "RESTORE": "RESTORE"}.get(
            command.operation, "REPLACE_EXISTING"
        )
        domain = chat._registry_stage(session, principal, command, now)
    receipt_id = stage_receipt(
        session,
        principal,
        lane,
        operation,
        command,
        catalog,
        domain,
        kind,
        now,
        policy_sha=policy_sha,
        backup=backup,
    )
    return _staged(session, principal, domain, kind, lane, receipt_id)


def _ui_analysis_append(session, principal, command, catalog, clock):
    org, deal = principal.organization_id, command.deal_id
    anchor = analysis._anchor(session, org, deal, lock=True)
    if anchor.revision != command.expected_registry_revision:
        raise register.RegisterConflict("stale registry revision")
    analysis._anchor(session, org, deal, mutable=True)
    head = analysis._head(session, org, deal, catalog, lock=True)
    rev = head.revision if head else 0
    if rev != command.expected_revision:
        raise register.RegisterConflict("stale analysis revision")
    e = OwnerTenderAnalysisEvent
    count, first, last = session.execute(
        select(
            func.count(e.event_id), func.min(e.revision), func.max(e.revision)
        ).where(e.organization_id == org, e.deal_id == deal)
    ).one()
    if (
        count != rev
        or (rev and (first != 1 or last != rev))
        or (not rev and (first is not None or last is not None))
    ):
        raise register.RegisterConflict("analysis history incomplete")
    if (
        rev == 0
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
    spec = catalog.lookup(command.field_id, command.item_id)
    if (
        command.operation != "SET_OVERRIDE"
        or command.fact is None
        or command.fact.state not in {"KNOWN", "NOT_APPLICABLE"}
        or not spec.owner_editable
        or spec.canonical_projection is not None
    ):
        raise PermissionError("explicit owner fact only in new analysis occurrence")
    wanted = analysis._normal_fact(spec, command.fact).model_dump(mode="json")
    key = (org, deal, command.field_id, command.item_id or "")
    row = session.get(OwnerTenderAnalysisField, key, populate_existing=True)
    if row is not None:
        if not 1 <= row.updated_revision <= rev:
            raise register.RegisterConflict("analysis row/head mismatch")
        if (
            row.owner_override is not None
            and row.owner_override.get("fact") == wanted
            and row.effective_state == wanted["state"]
        ):
            return _noop(deal, rev, "analysis"), "NO_CHANGE"
        raise register.RegisterConflict("existing analysis requires protected review")
    past = (
        select(e.event_id)
        .where(
            e.organization_id == org,
            e.deal_id == deal,
            e.request["command"]["field_id"].as_string() == command.field_id,
            e.request["command"]["item_id"].as_string().is_(None)
            if command.item_id is None
            else e.request["command"]["item_id"].as_string() == command.item_id,
        )
        .limit(1)
    )
    if session.scalar(past) is not None:
        raise register.RegisterConflict("historical analysis requires protected review")
    return chat._analysis_stage(
        session, principal, command, catalog, clock
    ), "FILL_MISSING"


def stage_owner_ui_analysis(
    session,
    principal,
    command,
    *,
    catalog,
    clock,
    append_missing=False,
    append_authority=None,
):
    register._authorized(principal)
    if (
        type(command) is not AnalysisCommand
        or type(append_missing) is not bool
        or not session.in_transaction()
        or command.operation not in {"SET_OVERRIDE", "CLEAR_OVERRIDE"}
        or command.expected_registry_revision is None
    ):
        raise PermissionError("typed owner analysis and registry CAS required")
    lane = "APPEND" if append_missing else "PROTECTED"
    policy_sha = (
        _append_authority(principal, catalog, append_authority)
        if append_missing
        else None
    )
    op = "amc_analysis_update"
    prior = existing_receipt(
        session,
        principal,
        lane,
        op,
        command,
        catalog,
        policy_sha=policy_sha,
        historical_policy_sha=append_authority.historical_policy_sha256
        if append_missing
        else None,
    )
    if prior is not None:
        return _prior_stage(session, principal, prior, lane)
    old = chat._event_by_key(
        session,
        OwnerTenderAnalysisEvent,
        principal.organization_id,
        command.idempotency_key,
    )
    if old is not None:
        if append_missing:
            raise register.RegisterConflict(
                "old operation requires historical readback"
            )
        domain = chat._analysis_stage(session, principal, command, catalog, clock)
        if not domain["replayed"]:
            raise register.RegisterConflict("historical replay mutated")
        return _staged(
            session, principal, domain, "REPLACE_EXISTING", lane, historical=True
        )
    backup = None
    if append_missing:
        domain, kind = _ui_analysis_append(session, principal, command, catalog, clock)
    else:
        backup = stage_preimage(session, principal, op, command, catalog, clock)
        domain = chat._analysis_stage(session, principal, command, catalog, clock)
        kind = "REPLACE_EXISTING"
    receipt_id = stage_receipt(
        session,
        principal,
        lane,
        op,
        command,
        catalog,
        domain,
        kind,
        clock,
        policy_sha=policy_sha,
        backup=backup,
    )
    return _staged(session, principal, domain, kind, lane, receipt_id)


def verify_owner_ui_readback(session, principal, staged, catalog):
    """Fresh after-commit readback; never assert backup before actual custody."""
    register._authorized(principal)
    domain = staged["domain_receipt"]
    result = chat._readback(session, principal, domain, catalog)
    backup_state = {"state": "NOT_REQUIRED"}
    if staged["mutation_receipt_id"] is not None:
        row, backup_state = verified_receipt(
            session, principal, staged["mutation_receipt_id"], lane=staged["lane"]
        )
        if (
            row.domain_receipt["event_ids"] != domain["event_ids"]
            or row.domain_receipt["event_pins"] != domain["event_pins"]
        ):
            raise register.RegisterConflict("UI mutation receipt differs")
    elif staged["lane"] == "PROTECTED" and staged["historical_replay"]:
        backup_state = {"state": "HISTORICAL_UNAVAILABLE"}
    elif not staged["historical_replay"]:
        raise register.RegisterConflict("UI mutation receipt absent")
    result.update(
        change_kind=staged["change_kind"],
        before_revision=domain["committed_revision"] - len(domain["event_ids"]),
        after_revision=domain["committed_revision"],
        preimage_backup=backup_state,
    )
    return result
