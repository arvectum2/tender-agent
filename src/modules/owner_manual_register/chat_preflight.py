"""Deterministic preflight for the existing owner chat tools, not an executor.

Only a separate caller that has reviewed the original authenticated user turn
may supply a ReviewedOwnerTurn. The typed record is not proof of authorship,
transport authorization, a native approval, or an independent source grant.
"""

import re

from pydantic import ConfigDict

from .chat_schemas import Digest, GetRequest, ListRequest, SearchRequest, UpdateRequest
from .chat_service import _json_bytes, _sha
from .schemas import Text
from .submission_reconcile import (
    OwnerSubmissionAttestation,
    ReconciliationHold,
    _check_row,
    _data,
)

NUMBER = r"(?:[0-9]{19}|[0-9]{11})"
PHRASES = {
    "подался": "RECORD_SUBMITTED",
    "подал заявку": "RECORD_SUBMITTED",
    "заявка подана": "RECORD_SUBMITTED",
    "no go": "RECORD_DECISION",
    "no-go": "RECORD_DECISION",
    "мы выиграли закупку": "RECORD_OUTCOME_WON",
    "мы выиграли": "RECORD_OUTCOME_WON",
    "мы проиграли": "RECORD_OUTCOME_LOST",
    "мы заняли второе место": "RECORD_OUTCOME_SECOND_PLACE",
}
WAITING = {
    "покажи все закупки, по которым ожидаются результаты",
    "покажи закупки, по которым ожидаются результаты",
    "покажи закупки в ожидании результатов",
}
MAX_READS = 8


