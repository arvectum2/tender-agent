"""Source-bound read-only commercial watch: verified GEH delta + dated SIBUR public snapshot.

No network, database, subprocess, connector credentials, or local writes.
A public-list observation is NOT proof of live eligibility, current stage or award.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

MOSCOW = timezone(timedelta(hours=3))
SHA = re.compile(r"^[0-9a-f]{64}$")
SOURCE_HOSTS = {"etpgpb.ru", "www.sibur.ru", "sibur.ru"}
MONTHS_RU = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4,
    "мая": 5, "июня": 6, "июля": 7, "августа": 8,
    "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
}
# Narrow, business-relevant evidence, NOT LLM judgement of eligibility.
MATCHES = (
    ("АСУ ТП / автоматизация", 100, re.compile(
        r"асу\s*тп|асутп|автоматизац|систем[аы] управления производством|диспетчер", re.IGNORECASE)),
    ("ПНР / электромонтаж", 95, re.compile(
        r"пусконалад|\bпнр\b|\bппнр\b|электромонтаж", re.IGNORECASE)),
    ("Электротехника / приводы", 90, re.compile(
        r"электродвигател|электропривод|электрооборудован|электротехнич|"
        r"трансформатор|релейн|рза\b|частотн|тиристор|"
        r"\bктп\b|коммутац", re.IGNORECASE)),
    ("КИПиА / измерение", 87, re.compile(
        r"\bкип\b|кипи[а-я]?|расходомер|датчик|сенсор|"
        r"метролог|анализатор|вибропреобразоват", re.IGNORECASE)),
    ("Инженерные работы", 68, re.compile(
        r"проектно.изыскательск|проектирован|техническ[а-я ]*перевооруж|"
        r"модернизац", re.IGNORECASE)),
)
MAX_INPUT_BYTES = 5_000_000
MAX_PAGE_BYTES = 4_000_000
MAX_FRESH_SNAPSHOT_AGE = timedelta(hours=36)


class EvidenceRejected(ValueError):
    """Cannot safely turn unverified snapshots into business recommendations."""


def _read_json(path: Path, *, max_bytes: int = MAX_INPUT_BYTES):
    if not path.is_file() or path.stat().st_size > max_bytes:
        raise EvidenceRejected(f"missing or oversized evidence: {path.name}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise EvidenceRejected(f"invalid evidence JSON: {path.name}") from exc


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(131072), b""):
            h.update(block)
    return h.hexdigest()


def _verified_sha(value: str) -> bool:
    return isinstance(value, str) and SHA.fullmatch(value) is not None


def _first_party_url(raw: str, *, provider: str) -> str:
    if not isinstance(raw, str):
        raise EvidenceRejected("missing first-party source URL")
    u = urlsplit(raw)
    required = {"geh": "etpgpb.ru", "sibur": "www.sibur.ru"}[provider]
    if (u.scheme != "https" or u.hostname != required or u.username or u.password
            or u.port is not None or not u.path.startswith(
                "/procedures/" if provider == "geh" else "/ru/procurement/buy/"
            )):
        raise EvidenceRejected("non-first-party or non-procurement URL")
    return raw


def _time(raw: str) -> datetime:
    if not isinstance(raw, str):
        raise EvidenceRejected("missing timestamp")
    try:
        value = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise EvidenceRejected("invalid timestamp") from exc
    if value.tzinfo is None:
        raise EvidenceRejected("timestamp missing timezone")
    return value.astimezone(UTC)


def _geh_deadline(raw: str) -> datetime:
    if not isinstance(raw, str):
        raise EvidenceRejected("GEH deadline missing")
    match = re.fullmatch(r"(\d{1,2}) (\S+) (\d{4}), (\d{2}):(\d{2}) Z", raw.strip())
    if not match:
        raise EvidenceRejected("GEH deadline format unverified")
    day, month, year, hour, minute = match.groups()
    if month not in MONTHS_RU:
        raise EvidenceRejected("GEH month not recognized")
    try:
        return datetime(
            int(year), MONTHS_RU[month], int(day), int(hour), int(minute), tzinfo=UTC
        )
    except ValueError as exc:
        raise EvidenceRejected("GEH deadline invalid") from exc


def _sibur_deadline(raw: str) -> datetime:
    try:
        return datetime.strptime(raw, "%Y-%m-%d %H:%M").replace(tzinfo=MOSCOW).astimezone(UTC)
    except (ValueError, TypeError) as exc:
        raise EvidenceRejected("SIBUR deadline unverified") from exc


def _classify(title: str, category: str) -> tuple[str, int] | None:
    if not isinstance(title, str) or len(title) > 1000:
        raise EvidenceRejected("invalid procurement title")
    # A broad taxonomy ("automation/metrology/KIP") must not turn a generic
    # "spare parts" title into a supposedly high-confidence ASU TP opportunity.
    in_title = [(name, score) for name, score, pattern in MATCHES
                if pattern.search(title)]
    if in_title:
        return max(in_title, key=lambda x: x[1])
    in_category = [(f"Только категория: {name}", min(score - 30, 65))
                   for name, score, pattern in MATCHES
                   if isinstance(category, str) and pattern.search(category)]
    return max(in_category, key=lambda x: x[1]) if in_category else None


def _item(
    source: str, row: dict, deadline: datetime, observed: datetime,
    as_of: datetime, *, is_new: bool, freshness: str, category: str,
    evidence_status: str | None = None,
) -> dict | None:
    if deadline <= as_of:
        return None
    title = row.get("title")
    fit = _classify(title, category)
    if fit is None:
        return None
    if not isinstance(row.get("external_id"), str) or not row["external_id"]:
        raise EvidenceRejected("missing source identity")
    if not _verified_sha(row.get("source_sha256")):
        raise EvidenceRejected("missing original page SHA")
    url = _first_party_url(row.get("detail_url") if source == "GEH" else row.get("source_url"),
                           provider="geh" if source == "GEH" else "sibur")
    if observed > as_of + timedelta(minutes=5):
        raise EvidenceRejected("snapshot observation in the future")
    kind = ("MARKET_RESEARCH_ONLY" if row["external_id"].startswith("price_request:")
            else "PUBLIC_LIST_CARD_RECHECK" if source == "GEH"
            else "STALE_SIBUR_SNAPSHOT_RECHECK")
    if evidence_status is not None:
        kind = evidence_status
    hours = (deadline - as_of).total_seconds() / 3600
    score = min(100, fit[1] + (7 if hours <= 48 else 0) + (3 if is_new else 0))
    # A price inquiry is market research, never a directly biddable tender.
    if kind == "MARKET_RESEARCH_ONLY":
        score = min(score, 74)
    return {
        "source": source,
        "external_id": row["external_id"],
        "title": title,
        "buyer_as_published": row.get("customers_raw") if source == "GEH" else None,
        "organizer_as_published": (
            row.get("organizer_raw") if source == "GEH" else row.get("organizer")
        ),
        "price_as_published": row.get("price_raw") if source == "GEH" else None,
        "procurement_number_as_published": row.get("number_raw") if source == "GEH" else None,
        "deadline_msk": deadline.astimezone(MOSCOW).strftime("%d.%m.%Y %H:%M"),
        "topic": fit[0],
        "priority_score": score,
        "deadline_utc": deadline.isoformat(),
        "observed_at_utc": observed.isoformat(),
        "first_party_source_url": url,
        "source_sha256": row["source_sha256"],
        "novelty": "new_verified_ingest" if is_new else "previous_observation",
        "evidence_status": kind,
        "freshness": freshness,
        "next_action": (
            "Проверить предмет, требования и статус в карточке запроса цен; не считать тендером"
            if kind == "MARKET_RESEARCH_ONLY" else
            "Повторно проверить текущий статус и срок в официальном источнике; не утверждать право участия"
        ),
    }


def _geh(snapshot: Path, as_of: datetime, *, recovery_admission=None) -> tuple[list[dict], dict]:
    from scripts.research.geh_recovery_admission import checked, resolve
    state_path, recovery = resolve(snapshot, recovery_admission)
    capture = _read_json(snapshot / "capture-status.json")
    state = _read_json(state_path) if recovery is None else checked(state_path,recovery["recovery_state_sha256"])[0]
    if recovery is not None and _time(recovery["recovery_completed_at_utc"]) > as_of + timedelta(minutes=5):
        raise EvidenceRejected("GEH recovery receipt is future-dated")
    receipts = _read_json(snapshot / "gpb-geh-section-receipts.json")
    plan_path = snapshot / "verified-active-plan.json"
    plan = _read_json(plan_path)
    new_path = state_path.parent / "new-only.json"
    if not isinstance(receipts, list) or not isinstance(plan, list):
        raise EvidenceRejected("invalid GEH source structure")
    # A successful zero-new cycle is idempotent and does not emit new-only.json.
    verified_new = state.get("stage") == "verified"
    no_new = state.get("stage") == "no_new" and state.get("new") == 0
    if not verified_new and not no_new:
        raise EvidenceRejected("GEH ingest has no verified or zero-new final state")
    if verified_new:
        new_payload = _read_json(new_path)
        if not isinstance(new_payload, dict) or not isinstance(new_payload.get("accepted"), list):
            raise EvidenceRejected("invalid GEH new-only source structure")
        newly = new_payload["accepted"]
        if (not _verified_sha(state.get("source_input_sha256"))
                or _sha(new_path) != state["source_input_sha256"]):
            raise EvidenceRejected("GEH immutable new-only payload SHA mismatch")
    else:
        if new_path.exists():
            raise EvidenceRejected("zero-new GEH cycle has unexpected new-only payload")
        newly = []
    n = capture.get("expected_pages")
    if (capture.get("complete") is not True or not isinstance(n, int) or not 1 <= n <= 25
            or capture.get("verified_pages") != n or len(receipts) != n):
        raise EvidenceRejected("GEH source pagination incomplete")
    pages = set()
    source_hashes = set()
    for receipt in receipts:
        if not isinstance(receipt, dict):
            raise EvidenceRejected("invalid GEH page receipt")
        page = receipt.get("current_page")
        name = receipt.get("name")
        expected_sha = receipt.get("sha256")
        if (not isinstance(page, int) or page in pages or page not in range(1, n + 1)
                or receipt.get("advertised_last_page") != n or
                name != f"geh_active_p{page}" or not _verified_sha(expected_sha)):
            raise EvidenceRejected("invalid GEH receipt identity")
        html_path = snapshot / f"{name}.html"
        if (not html_path.is_file() or html_path.stat().st_size > MAX_PAGE_BYTES
                or _sha(html_path) != expected_sha):
            raise EvidenceRejected("GEH original HTML hash mismatch")
        pages.add(page)
        source_hashes.add(expected_sha)
    if len(pages) != n:
        raise EvidenceRejected("GEH page receipt missing")
    if (state.get("status") != "completed" or
            state.get("inflight", False) is not False or
            state.get("old_rows_unchanged") is not True or
            state.get("replay_inserted") != 0 or
            not _verified_sha(state.get("plan_sha256")) or
            _sha(plan_path) != state["plan_sha256"]):
        raise EvidenceRejected("GEH immutable ingest/replay proof invalid")
    if (not isinstance(state.get("new"), int) or state["new"] < 0
            or len(newly) != state["new"] or
            state.get("inserted") != state["new"] or
            not isinstance(state.get("before"), int) or
            state.get("valid") != len(plan)):
        raise EvidenceRejected("GEH inserted-count or immutable-history mismatch")
    if verified_new:
        if state.get("after") != state["before"] + state["new"]:
            raise EvidenceRejected("GEH verified count delta mismatch")
    elif state.get("after", state["before"]) != state["before"]:
        raise EvidenceRejected("GEH no-new cycle unexpectedly changes count")
    originals = {}
    for entry in plan:
        if not isinstance(entry, dict) or not isinstance(entry.get("observation"), dict):
            raise EvidenceRejected("GEH plan row invalid")
        row = entry["observation"]
        if (row.get("source") != "etp_gpb" or
                row.get("verification") != "PUBLIC_LIST_OBSERVATION_ONLY" or
                row.get("source_sha256") not in source_hashes):
            raise EvidenceRejected("unverifiable GEH source row")
        rid = row.get("external_id")
        if rid in originals or not isinstance(rid, str) or not rid.startswith(("etp:", "price_request:")):
            raise EvidenceRejected("GEH duplicate or unknown identity")
        observed = _time(entry["observed_at"])
        if (observed > as_of + timedelta(minutes=5)
                or as_of - observed > MAX_FRESH_SNAPSHOT_AGE):
            raise EvidenceRejected("GEH public source capture is stale or future-dated")
        originals[rid] = entry
    found = set()
    for entry in newly:
        if not isinstance(entry, dict) or not isinstance(entry.get("observation"), dict):
            raise EvidenceRejected("GEH newly imported row invalid")
        rid = entry["observation"].get("external_id")
        if rid in found or rid not in originals or entry != originals[rid]:
            raise EvidenceRejected("GEH newly inserted source cannot be matched to plan")
        found.add(rid)

    # The 40 new identities are not the *only* commercial opportunities:
    # include already-known records still appearing in the latest 18-page
    # complete, hash-verified public list; label novelty accurately.
    candidates = []
    for entry in plan:
        row = entry["observation"]
        observed = _time(entry["observed_at"])
        candidate = _item(
            "GEH", row, _geh_deadline(row.get("deadline_raw")), observed, as_of,
            is_new=row["external_id"] in found,
            freshness="same_day" if as_of - observed <= timedelta(days=1) else "old_snapshot",
            category="",
        )
        if candidate is not None:
            candidates.append(candidate)
    newly_relevant = sum(c["novelty"] == "new_verified_ingest" for c in candidates)
    return candidates, {"pages": n, "captured": len(plan) + state.get("review", 0),
                        "accepted": len(plan), "review": state.get("review"),
                        "actually_inserted": len(newly),
                        "matching_unexpired": len(candidates),
                        "new_relevant": newly_relevant,
                        "already_known_relevant": len(candidates) - newly_relevant,
                        "capture_status": "verified_hash_and_database_replay" if recovery is None else "verified_hash_and_recovered_database_replay",
                        **(recovery or {})}


def _sibur(watch: Path, as_of: datetime) -> tuple[list[dict], dict]:
    data = _read_json(watch)
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        raise EvidenceRejected("SIBUR watch structure invalid")
    if not _verified_sha(data.get("snapshot_receipts_sha256")):
        raise EvidenceRejected("SIBUR snapshot receipts SHA missing")
    observed = _time(data.get("as_of"))
    if observed > as_of + timedelta(minutes=5):
        raise EvidenceRejected("future SIBUR observation")
    stale = as_of - observed > timedelta(hours=48)
    seen = set()
    candidates = []
    expired = 0
    for entry in data["rows"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("observation"), dict):
            raise EvidenceRejected("SIBUR watch row malformed")
        row = entry["observation"]
        rid = row.get("external_id")
        if not isinstance(rid, str) or not rid or rid in seen or rid != entry.get("procedure_id"):
            raise EvidenceRejected("SIBUR duplicate or unstable identity")
        seen.add(rid)
        if (row.get("verification") != "PUBLIC_SNAPSHOT_ONLY"
                or row.get("source") != "sibur_public"):
            raise EvidenceRejected("SIBUR status unsupported by source")
        deadline = _sibur_deadline(entry.get("deadline_msk"))
        if deadline <= as_of:
            expired += 1
        item = _item(
            "SIBUR", row, deadline, observed, as_of, is_new=False,
            freshness="older_than_48h_requires_refresh" if stale else "recent_public_snapshot_only",
            category=row.get("category") or "",
        )
        if item is not None:
            item["commercial_kind_from_prior_review"] = entry.get("commercial_kind")
            item["previous_priority"] = entry.get("priority")
            candidates.append(item)
    return candidates, {"snapshot_at_utc": observed.isoformat(), "source_rows": len(seen),
                        "expired_observed_deadlines": expired,
                        "freshness": "stale" if stale else "recent",
                        "unexpired_relevant_requires_live_recheck": len(candidates)}




def _sibur_current(
    snapshot: Path, as_of: datetime, older_watch: Path,
) -> tuple[list[dict], dict]:
    """Verify every preserved public page and rank current LIST observations.

    This snapshot is non-atomic; absence is not a closure/award fact and
    PUBLIC_LIST status is not a credentialed SAP SRM participation guarantee.
    """
    receipt = _read_json(snapshot / "receipts.json")
    normalized = _read_json(snapshot / "normalized.json")
    if not isinstance(receipt, dict) or not isinstance(normalized, list):
        raise EvidenceRejected("SIBUR fresh source shape invalid")
    count = receipt.get("announced_pages")
    if (receipt.get("source") != "sibur_public"
            or receipt.get("verification") not in (
                "PUBLIC_LIST_SNAPSHOT_NONATOMIC_RESUMED",
                "PUBLIC_LIST_SNAPSHOT_NOT_HISTORICAL_COVERAGE",
            ) or not isinstance(count, int) or not 1 <= count <= 40
            or receipt.get("validated_pages") != count
            or receipt.get("advertised_pages_traversed") is not True
            or receipt.get("page_count_stable") is not True
            or receipt.get("errors") != []
            or not isinstance(receipt.get("pages"), list)
            or len(receipt["pages"]) != count):
        raise EvidenceRejected("SIBUR fresh public capture incomplete or unsafe")
    hashes = {}
    for page in receipt["pages"]:
        if not isinstance(page, dict):
            raise EvidenceRejected("SIBUR page receipt invalid")
        number = page.get("page")
        fingerprint = page.get("sha256")
        if (not isinstance(number, int) or number not in range(1, count + 1)
                or number in hashes or page.get("last_page") != count
                or not _verified_sha(fingerprint)
                or not isinstance(page.get("rows"), int)):
            raise EvidenceRejected("SIBUR pagination or SHA receipt mismatch")
        original = snapshot / f"page-{number:03d}.json"
        if (not original.is_file() or original.stat().st_size > MAX_PAGE_BYTES
                or original.stat().st_size != page.get("bytes")
                or _sha(original) != fingerprint):
            raise EvidenceRejected("SIBUR original public page changed")
        hashes[number] = (fingerprint, _time(page["observed_at"]), page["rows"])
    if set(hashes) != set(range(1, count + 1)):
        raise EvidenceRejected("SIBUR captured page range incomplete")
    if any(
        observed > as_of + timedelta(minutes=5)
        or as_of - observed > MAX_FRESH_SNAPSHOT_AGE
        for _, observed, _ in hashes.values()
    ):
        raise EvidenceRejected("SIBUR current public capture is stale or future-dated")

    previous = _read_json(older_watch)
    if not isinstance(previous, dict) or not isinstance(previous.get("rows"), list):
        raise EvidenceRejected("SIBUR previous curated comparison invalid")
    previous_by_id = {}
    for old in previous["rows"]:
        if not isinstance(old, dict) or not isinstance(old.get("procedure_id"), str):
            raise EvidenceRejected("SIBUR previous identity invalid")
        if old["procedure_id"] in previous_by_id:
            raise EvidenceRejected("SIBUR previous watch has duplicate IDs")
        previous_by_id[old["procedure_id"]] = old
    as_of_old = _time(previous.get("as_of"))
    if as_of_old > max(time for _, time, _ in hashes.values()):
        raise EvidenceRejected("SIBUR comparison older watch is newer than capture")

    seen = set()
    candidates = []
    changed_deadlines = []
    excluded_ambiguous = 0
    excluded_nonaccepting = 0
    date_only_review = 0
    parsed_rows = 0
    ids_in_public_list = set()
    for identity in normalized:
        if not isinstance(identity, dict):
            raise EvidenceRejected("SIBUR normalized identity malformed")
        rid = identity.get("external_id")
        observations = identity.get("observations")
        if (not isinstance(rid, str) or not rid or rid in seen
                or not isinstance(observations, list) or not observations):
            raise EvidenceRejected("SIBUR normalized source has duplicate or empty IDs")
        seen.add(rid)
        if len(observations) != 1:
            excluded_ambiguous += 1
        for row in observations:
            if not isinstance(row, dict) or row.get("external_id") != rid:
                raise EvidenceRejected("SIBUR row/source identity diverged")
            if (row.get("source") != "sibur_public"
                    or row.get("verification") != "PUBLIC_SNAPSHOT_ONLY"):
                raise EvidenceRejected("SIBUR public observation marker missing")
            url = _first_party_url(row.get("source_url"), provider="sibur")
            qs = parse_qs(urlsplit(url).query)
            page_string = qs.get("PAGEN_1", [None])[0]
            if not isinstance(page_string, str) or not page_string.isdigit():
                raise EvidenceRejected("SIBUR observation page not bound")
            page_number = int(page_string)
            if page_number not in hashes or row.get("source_sha256") != hashes[page_number][0]:
                raise EvidenceRejected("SIBUR row original page hash mismatch")
            parsed_rows += 1
        if len(observations) != 1:
            continue
        row = observations[0]
        ids_in_public_list.add(rid)
        if row.get("status_raw") != "Прием предложений":
            excluded_nonaccepting += 1
            continue
        raw_deadline = row.get("deadline_raw")
        if not isinstance(raw_deadline, str):
            raise EvidenceRejected("SIBUR deadline field absent")
        date_only = False
        try:
            deadline = datetime.strptime(raw_deadline, "%d.%m.%Y %H:%M:%S").replace(
                tzinfo=MOSCOW
            ).astimezone(UTC)
        except ValueError:
            try:
                deadline = datetime.strptime(raw_deadline, "%d.%m.%Y").replace(
                    tzinfo=MOSCOW
                ).astimezone(UTC)
                date_only = True
            except ValueError as exc:
                raise EvidenceRejected("SIBUR public deadline cannot be verified") from exc
        if date_only:
            date_only_review += 1
        if rid in previous_by_id:
            old_deadline = _sibur_deadline(previous_by_id[rid].get("deadline_msk"))
            if not date_only and old_deadline != deadline:
                changed_deadlines.append({
                    "external_id": rid,
                    "prior_deadline_utc": old_deadline.isoformat(),
                    "new_public_deadline_utc": deadline.isoformat(),
                    "source_url": row["source_url"],
                })
        url_page = int(parse_qs(urlsplit(row["source_url"]).query)["PAGEN_1"][0])
        observed = hashes[url_page][1]
        item = _item(
            "SIBUR", row, deadline, observed, as_of, is_new=False,
            freshness="current_nonatomic_public_list_not_srm",
            category=row.get("category") or "",
            evidence_status=(
                "CURRENT_SIBUR_PUBLIC_DATE_ONLY_RECHECK" if date_only
                else "CURRENT_SIBUR_PUBLIC_LIST_CARD_RECHECK"
            ),
        )
        if item is not None:
            item["novelty"] = "observed_in_latest_public_capture"
            item["previous_curated_watch"] = rid in previous_by_id
            item["deadline_as_published"] = raw_deadline
            item["deadline_precision"] = "date_only" if date_only else "exact_time"
            if date_only:
                item["deadline_msk"] = None
                item["deadline_utc"] = None
                item["priority_score"] = min(item["priority_score"], 74)
                item["next_action"] = (
                    "Дата без времени; уточнить точный срок и действующий статус в SAP SRM"
                )
            candidates.append(item)
    if (parsed_rows != receipt.get("raw_rows")
            or len(seen) != receipt.get("unique_ids")
            or excluded_ambiguous != receipt.get("repeated_ids")
            or sum(rows for _, _, rows in hashes.values()) != parsed_rows):
        raise EvidenceRejected("SIBUR original row count disagrees with verified capture")
    latest_observed = max(time for _, time, _ in hashes.values())
    return candidates, {
        "snapshot_at_utc": latest_observed.isoformat(),
        "pages_sha_verified": count,
        "public_source_ids": len(seen),
        "non_atomic": True,
        "latest_stage_public_list_only": True,
        "unexpired_relevant": len(candidates),
        "review_due_date_only": date_only_review,
        "excluded_ambiguous_source_id": excluded_ambiguous,
        "excluded_cancelled_or_nonaccepting": excluded_nonaccepting,
        "prior_curated_ids_seen_now": len(ids_in_public_list.intersection(previous_by_id)),
        "old_curated_ids_not_seen_no_closure_claim": (
            len(previous_by_id) - len(ids_in_public_list.intersection(previous_by_id))
        ),
        "changed_deadlines_from_older_curated_watch": sorted(
            changed_deadlines, key=lambda row: row["external_id"]
        ),
    }


def compile_watch(geh_snapshot: Path, sibur_watch: Path, as_of: datetime,
                  *, limit_per_source: int = 10,
                  sibur_current_capture: Path | None = None, geh_recovery_admission=None) -> dict:
    if as_of.tzinfo is None or not 1 <= limit_per_source <= 30:
        raise EvidenceRejected("invalid observation cutoff or report size")
    as_of = as_of.astimezone(UTC)
    geh, geh_summary = _geh(geh_snapshot, as_of, recovery_admission=geh_recovery_admission)
    if sibur_current_capture is None:
        sibur, sibur_summary = _sibur(sibur_watch, as_of)
    else:
        sibur, sibur_summary = _sibur_current(sibur_current_capture, as_of, sibur_watch)
    order = lambda c: (-c["priority_score"],
                       c["deadline_utc"] or "9999-12-31T00:00:00+00:00",
                       c["external_id"])
    geh_selected = sorted(geh, key=order)[:limit_per_source]
    # New verified observations must not disappear simply because their
    # technical category is less specific than older high-score procedures.
    for fresh in sorted((x for x in geh if x["novelty"] == "new_verified_ingest"),
                        key=order)[:limit_per_source]:
        if fresh in geh_selected:
            continue
        replaceable = next(
            (i for i in range(len(geh_selected) - 1, -1, -1)
             if geh_selected[i]["novelty"] != "new_verified_ingest"), None
        )
        if replaceable is not None:
            geh_selected[replaceable] = fresh
    geh_selected = sorted(geh_selected, key=order)
    return {
        "schema": "arvectum_commercial_watch_v1",
        "generated_for_utc": as_of.isoformat(),
        "scope": "read_only_first_party_observations_not_live_eligibility",
        "production_database_modified": False,
        "submissions_sent": False,
        "sibur": {"summary": sibur_summary, "candidates": sorted(sibur, key=order)[:limit_per_source]},
        "geh": {"summary": geh_summary, "candidates": geh_selected},
    }


def render_markdown(data: dict) -> str:
    lines = [
        "# Коммерческая подборка Arvectum: СИБУР и ГЭХ",
        (f"Срез: {data['generated_for_utc']} (UTC). Публичные source-bound наблюдения; "
         "**доступ к участию, выигрыш и текущая стадия в закрытой SAP SRM не подтверждены**. "
         "Баллы обозначают только совпадение предмета закупки, а не вероятность победы."),
        "",
    ]
    for source in ("geh", "sibur"):
        part = data[source]
        summary = part["summary"]
        lines += [
            f"## {'ГЭХ / ЭТП ГПБ' if source == 'geh' else 'СИБУР'}",
            "Проверка источника: " + ", ".join(
                f"{k}={v}" for k, v in summary.items()
                if isinstance(v, (str, int, float, bool, type(None)))
            ),
            "",
        ]
        if source == "sibur":
            changes = summary.get("changed_deadlines_from_older_curated_watch", [])
            if changes:
                lines.append("**Изменения сроков относительно предыдущей подборки:**")
                for change in changes:
                    lines.append(
                        f"- №{change['external_id']}: {change['prior_deadline_utc']} → "
                        f"{change['new_public_deadline_utc']} UTC; "
                        f"[первоисточник]({change['source_url']})"
                    )
                lines.append("")
        for i, c in enumerate(part["candidates"], 1):
            title = c["title"].replace("\n", " ").replace("]", r"\]")
            buyer = (c["buyer_as_published"] or "не установлен").replace("\n", " ")
            organizer = (c["organizer_as_published"] or "не установлен").replace("\n", " ")
            deadline = c["deadline_msk"] or (
                str(c.get("deadline_as_published", "время неизвестно"))
                + " (дата без точного времени)"
            )
            amount = c.get("price_as_published") or "не опубликована в проверенном наблюдении"
            lines.extend([
                f"{i}. **[{title}]({c['first_party_source_url']})** — {c['external_id']}",
                (f"   Заказчик: {buyer}; организатор: {organizer}. "
                 f"Направление: {c['topic']}. Дедлайн по публикации: {deadline} МСК. "
                 f"Цена: {amount}. Приоритет по предмету: {c['priority_score']}/100."),
                (f"   Доказательства: {c['novelty']}, {c['freshness']}, "
                 f"{c['evidence_status']}; SHA источника: "
                 f"{c['source_sha256'][:12]}…. Действие: {c['next_action']}"),
            ])
        if not part["candidates"]:
            lines.append("Нет подтверждённых по этому срезу релевантных процедур с будущим дедлайном.")
        lines.append("")
    lines.append(
        "**Ограничение:** открытый публичный список не подтверждает допуск, "
        "содержание закрытой карточки или правовой статус. Снимки страниц неатомарны: "
        "пропажа ID не доказывает закрытие. Запрос цен — не тендер; старые сроки исключены."
    )
    return "\n".join(lines)

def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--geh-snapshot", type=Path, required=True)
    p.add_argument("--sibur-watch", type=Path, required=True)
    p.add_argument("--sibur-current-capture", type=Path,
                   help="Optional complete SHA-verified current public SIBUR page capture")
    p.add_argument("--as-of", default=datetime.now(UTC).isoformat())
    p.add_argument("--limit-per-source", type=int, default=10)
    p.add_argument("--format", choices=("markdown", "json"), default="markdown")
    args = p.parse_args()
    try:
        value = compile_watch(
            args.geh_snapshot, args.sibur_watch, _time(args.as_of),
            limit_per_source=args.limit_per_source,
            sibur_current_capture=args.sibur_current_capture,
        )
    except EvidenceRejected as exc:
        p.exit(2, f"Evidence rejected: {exc}\n")
    if args.format == "json":
        print(json.dumps(value, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(value))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
