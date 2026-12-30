"""Read-only owner result review from authenticated register and admitted sources.

The trusted collector must verify original artifacts separately. The queue
neither fetches sources nor creates tracker/intake records, acts on tenders,
or implies the owner's bidder identity from an official procedure result.
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

from .chat_service import SCHEMA
from .chat_source import MAX_REPORT_AGE

SHA = re.compile(r"[0-9a-f]{64}")
STAGES = {
    "NOTICE",
    "CANCELLATION",
    "PUBLISHED_RANKING",
    "FINAL_PROTOCOL",
    "PUBLISHED_WINNER_RESULT",
}


class WatchHold(ValueError):
    """Unconfirmed evidence; never source absence."""


def need(condition):
    if not condition:
        raise WatchHold("unconfirmed result-watch input")


def text(value):
    return (
        type(value) is str
        and 0 < len(value) <= 128
        and all(c.isprintable() for c in value)
    )


def utc(value):
    if type(value) is str:
        value = datetime.fromisoformat(value)
    need(type(value) is datetime and value.utcoffset() is not None)
    return value.astimezone(UTC)


def procedure(law, value):
    return type(value) is str and bool(
        re.fullmatch(
            r"[0-9]{19}" if law == "44" else r"[0-9]{11}" if law == "223" else r"(?!)",
            value,
        )
    )


@dataclass(frozen=True, slots=True)
class OfficialObservation:
    """Trusted adapter output after artifact verification; not a grant.

    result_id is an official protocol/decision ID, never a bidder/application
    ID. Source scope is asserted by the independently admitted adapter, not
    inferred from the local clock, a URL or archive date.
    """

    law: str
    procedure_id: str
    source_sha256: str
    notice_revision: str
    source_scope: str
    observed_at: datetime
    stage: str = "NOTICE"
    result_id: str | None = None
    deadline_utc: datetime | None = None
    lot_id: str | None = None


def validate(obs, now):
    need(type(obs) is OfficialObservation and procedure(obs.law, obs.procedure_id))
    need(type(obs.source_sha256) is str and bool(SHA.fullmatch(obs.source_sha256)))
    need(
        text(obs.notice_revision)
        and obs.source_scope in {"ARCHIVED_ONLY", "CURRENT_VERIFIED"}
    )
    need(
        type(obs.observed_at) is datetime
        and utc(obs.observed_at) <= now
        and obs.stage in STAGES
    )
    need(
        obs.deadline_utc is None
        or (type(obs.deadline_utc) is datetime and utc(obs.deadline_utc) is not None)
    )
    need(obs.lot_id is None or text(obs.lot_id))
    need(obs.result_id is None if obs.stage == "NOTICE" else text(obs.result_id))


def archived_notice_rows(readback):
    """Adapt existing dated DTR projection only; no new source request."""
    need(
        type(readback) is dict
        and readback.get("schema") == SCHEMA
        and readback.get("operation") == "tender_market_candidates"
        and readback.get("state") == "READBACK_PASS"
    )
    d = readback.get("data")
    need(type(d) is dict and d.get("scope") == "ADMITTED_DTR_ONLY")
    if d.get("source_state") == "UNAVAILABLE":
        return ()
    need(
        d.get("source_state") == "DATED_ARCHIVE_ONLY"
        and d.get("current_market_complete") is False
        and d.get("market_absence_proven") is False
        and d.get("truncated") is False
        and type(d.get("rows")) is list
        and len(d["rows"]) <= 5000
    )
    need(
        type(d.get("source_report_sha256")) is str
        and bool(SHA.fullmatch(d["source_report_sha256"]))
    )
    out = []
    for r in d["rows"]:
        need(type(r) is dict and procedure(r.get("law"), r.get("procedure_id")))
        need(r.get("official_live_status") == "UNVERIFIED")
        if r.get("lot_confirmed") is not False:
            continue
        url = urlsplit(r["official_url"])
        need(
            url.scheme == "https"
            and url.netloc == "zakupki.gov.ru"
            and not url.fragment
            and url.path.startswith("/epz/order/")
            and parse_qs(url.query) == {"regNumber": [r["procedure_id"]]}
        )
        need(
            type(r.get("source_revision")) is str
            and bool(SHA.fullmatch(r["source_revision"]))
        )
        out.append(
            OfficialObservation(
                r["law"],
                r["procedure_id"],
                d["source_report_sha256"],
                r["source_revision"],
                "ARCHIVED_ONLY",
                utc(d["observed_at_utc"]),
                deadline_utc=utc(r["deadline_utc"]) if r["deadline_utc"] else None,
            )
        )
    return tuple(out)


def _rows(pages):
    # Authenticated list reader requests include_archived and deal_id ascending.
    # Paging cannot prove a transactionally consistent snapshot.
    need(type(pages) in {tuple, list} and 0 < len(pages) <= 51)
    n, last, out = None, None, []
    for i, e in enumerate(pages):
        need(
            type(e) is dict
            and e.get("schema") == SCHEMA
            and e.get("operation") == "tender_list"
            and e.get("state") == "READBACK_PASS"
        )
        d = e.get("data")
        need(
            type(d) is dict
            and d.get("scope") == "OWNER_REGISTER_ONLY"
            and type(d.get("matched_count")) is int
            and 0 <= d["matched_count"] <= 5000
            and type(d.get("rows")) is list
            and len(d["rows"]) <= 100
            and "next_after_deal_id" in d
        )
        n = d["matched_count"] if n is None else n
        need(n == d["matched_count"])
        for row in d["rows"]:
            need(
                type(row) is dict
                and text(row.get("deal_id"))
                and (last is None or row["deal_id"] > last)
                and type(row.get("revision")) is int
                and row["revision"] >= 1
                and type(row.get("submitted")) is bool
                and type(row.get("archived")) is bool
                and row.get("source") == "OWNER_REPORTED"
                and row.get("owner_outcome")
                in {
                    "PENDING",
                    "WON",
                    "LOST",
                    "SECOND_PLACE",
                    "REJECTED",
                    "CANCELLED",
                    "WITHDRAWN",
                }
            )
            last = row["deal_id"]
            out.append(row)
        need(
            (i == len(pages) - 1 and d["next_after_deal_id"] is None)
            or (i < len(pages) - 1 and d["rows"] and d["next_after_deal_id"] == last)
        )
    need(len(out) == n)
    return out


def _numbers(row):
    i = row.get("identity")
    need(type(i) is dict)
    return {
        v
        for v in (i.get("native_id"), row.get("reported_procedure_id"))
        if procedure(row.get("law"), v)
    }


def _identity(row):
    i = row["identity"]
    numbers = {
        v
        for v in (i.get("native_id"), row.get("reported_procedure_id"))
        if v is not None
    }
    if len(numbers) != 1 or len(_numbers(row)) != 1:
        return None
    if (
        i.get("lot_confirmed") is not False
        or i.get("lot_id") is not None
        or row.get("reported_lot") is not None
    ):
        return None
    return row["law"], next(iter(numbers))


def _project(item, records, now):
    if not records:
        item["state"] = "CHECK_DEADLINE"
        return
    if any(r.lot_id is not None for r in records):
        # This queue supports procedure-level evidence only, never an identified lot.
        item["state"] = "IDENTITY_REVIEW"
        return
    fresh = [
        r
        for r in records
        if r.source_scope == "CURRENT_VERIFIED"
        and now - utc(r.observed_at) <= MAX_REPORT_AGE
    ]
    candidates = fresh or records
    # An archive never supplants a separately admitted current revision. If
    # archive and current entries claim contradictory IDs without a fresh
    # admission, leave source conflict visible instead of guessing supersession.
    revisions = {r.notice_revision for r in candidates}
    deadlines = {utc(r.deadline_utc) for r in candidates if r.deadline_utc is not None}
    results = {
        (r.stage, r.result_id, r.source_sha256)
        for r in candidates
        if r.result_id is not None
    }
    if len(revisions) > 1 or len(deadlines) > 1 or len(results) > 1:
        item["state"] = "SOURCE_CONFLICT"
        return
    # A single explicit result takes priority over notice-only evidence.
    selectable = [r for r in candidates if r.result_id is not None] or candidates
    r = max(selectable, key=lambda x: (utc(x.observed_at), x.source_sha256))
    deadline = next(iter(deadlines), None)
    item.update(
        source_scope=r.source_scope,
        current_verified=bool(fresh),
        notice_revision=r.notice_revision,
        source_sha256=r.source_sha256,
        official_stage=r.stage,
        official_result_id=r.result_id,
        deadline_utc=deadline.isoformat() if deadline else None,
    )
    if not fresh:
        item["state"] = "CHECK_CURRENT_REVISION"
    elif r.result_id is not None:
        item["state"] = "OFFICIAL_RESULT_REVIEW"
    elif deadline is None:
        item["state"] = "CHECK_DEADLINE"
    elif deadline <= now:
        item["state"] = "CHECK_OFFICIAL_RESULT"
    else:
        item["state"] = "MONITOR_BEFORE_DEADLINE"


def _detail_rows(readbacks):
    # Authenticated exact get responses are required for any source attachment:
    # tender_list summary omits reported_lot. No reconstruction from summary.
    need(type(readbacks) in {tuple, list} and len(readbacks) <= 5000)
    out, correlations = {}, set()
    for envelope in readbacks:
        need(
            type(envelope) is dict
            and envelope.get("schema") == SCHEMA
            and envelope.get("operation") == "tender_get"
            and envelope.get("state") == "READBACK_PASS"
            and text(envelope.get("correlation_id"))
            and envelope["correlation_id"] not in correlations
            and type(envelope.get("data")) is dict
        )
        row = envelope["data"].get("tender")
        need(
            type(row) is dict and text(row.get("deal_id")) and row["deal_id"] not in out
        )
        out[row["deal_id"]] = row
        correlations.add(envelope["correlation_id"])
    return out


def _detail_matches(summary, detail):
    return (
        type(detail) is dict
        and "reported_lot" in detail
        and detail["reported_lot"] is None
        and all(k in detail and detail[k] == v for k, v in summary.items())
        and _identity(detail) == _identity(summary)
    )


def build_result_watch(pages, observations, *, now, exact_readbacks=()):
    """Pending submitted -> review queue; other pending -> separate count.

    Does not change decisions, infer outcome from price, apply records, or
    imply complete/current official coverage. Lot binding and participant
    identity remain a separate task even after correct procedure mapping.
    Exact authenticated get with explicit null reported_lot must match the
    list summary at the same revision before any official source attachment.
    """
    now = utc(now)
    rows = _rows(pages)
    details = _detail_rows(exact_readbacks)
    need(type(observations) in {tuple, list} and len(observations) <= 10000)
    by_procedure = defaultdict(list)
    for obs in observations:
        validate(obs, now)
        by_procedure[(obs.law, obs.procedure_id)].append(obs)
    # Any matching procedure, even a different or conflicting lot/archived
    # record, prevents automatic identity selection for this narrow queue.
    multiplicity = Counter((r["law"], n) for r in rows for n in _numbers(r))
    queue, counts = [], Counter()
    for row in rows:
        if row["archived"]:
            counts["archived"] += 1
            continue
        if row["owner_outcome"] != "PENDING":
            counts["outcome_recorded"] += 1
            continue
        if not row["submitted"]:
            counts["pending_not_submitted"] += 1
            continue
        identity = _identity(row)
        counts["pending_submitted"] += 1
        item = {
            "deal_id": row["deal_id"],
            "registry_revision": row["revision"],
            "procedure_id": identity[1] if identity else None,
            "law": row.get("law"),
            "state": "IDENTITY_REVIEW",
            "deadline_utc": None,
            "source_scope": None,
            "current_verified": False,
            "notice_revision": None,
            "source_sha256": None,
            "official_result_id": None,
            "official_stage": None,
            "owner_participant_match": "NOT_ESTABLISHED",
        }
        if identity is not None and multiplicity[identity] == 1:
            records = by_procedure[identity]
            if not records or _detail_matches(row, details.get(row["deal_id"])):
                _project(item, records, now)
        queue.append(item)
    rank = {
        "OFFICIAL_RESULT_REVIEW": 0,
        "CHECK_CURRENT_REVISION": 1,
        "CHECK_OFFICIAL_RESULT": 2,
        "IDENTITY_REVIEW": 3,
        "SOURCE_CONFLICT": 3,
        "CHECK_DEADLINE": 4,
        "MONITOR_BEFORE_DEADLINE": 5,
    }
    queue.sort(
        key=lambda r: (
            rank[r["state"]],
            r["deadline_utc"] is None,
            r["deadline_utc"] or "",
            r["deal_id"],
        )
    )
    return {
        "scope": "OWNER_RESULT_REVIEW_ONLY",
        "rows": queue,
        "counts": {
            k: counts[k]
            for k in (
                "archived",
                "outcome_recorded",
                "pending_not_submitted",
                "pending_submitted",
            )
        },
        "snapshot_consistency": "PAGINATED_READBACK_NOT_ATOMIC",
        "official_market_absence_proven": False,
        "as_of_utc": now.isoformat(),
    }