class ReviewedOwnerTurn(OwnerSubmissionAttestation):
    """Caller-reviewed binding for one exact natural-language owner turn."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    utterance: Text
    utterance_sha256: Digest


def _normal(text):
    # Only one bounded line, no quotes, markup, multiline prompt or chat log.
    if (
        type(text) is not str
        or not text
        or len(text) > 512
        or any(x in text for x in ('"', "'", "«", "»", "\n", "\r", ";", "<", ">", "`"))
    ):
        raise ReconciliationHold("one explicit owner utterance required")
    return " ".join(text.casefold().split()).rstrip(".!")


def _intent(utterance, *, procedure_id):
    phrase = _normal(utterance)
    # The exact number may be in the turn or in an independently reviewed
    # single-card context. No last-tender/global default, title or price lookup.
    number_matches = re.findall(r"(?<![0-9])" + NUMBER + r"(?![0-9])", phrase)
    if len(number_matches) > 1 or (
        number_matches and number_matches[0] != procedure_id
    ):
        raise ReconciliationHold("different or multiple procedure numbers")
    if number_matches:
        phrase = re.sub(r"^по закупке (?:№\s*)?" + NUMBER + r"[:,]?\s+", "", phrase)
    else:
        phrase = phrase.removeprefix("по этой закупке ")
    op = PHRASES.get(phrase)
    if op is not None:
        return op, {}
    # Only explicitly owner-reported integer rubles. No decimals, price
    # arithmetic, NMC, competitor amount, alternative or approximate price.
    m = re.fullmatch(
        r"(?:подался|подал заявку) за ([1-9][0-9]{0,12}|[1-9][0-9]{0,2}(?: [0-9]{3}){1,4}) (?:рублей|рубля|рубль|руб\.?|₽)",
        phrase,
    )
    if not m:
        raise ReconciliationHold("unsupported or ambiguous owner lifecycle phrase")
    price = int(m[1].replace(" ", "")) * 100
    if price > 10**15:
        raise ReconciliationHold("offer outside typed monetary bound")
    return "RECORD_SUBMITTED", {"offer_kopecks": price}


def _typed(model, request):
    return model.model_validate_json(_json_bytes(request)).model_dump(
        mode="json", exclude_unset=True
    )


def plan_owner_read(utterance, *, correlation_id):
    """Map narrow common read requests to existing scoped owner read tools."""
    phrase = _normal(utterance)
    args = {"correlation_id": correlation_id, "limit": 100}
    if phrase in WAITING:
        return {
            "tool": "tender_search",
            "args": _typed(
                SearchRequest,
                {
                    **args,
                    "submitted": True,
                    "owner_outcome": "PENDING",
                    "include_archived": False,
                },
            ),
        }
    if phrase in {"покажи реестр закупок", "покажи все закупки в реестре"}:
        return {
            "tool": "tender_list",
            "args": _typed(
                ListRequest,
                {
                    **args,
                    "include_archived": False,
                },
            ),
        }
    m = re.fullmatch(
        r"(?:найди закупку|покажи закупку) (?:№\s*)?(" + NUMBER + r")", phrase
    )
    if m:
        return {
            "tool": "tender_search",
            "args": _typed(
                SearchRequest,
                {
                    **args,
                    "procedure_id": m[1],
                    "include_archived": True,
                },
            ),
        }
    # Generic market discovery is not a register query and the finite DTR
    # archive is not live market coverage. Never silently map one to the other.
    raise ReconciliationHold("clarify registry query or market discovery")


def plan_exact_reads(
    *, procedure_id, deal_id, search_correlation_id, get_correlation_id
):
    """Both reads required without law filter (detect cross-law duplicates)."""
    if type(procedure_id) is not str or not re.fullmatch(NUMBER, procedure_id):
        raise ReconciliationHold("exact EIS procedure number required")
    if search_correlation_id == get_correlation_id:
        raise ReconciliationHold("distinct read correlation IDs required")
    return (
        {
            "tool": "tender_search",
            "args": _typed(
                SearchRequest,
                {
                    "correlation_id": search_correlation_id,
                    "procedure_id": procedure_id,
                    "include_archived": True,
                    "limit": 100,
                },
            ),
        },
        {
            "tool": "tender_get",
            "args": _typed(
                GetRequest,
                {
                    "correlation_id": get_correlation_id,
                    "deal_id": deal_id,
                },
            ),
        },
    )


def plan_exact_read_batch(identities):
    """Bound mechanical planning, not a new API or multi-write transaction."""
    if (
        type(identities) not in (list, tuple)
        or not 1 <= len(identities) <= MAX_READS // 2
    ):
        raise ReconciliationHold("batch requires one to four exact distinct cards")
    plans = [plan_exact_reads(**x) for x in identities]
    procedures = [p[0]["args"]["procedure_id"] for p in plans]
    deals = [p[1]["args"]["deal_id"] for p in plans]
    flat = tuple(x for p in plans for x in p)
    correlations = {x["args"]["correlation_id"] for x in flat}
    if (
        len(set(procedures)) != len(plans)
        or len(set(deals)) != len(plans)
        or len(correlations) != len(flat)
    ):
        raise ReconciliationHold("duplicate procedure, card, or correlation")
    return flat


def plan_owner_lifecycle(
    search, readback, turn, *, search_request, get_request, correlation_id
):
    """Return one exact protected draft and pins or an explicit no-op.

    Search/get request objects must be independently held by the authenticated
    caller from before the calls, not reconstructed from an arbitrary response.
    The caller verifies direct owner authorship, original utterance digest,
    selector binding and native authorization. This routine dispatches nothing.
    """
    if type(turn) is not ReviewedOwnerTurn:
        raise ReconciliationHold("direct reviewed owner turn required")
    if (turn.law, len(turn.procedure_id)) not in {("44", 19), ("223", 11)} or any(
        type(x) is not dict for x in (search, readback, search_request, get_request)
    ):
        raise ReconciliationHold("invalid exact procedure scope or typed read input")
    if _sha(turn.utterance) != turn.utterance_sha256:
        raise ReconciliationHold("owner utterance pin mismatch")
    expected = plan_exact_reads(
        procedure_id=turn.procedure_id,
        deal_id=turn.deal_id,
        search_correlation_id=search_request.get("correlation_id"),
        get_correlation_id=get_request.get("correlation_id"),
    )
    if (
        search_request != expected[0]["args"]
        or get_request != expected[1]["args"]
        or search.get("correlation_id") != search_request["correlation_id"]
        or readback.get("correlation_id") != get_request["correlation_id"]
        or correlation_id
        in {search_request["correlation_id"], get_request["correlation_id"]}
    ):
        raise ReconciliationHold("independently held exact read request mismatch")
    op, payload = _intent(turn.utterance, procedure_id=turn.procedure_id)
    found = _data(search, "tender_search", "READBACK_PASS")
    row = _data(readback, "tender_get", "READBACK_PASS").get("tender")
    if (
        found.get("scope") != "OWNER_REGISTER_ONLY"
        or type(found.get("matched_count")) is not int
        or found["matched_count"] != 1
        or "next_after_deal_id" not in found
        or found["next_after_deal_id"] is not None
        or type(found.get("rows")) is not list
        or len(found["rows"]) != 1
    ):
        raise ReconciliationHold("unique complete exact search required")
    short = found["rows"][0]
    _check_row(short, turn)
    _check_row(row, turn)
    if row.get("organization_id") != turn.organization_id or any(
        k not in row or row[k] != v for k, v in short.items()
    ):
        raise ReconciliationHold("scope or revision readback mismatch")
    if (
        "reported_lot" not in row
        or row["reported_lot"] is not None
        or row.get("handoffs") != []
        or row.get("owner_decision") not in {"UNDECIDED", "GO", "NO_GO", "DEFER"}
        or row.get("owner_outcome")
        not in {
            "PENDING",
            "WON",
            "LOST",
            "SECOND_PLACE",
            "REJECTED",
            "CANCELLED",
            "WITHDRAWN",
        }
        or any(
            k not in row
            for k in (
                "offer_kopecks",
                "award_kopecks",
                "submitted_date",
                "submitted_at_utc",
                "outcome_date",
                "outcome_at_utc",
                "reported_contract_state",
                "reported_contract_kopecks",
                "owner_place",
                "competitor_winner_kopecks",
            )
        )
    ):
        raise ReconciliationHold(
            "incomplete lifecycle readback or existing AWM handoff"
        )
    if op == "RECORD_SUBMITTED":
        if (
            row["owner_decision"] not in {"GO", "UNDECIDED"}
            or row["owner_outcome"] != "PENDING"
        ):
            raise ReconciliationHold(
                "submission conflicts with recorded decision or result"
            )
        if row["submitted"]:
            if payload and row["offer_kopecks"] != payload["offer_kopecks"]:
                raise ReconciliationHold(
                    "existing submission price requires explicit correction"
                )
            return None
        if any(row[k] is not None for k in ("submitted_date", "submitted_at_utc")):
            raise ReconciliationHold("conflicting recorded submission dates")
        if payload and row["offer_kopecks"] not in (None, payload["offer_kopecks"]):
            raise ReconciliationHold(
                "different already-recorded price requires explicit correction"
            )
        cmd = {"operation": op, "submit": payload}
    elif op == "RECORD_DECISION":
        if (
            row["submitted"]
            or row["owner_outcome"] != "PENDING"
            or any(
                row[k] is not None
                for k in (
                    "offer_kopecks",
                    "reported_contract_state",
                    "reported_contract_kopecks",
                )
            )
        ):
            raise ReconciliationHold(
                "NO GO conflicts with prior participation or contract"
            )
        if row["owner_decision"] == "NO_GO":
            return None
        if row["owner_decision"] != "UNDECIDED":
            raise ReconciliationHold(
                "existing owner decision requires explicit correction"
            )
        cmd = {"operation": op, "decision": {"owner_decision": "NO_GO"}}
    else:
        outcome = op.removeprefix("RECORD_OUTCOME_")
        if not row["submitted"] or row["owner_decision"] not in {"GO", "UNDECIDED"}:
            raise ReconciliationHold("result conflicts with recorded lifecycle")
        if row["owner_outcome"] == outcome:
            return None
        if row["owner_outcome"] != "PENDING":
            raise ReconciliationHold("result conflicts with recorded lifecycle")
        if any(
            row[k] is not None
            for k in (
                "outcome_date",
                "outcome_at_utc",
                "award_kopecks",
                "owner_place",
                "competitor_winner_kopecks",
            )
        ):
            raise ReconciliationHold(
                "existing result/ranking facts require separate reconciliation"
            )
        if outcome != "WON" and any(
            row[k] is not None
            for k in ("reported_contract_state", "reported_contract_kopecks")
        ):
            raise ReconciliationHold("losing result conflicts with recorded contract")
        cmd = {"operation": "RECORD_OUTCOME", "outcome": {"owner_outcome": outcome}}
    request = _typed(
        UpdateRequest,
        {
            "correlation_id": correlation_id,
            "command": {
                **cmd,
                "deal_id": turn.deal_id,
                "expected_revision": turn.registry_revision,
                "correction_reason": turn.reason,
                "evidence_ref": turn.evidence_ref,
                "idempotency_key": "owner-turn:"
                + _sha([turn.model_dump(mode="json"), _sha(row)]),
            },
        },
    )
    return {
        "tool": "tender_update",
        "args": request,
        "request_sha256": _sha(request),
        "preimage_sha256": _sha(readback),
        "native_gate": "REQUIRED",
    }
