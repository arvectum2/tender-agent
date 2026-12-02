from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from threading import Lock
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from src.modules.daily_tender_run.eis_detail_deadline import (
    verify_official_eis_deadline,
)
from src.modules.daily_tender_run.error_codes import (
    PreparationNotReady,
    public_discovery_error_summary,
    public_failure_code,
    public_post_decision_state,
)
from src.modules.daily_tender_run.error_codes import (
    safe_processing_error as _safe_processing_error,
)
from src.modules.daily_tender_run.fresh_priority import fresh_preparation_priority
from src.modules.daily_tender_run.manager_synthesis import (
    ManagerSynthesis,
    synthesize_manager_brief,
)
from src.modules.daily_tender_run.models import DailyTenderRun, DailyTenderRunItem
from src.modules.daily_tender_run.post_go import advance_post_decision_items
from src.modules.daily_tender_run.profiles import load_daily_tender_profile
from src.modules.daily_tender_run.schemas import (
    DailyTenderProfile,
    DailyTenderRunItemResponse,
    DailyTenderRunResponse,
    StartDailyTenderRunRequest,
)
from src.modules.tender_intake.schemas import CreateTenderIntakeRequest
from src.modules.tender_intake.service import create_tender_intake
from src.modules.tender_operator_agent_demo.procurement_discovery import (
    search_public_44fz,
)
from src.shared.db.base import utcnow
from src.shared.enums import DirectionType, InitialSourceType, TenderSourceType
from src.shared.errors import ConflictError, NotFoundError, ValidationError
from src.tender_research.pipeline import TenderResearchPipeline
from src.tender_research.rag.analysis_service import analyze_tender
from src.tender_research.rag.prepare_service import prepare_tender_for_analysis

_TERMINAL_REUSE_STATUSES = {"MANAGER_READY", "SCREENED_OUT", "DUPLICATE"}
_PROCESSABLE_STATUSES = {"SHORTLISTED", "PROCESSING"}
_MOSCOW = ZoneInfo("Europe/Moscow")
# Public EIS list cards can supply only the calendar date, not the exact
# application cutoff clock time. Never synthesize 00:00 MSK from such text.
_DATE_ONLY_DEADLINE_RE = re.compile(r"(?:\d{2}\.\d{2}\.\d{4}|\d{4}-\d{2}-\d{2})")
_LOCAL_RUN_LOCK = Lock()
_LOCAL_RUNNING: set[str] = set()


@contextmanager
def _run_execution_guard(session: Session, run_id: str) -> Iterator[None]:
    """Session-level PostgreSQL lock survives intermediate stage commits.

    SQLite is supported for isolated single-process development only.
    """
    bind = session.get_bind()
    if bind.dialect.name == "postgresql":
        engine = bind.engine if isinstance(bind, Connection) else bind
        key = int.from_bytes(hashlib.sha256(("daily-tender-run:" + run_id).encode()).digest()[:8], "big", signed=True)
        with engine.connect() as lock_conn:
            acquired = lock_conn.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": key})
            lock_conn.commit()
            if not acquired:
                raise ConflictError("Daily Tender Run is already executing")
            try:
                yield
            finally:
                try:
                    lock_conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
                    lock_conn.commit()
                except BaseException:
                    lock_conn.invalidate()
                    raise
        return
    if bind.dialect.name != "sqlite":
        raise RuntimeError("Unsupported Daily Tender Run locking backend")
    with _LOCAL_RUN_LOCK:
        if run_id in _LOCAL_RUNNING:
            raise ConflictError("Daily Tender Run is already executing")
        _LOCAL_RUNNING.add(run_id)
    try:
        yield
    finally:
        with _LOCAL_RUN_LOCK:
            _LOCAL_RUNNING.discard(run_id)


def _new_run_id() -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"DTR-{stamp}-{uuid4().hex[:8]}"


def _registry_number(card: dict[str, Any]) -> str:
    for key in (
        "reestr_number",
        "registry_number",
        "notice_number",
        "procurement_number",
        "procurement_id",
    ):
        value = str(card.get(key) or "").strip()
        if value:
            return value
    return ""


def _number(value: Any) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_deadline(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    if _DATE_ONLY_DEADLINE_RE.fullmatch(text):
        # Unknown clock time, NOT midnight. Downstream management and
        # notification contracts already accept deadline_at=None.
        return None
    candidates = (
        "%d.%m.%Y %H:%M",
        "%d.%m.%Y %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
    )
    for fmt in candidates:
        try:
            parsed = datetime.strptime(text, fmt).replace(tzinfo=_MOSCOW)
        except ValueError:
            continue
        return parsed.astimezone(UTC)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_MOSCOW)
    return parsed.astimezone(UTC)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _fingerprint(card: dict[str, Any]) -> str:
    stable = {
        "registry_number": _registry_number(card),
        "title": card.get("title"),
        "customer_name": card.get("customer_name"),
        "initial_price": card.get("initial_price"),
        "deadline": card.get("deadline"),
        "status": card.get("status"),
        "source_url": card.get("source_url"),
        "publication_date": card.get("publication_date"),
    }
    return hashlib.sha256(
        json.dumps(stable, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def _screen_card(
    profile: DailyTenderProfile,
    card: dict[str, Any],
    *,
    now: datetime | None = None,
) -> tuple[str, float, list[str]]:
    now = now or datetime.now(UTC)
    title = str(card.get("title") or "").strip()
    title_text = title.casefold()
    reasons: list[str] = []
    score = 0.0

    status = str(card.get("status") or "").casefold()
    if "отмен" in status:
        return "OUT", 0.0, ["procurement_cancelled"]

    deadline = _parse_deadline(card.get("deadline"))
    if deadline is not None and deadline <= now:
        return "OUT", 0.0, ["application_deadline_expired"]

    excluded = [
        keyword for keyword in profile.exclude_keywords if keyword.casefold() in title_text
    ]
    if excluded:
        return "OUT", 0.0, [f"excluded_keyword:{keyword}" for keyword in excluded]

    matches = [
        keyword for keyword in profile.include_keywords if keyword.casefold() in title_text
    ]
    custom_matches = [
        keyword
        for keyword in profile.custom_work_keywords
        if keyword.casefold() in title_text
    ]
    strong_custom_matches = [
        keyword
        for keyword in profile.strong_custom_work_keywords
        if keyword.casefold() in title_text
    ]
    license_supply_matches = [
        keyword
        for keyword in profile.license_supply_keywords
        if keyword.casefold() in title_text
    ]
    support_matches = [
        keyword
        for keyword in profile.support_only_keywords
        if keyword.casefold() in title_text
    ]
    security_matches = [
        keyword
        for keyword in profile.security_infra_keywords
        if keyword.casefold() in title_text
    ]

    remote_support_candidate = bool(support_matches and any(
        keyword.casefold() in title_text
        for keyword in profile.remote_support_subject_keywords
    ))

    score += min(len(matches), 6) * 6.0
    score += min(len(custom_matches), 4) * 16.0

    if license_supply_matches and not strong_custom_matches:
        return "OUT", score, [
            "license_or_hardware_supply_without_custom_development",
            *[f"supply_signal:{keyword}" for keyword in license_supply_matches[:4]],
        ]
    if support_matches and not strong_custom_matches and not remote_support_candidate:
        return "OUT", score, [
            "support_only_without_custom_development",
            *[f"support_signal:{keyword}" for keyword in support_matches[:4]],
        ]
    if security_matches and not strong_custom_matches:
        return "OUT", score, [
            "security_infrastructure_without_custom_development",
            *[f"security_signal:{keyword}" for keyword in security_matches[:4]],
        ]
    if profile.require_include_keyword and profile.include_keywords and not matches:
        return "OUT", score, ["no_profile_keyword_match"]
    if (
        profile.require_custom_work_keyword
        and profile.custom_work_keywords
        and not custom_matches
        and not remote_support_candidate
    ):
        return "OUT", score, ["no_custom_work_signal"]

    if matches:
        reasons.append("profile_keywords:" + ",".join(matches[:6]))
    if custom_matches:
        reasons.append("custom_work:" + ",".join(custom_matches[:4]))
    if remote_support_candidate:
        reasons.append("remote_support_candidate_requires_scope_review")
        score += 16
    if license_supply_matches and strong_custom_matches:
        reasons.append("license_supply_requires_deep_review")
        score -= 8
    if support_matches and strong_custom_matches:
        reasons.append("support_dependency_requires_deep_review")
        score -= 6
    if security_matches and strong_custom_matches:
        reasons.append("security_requirements_require_deep_review")
        score -= 10

    nmck = _number(card.get("initial_price"))
    if profile.min_nmck is not None:
        if nmck is None:
            reasons.append("nmck_unknown")
            score -= 5
        elif nmck < profile.min_nmck:
            return "OUT", score, ["nmck_below_profile_minimum"]
    if profile.max_nmck is not None:
        if nmck is None:
            reasons.append("nmck_unknown")
            score -= 5
        elif nmck > profile.max_nmck:
            return "OUT", score, ["nmck_above_profile_maximum"]
    if profile.preferred_max_nmck is not None and nmck is not None:
        if nmck > profile.preferred_max_nmck:
            reasons.append("nmck_above_preferred_scale")
            score -= 20
        if nmck > profile.preferred_max_nmck * 5:
            reasons.append("nmck_enterprise_scale")
            score -= 20

    if deadline is not None:
        hours = max(0.0, (deadline - now).total_seconds() / 3600)
        if hours < 24:
            reasons.append("deadline_under_24h")
            score -= 12
        elif hours < 72:
            reasons.append("deadline_under_72h")
            score -= 4
        else:
            score += 4
    else:
        reasons.append("deadline_unknown")
        if _DATE_ONLY_DEADLINE_RE.fullmatch(str(card.get("deadline") or "").strip()):
            reasons.append("deadline_date_only_time_unverified")
        score -= 5

    if nmck is not None:
        score += 3
    return "IN", max(0.0, score), reasons


def _previous_item(
    session: Session,
    *,
    profile_id: str,
    current_run_id: str,
    registry_number: str,
) -> DailyTenderRunItem | None:
    return session.scalar(
        select(DailyTenderRunItem)
        .join(DailyTenderRun, DailyTenderRun.run_id == DailyTenderRunItem.run_id)
        .where(
            DailyTenderRun.profile_id == profile_id,
            DailyTenderRun.run_id != current_run_id,
            DailyTenderRunItem.registry_number == registry_number,
        )
        .order_by(DailyTenderRunItem.created_at.desc(), DailyTenderRunItem.id.desc())
        .limit(1)
    )


def _discover(
    session: Session,
    run: DailyTenderRun,
    profile: DailyTenderProfile,
) -> list[str]:
    today = _as_utc(run.started_at).date()
    date_from = (today - timedelta(days=profile.lookback_days)).isoformat()
    date_to = today.isoformat()
    discovered: dict[str, dict[str, Any]] = {}
    query_errors: list[str] = []

    for query in profile.queries:
        try:
            payload = search_public_44fz(
                query=query,
                law=profile.law,
                date_from=date_from,
                date_to=date_to,
                status_filter=profile.status_filter,
                page=1,
                page_size=profile.max_results_per_query,
                max_results=profile.max_results_per_query,
            )
        except Exception as exc:  # noqa: BLE001 - isolate one public-search failure
            query_errors.append(f"{query}: {type(exc).__name__}")
            continue
        if not isinstance(payload, dict):
            query_errors.append(f"{query}: invalid_search_payload")
            continue
        outcome = payload.get("outcome")
        if not isinstance(outcome, str) or outcome not in {"success_with_results", "success_empty"}:
            query_errors.append(f"{query}: {outcome if isinstance(outcome, str) and outcome in {'source_unavailable', 'source_not_configured', 'source_error', 'unsupported_search_mode', 'validation_error'} else 'invalid_search_outcome'}")
            continue
        cards = payload.get("cards")
        if not isinstance(cards, list) or (outcome == "success_empty" and cards) or (outcome == "success_with_results" and not cards):
            query_errors.append(f"{query}: invalid_search_payload")
            continue
        for card in cards:
            if not isinstance(card, dict):
                continue
            registry = _registry_number(card)
            if not registry:
                continue
            bucket = discovered.setdefault(
                registry,
                {"card": dict(card), "queries": []},
            )
            if query not in bucket["queries"]:
                bucket["queries"].append(query)
            current = bucket["card"]
            if not current.get("source_url") and card.get("source_url"):
                bucket["card"] = dict(card)

    for registry, payload in discovered.items():
        existing = session.scalar(
            select(DailyTenderRunItem).where(
                DailyTenderRunItem.run_id == run.run_id,
                DailyTenderRunItem.registry_number == registry,
            )
        )
        if existing:
            merged = list(existing.query_hits_json or [])
            for query in payload["queries"]:
                if query not in merged:
                    merged.append(query)
            existing.query_hits_json = merged
            existing.updated_at = utcnow()
            session.add(existing)
            continue

        card = payload["card"]
        fingerprint = _fingerprint(card)
        previous = _previous_item(
            session,
            profile_id=profile.profile_id,
            current_run_id=run.run_id,
            registry_number=registry,
        )
        previous_run = session.scalar(select(DailyTenderRun).where(DailyTenderRun.run_id == previous.run_id)) if previous else None
        unchanged = (
            previous_run is not None
            and previous_run.profile_snapshot_json == run.profile_snapshot_json
            and previous is not None
            and previous.source_fingerprint == fingerprint
            and (
                previous.status in _TERMINAL_REUSE_STATUSES
                or str(previous.analysis_status or "").startswith("completed")
            )
        )
        item = DailyTenderRunItem(
            run_id=run.run_id,
            registry_number=registry,
            law=profile.law,
            source=str(card.get("source") or ("public_eis_html_223fz" if profile.law == "223fz" else "public_eis_html_44fz")),
            source_url=str(card.get("source_url") or "") or None,
            title=str(card.get("title") or f"Закупка {registry}"),
            customer_name=str(card.get("customer_name") or "") or None,
            nmck_amount=_number(card.get("initial_price")),
            deadline_at=_parse_deadline(card.get("deadline")),
            source_fingerprint=fingerprint,
            query_hits_json=list(payload["queries"]),
            stage="DEDUPE" if unchanged else "SCREEN",
            status="DUPLICATE" if unchanged else "DISCOVERED",
            changed_since_previous=bool(
                previous is not None and previous.source_fingerprint != fingerprint
            ),
            screening_reasons_json=(
                [f"unchanged_from_run:{previous.run_id}"] if unchanged and previous else []
            ),
        )
        session.add(item)

    run.error_summary = "; ".join(query_errors[:10]) if query_errors else None
    run.current_stage = "SCREEN"
    run.updated_at = utcnow()
    session.add(run)
    session.commit()
    return query_errors


def _screen(session: Session, run: DailyTenderRun, profile: DailyTenderProfile) -> None:
    items = list(
        session.scalars(
            select(DailyTenderRunItem)
            .where(
                DailyTenderRunItem.run_id == run.run_id,
                DailyTenderRunItem.status == "DISCOVERED",
            )
            .order_by(DailyTenderRunItem.created_at.asc(), DailyTenderRunItem.id.asc())
        )
    )
    for item in items:
        status, score, reasons = _screen_card(
            profile,
            {
                "title": item.title,
                "customer_name": item.customer_name,
                "initial_price": item.nmck_amount,
                "deadline": item.deadline_at.isoformat() if item.deadline_at else None,
                "status": None,
            },
        )
        item.screening_status = status
        item.screening_score = score
        item.screening_reasons_json = reasons
        item.stage = "SCREEN"
        item.status = "SHORTLISTED" if status == "IN" else "SCREENED_OUT"
        item.updated_at = utcnow()
        session.add(item)

    # SessionLocal deliberately uses autoflush=False. Flush screening decisions
    # before querying them, otherwise the DB still sees the pre-screen
    # DISCOVERED statuses and the deep-analysis cap is silently bypassed.
    session.flush()
    run_items = list(
        session.scalars(
            select(DailyTenderRunItem).where(DailyTenderRunItem.run_id == run.run_id)
        )
    )
    reserved_ids = {
        item.id
        for item in run_items
        if item.status in {"PROCESSING", "MANAGER_READY", "FAILED"}
        or item.analysis_run_id is not None
    }
    available_shortlist_slots = max(
        0,
        profile.max_deep_analysis - len(reserved_ids),
    )
    shortlisted = list(
        session.scalars(
            select(DailyTenderRunItem)
            .where(
                DailyTenderRunItem.run_id == run.run_id,
                DailyTenderRunItem.status == "SHORTLISTED",
            )
            .order_by(
                DailyTenderRunItem.screening_score.desc(),
                DailyTenderRunItem.created_at.asc(),
            )
        )
    )
    # Only a bounded, high-scoring public-EIS shortlist is enriched; never
    # request every discovered notice. The original official detail must be
    # archived privately before the precise clock may enter the DB.
    max_source_checks = min(12, available_shortlist_slots * 3)
    checked = 0
    for item in shortlisted:
        if checked >= max_source_checks:
            break
        if item.source != "public_eis_html_44fz" or item.deadline_at is not None:
            continue
        checked += 1
        proof, proof_status = verify_official_eis_deadline(
            item.source_url, item.registry_number, run.run_id
        )
        if proof is None:
            item.screening_reasons_json = [
                *(item.screening_reasons_json or []),
                proof_status,
            ]
        else:
            item.deadline_at = proof.deadline_utc
            exact_status, exact_score, exact_reasons = _screen_card(
                profile,
                {
                    "title": item.title,
                    "customer_name": item.customer_name,
                    "initial_price": item.nmck_amount,
                    "deadline": proof.deadline_utc.isoformat(),
                    "status": None,
                },
            )
            item.screening_status = exact_status
            item.screening_score = exact_score
            item.screening_reasons_json = [
                *exact_reasons,
                proof_status,
                f"deadline_eis_source_timezone:{proof.official_timezone}",
                f"deadline_eis_original_sha256:{proof.original_sha256}",
            ]
            item.status = "SHORTLISTED" if exact_status == "IN" else "SCREENED_OUT"
        item.updated_at = utcnow()
        session.add(item)

    # A date-only listing can be expired after resolving its official clock.
    # Recompute the shortlist before assigning the deep-analysis limit.
    session.flush()
    shortlisted = list(
        session.scalars(
            select(DailyTenderRunItem)
            .where(
                DailyTenderRunItem.run_id == run.run_id,
                DailyTenderRunItem.status == "SHORTLISTED",
            )
            .order_by(
                DailyTenderRunItem.screening_score.desc(),
                DailyTenderRunItem.created_at.asc(),
            )
        )
    )
    for item in shortlisted[available_shortlist_slots:]:
        item.status = "SCREENED_OUT"
        item.screening_status = "OUT"
        item.screening_reasons_json = [
            *(item.screening_reasons_json or []),
            "daily_deep_analysis_limit",
        ]
        item.updated_at = utcnow()
        session.add(item)
    run.current_stage = "ACQUIRE_DOCS"
    run.updated_at = utcnow()
    session.add(run)
    session.commit()


def _ensure_canonical_intake(
    session: Session,
    *,
    run: DailyTenderRun,
    item: DailyTenderRunItem,
) -> str:
    if item.deal_id:
        return item.deal_id
    portal_url = item.source_url or (
        "https://zakupki.gov.ru/epz/order/extendedsearch/results.html"
        f"?searchString={item.registry_number}"
    )
    intake, _source = create_tender_intake(
        session,
        CreateTenderIntakeRequest(
            source_type=TenderSourceType.PORTAL,
            source_channel="daily_tender_run",
            source_title=item.title,
            source_customer_name=item.customer_name or "Не указан",
            source_procurement_number=item.registry_number,
            payload_json={
                "portal_url": portal_url,
                "registry_number": item.registry_number,
                "daily_tender_run_id": run.run_id,
                "profile_id": run.profile_id,
                "profile_version": run.profile_version,
                "nmck_amount": item.nmck_amount,
                "deadline": item.deadline_at.isoformat() if item.deadline_at else None,
                "query_hits": list(item.query_hits_json or []),
                "source_fingerprint": item.source_fingerprint,
            },
            initial_source_type=InitialSourceType.PORTAL_INGEST,
            direction_type=DirectionType.SERVICE,
            domain_type="IT_SOFTWARE_SERVICES",
        ),
    )
    item.deal_id = intake.deal_id
    item.updated_at = utcnow()
    session.add(item)
    session.commit()
    return intake.deal_id


def _set_run_stage(session: Session, run: DailyTenderRun, stage: str) -> None:
    run.current_stage = stage
    run.updated_at = utcnow()
    session.add(run)


def _process_item(
    session: Session,
    *,
    run: DailyTenderRun,
    item: DailyTenderRunItem,
    profile: DailyTenderProfile,
) -> None:
    item.status = "PROCESSING"
    item.stage = "ACQUIRE_DOCS"
    item.error = None
    item.updated_at = utcnow()
    _set_run_stage(session, run, "ACQUIRE_DOCS")
    session.add(item)
    session.commit()

    _ensure_canonical_intake(session, run=run, item=item)

    item.stage = "ACQUIRE_DOCS"
    item.updated_at = utcnow()
    _set_run_stage(session, run, "ACQUIRE_DOCS")
    session.add(item)
    session.commit()
    pipeline = TenderResearchPipeline(session)
    if item.law == "223fz":
        pipeline.ingest_public_by_registry_number(item.registry_number, law_type="223fz")
        # No current-authority revision verifier is implemented for this public
        # 223-FZ path. Do not prepare/index historical docs or save a decision-
        # bearing analysis as if they represented the current notice. This
        # is a deliberate review-only boundary, not a new authority grant.
        item.analysis_status = "not_started_revision_review"
        item.analysis_run_id = None
        item.analysis_report_path = None
        _record_manager_synthesis(session, run, item, ManagerSynthesis(
            recommendation="NEEDS_REVIEW",
            rationale="Действующая редакция извещения 223-ФЗ и её комплект документов не подтверждены.",
            unknowns=["223fz_public_notice_revision_unverified"],
            next_actions=["Сверить действующую редакцию извещения и комплект документов в ЕИС."],
        ))
        return
    else:
        pipeline.ingest_public_by_registry_number(item.registry_number)

    item.stage = "INDEX_DATA_PLATFORM"
    item.updated_at = utcnow()
    _set_run_stage(session, run, "INDEX_DATA_PLATFORM")
    session.add(item)
    session.commit()
    with fresh_preparation_priority():
        prepared = prepare_tender_for_analysis(
            registry_number=item.registry_number,
            session=session,
            data_platform_timeout_seconds=180,
        )
    if not prepared.ready_for_analysis:
        raise PreparationNotReady(prepared)

    item.stage = "ANALYZE"
    item.updated_at = utcnow()
    _set_run_stage(session, run, "ANALYZE")
    session.add(item)
    session.commit()
    analysis = analyze_tender(
        registry_number=item.registry_number,
        use_llm=profile.analysis_use_llm,
        analysis_mode=profile.analysis_mode,
        session=session,
        save_report=True,
        record_history=True,
        history_source="daily_tender_run",
    )
    item.analysis_run_id = analysis.run_id
    item.analysis_status = analysis.status
    item.analysis_report_path = analysis.report_path
    item.updated_at = utcnow()
    session.add(item)
    session.commit()

    if not str(analysis.status).startswith("completed"):
        details = "; ".join(analysis.errors or analysis.warnings or ["deep_analysis_incomplete"])
        raise RuntimeError(f"Deep analysis did not complete: {details}")

    item.stage = "SUMMARIZE"
    item.updated_at = utcnow()
    _set_run_stage(session, run, "SUMMARIZE")
    session.add(item)
    session.commit()
    synthesis = synthesize_manager_brief(
        analysis,
        registry_number=item.registry_number,
        title=item.title,
        customer_name=item.customer_name,
        nmck_amount=item.nmck_amount,
        deadline_text=item.deadline_at.isoformat() if item.deadline_at else None,
        selection_policy=profile.decision_policy.model_dump(mode="json"),
        use_llm=profile.synthesis_use_llm,
    )
    _record_manager_synthesis(session, run, item, synthesis)


def _record_manager_synthesis(session, run, item, synthesis):
    item.agent_recommendation = synthesis.recommendation
    item.agent_confidence = synthesis.confidence
    item.agent_rationale = synthesis.rationale
    item.strongest_reasons_json = list(synthesis.strongest_reasons)
    item.blockers_json = list(synthesis.blockers)
    item.unknowns_json = list(synthesis.unknowns)
    item.synthesis_json = synthesis.model_dump(mode="json")
    item.stage = "WAIT_HUMAN"
    item.status = "MANAGER_READY"
    item.updated_at = utcnow()
    _set_run_stage(session, run, "WAIT_HUMAN")
    session.add(item)
    session.commit()


def _counts(items: list[DailyTenderRunItem]) -> dict[str, int]:
    recommendations = {"GO": 0, "NO_GO": 0, "NEEDS_REVIEW": 0}
    for item in items:
        if item.agent_recommendation in recommendations:
            recommendations[item.agent_recommendation] += 1
    return {
        "discovered": len(items),
        "duplicates": sum(item.status == "DUPLICATE" for item in items),
        "screened_out": sum(item.status == "SCREENED_OUT" for item in items),
        "deep_analyzed": sum(
            str(item.analysis_status or "").startswith("completed")
            for item in items
        ),
        "failed": sum(
            item.status in {"FAILED", "POST_DECISION_FAILED"} for item in items
        ),
        "needs_manager": sum(item.status == "MANAGER_READY" for item in items),
        "deferred": sum(item.status == "DEFERRED" for item in items),
        "human_go": sum(item.human_decision == "GO" for item in items),
        "human_no_go": sum(item.human_decision == "NO_GO" for item in items),
        "readiness_blocked": sum(
            item.status == "READINESS_BLOCKED" for item in items
        ),
        "awaiting_submission": sum(
            item.status == "AWAITING_SUBMISSION_EVIDENCE" for item in items
        ),
        "awaiting_outcome": sum(
            item.status == "AWAITING_OUTCOME_EVIDENCE" for item in items
        ),
        "outcome_recorded": sum(
            item.status == "OUTCOME_RECORDED" for item in items
        ),
        "agent_go": recommendations["GO"],
        "agent_no_go": recommendations["NO_GO"],
        "agent_needs_review": recommendations["NEEDS_REVIEW"],
    }


def _digest(run: DailyTenderRun, items: list[DailyTenderRunItem]) -> dict[str, Any]:
    counts = _counts(items)
    counts["discovery_incomplete"] = int(bool(run.error_summary))
    actionable = []
    for item in items:
        if item.status != "MANAGER_READY":
            continue
        actionable.append(
            {
                "deal_id": item.deal_id,
                "registry_number": item.registry_number,
                "title": item.title,
                "customer_name": item.customer_name,
                "nmck_amount": item.nmck_amount,
                "deadline_at": item.deadline_at.isoformat() if item.deadline_at else None,
                "recommendation": item.agent_recommendation,
                "confidence": item.agent_confidence,
                "rationale": item.agent_rationale,
                "strongest_reasons": list(item.strongest_reasons_json or []),
                "blockers": list(item.blockers_json or []),
                "unknowns": list(item.unknowns_json or []),
                "analysis_run_id": item.analysis_run_id,
                "analysis_report_path": item.analysis_report_path,
                "human_decision": "PENDING",
            }
        )
    actionable.sort(
        key=lambda row: (
            {"GO": 0, "NEEDS_REVIEW": 1, "NO_GO": 2}.get(row["recommendation"], 3),
            row["deadline_at"] or "9999",
            row["registry_number"],
        )
    )
    return {
        "run_id": run.run_id,
        "profile_id": run.profile_id,
        "profile_version": run.profile_version,
        "counts": counts,
        "discovery_incomplete": bool(run.error_summary),
        "actionable": actionable,
        "human_control": {
            "decision_required": True,
            "allowed_actions": ["GO", "NO_GO", "DEFER"],
            "external_submission_allowed": False,
        },
    }


def create_daily_tender_run(
    session: Session,
    payload: StartDailyTenderRunRequest,
) -> DailyTenderRun:
    try:
        profile = load_daily_tender_profile(payload.profile_id)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    run = DailyTenderRun(
        run_id=_new_run_id(),
        profile_id=profile.profile_id,
        profile_version=profile.version,
        profile_snapshot_json=profile.model_dump(mode="json"),
        status="PENDING",
        current_stage="DISCOVER",
        counts_json={},
    )
    session.add(run)
    session.commit()
    session.refresh(run)
    if payload.run_now:
        return execute_daily_tender_run(
            session,
            run.run_id,
            retry_failed=payload.retry_failed,
        )
    return run


def execute_daily_tender_run(
    session: Session,
    run_id: str,
    *,
    retry_failed: bool = False,
) -> DailyTenderRun:
    with _run_execution_guard(session, run_id):
        return _execute_daily_tender_run(session, run_id, retry_failed=retry_failed)


def _execute_daily_tender_run(
    session: Session, run_id: str, *, retry_failed: bool = False
) -> DailyTenderRun:
    run = session.scalar(select(DailyTenderRun).where(DailyTenderRun.run_id == run_id).execution_options(populate_existing=True))
    if run is None:
        raise NotFoundError(f"Daily Tender Run '{run_id}' was not found")
    profile = DailyTenderProfile.model_validate(run.profile_snapshot_json)
    if run.status == "COMPLETED" and not retry_failed:
        return run

    discover_needed = run.current_stage == "DISCOVER" or (retry_failed and bool(run.error_summary))
    run.status = "RUNNING"
    run.completed_at = None
    run.updated_at = utcnow()
    session.add(run)
    session.commit()

    if discover_needed:
        run.current_stage = "DISCOVER"
        session.add(run)
        session.commit()
        _discover(session, run, profile)

    _screen(session, run, profile)

    if retry_failed:
        failed = list(
            session.scalars(
                select(DailyTenderRunItem).where(
                    DailyTenderRunItem.run_id == run.run_id,
                    DailyTenderRunItem.status == "FAILED",
                )
            )
        )
        for item in failed:
            item.status = "SHORTLISTED"
            item.error = None
            item.stage = "ACQUIRE_DOCS"
            item.updated_at = utcnow()
            session.add(item)
        session.commit()

    candidates = list(
        session.scalars(
            select(DailyTenderRunItem)
            .where(
                DailyTenderRunItem.run_id == run.run_id,
                DailyTenderRunItem.status.in_(tuple(_PROCESSABLE_STATUSES)),
            )
            .order_by(
                DailyTenderRunItem.screening_score.desc(),
                DailyTenderRunItem.created_at.asc(),
            )
        )
    )
    for item in candidates:
        try:
            _process_item(session, run=run, item=item, profile=profile)
        except Exception as exc:  # noqa: BLE001 - isolate one procurement failure
            session.rollback()
            failed_item = session.get(DailyTenderRunItem, item.id)
            if failed_item is not None:
                failure_stage = failed_item.stage
                failed_item.status = "FAILED"
                failed_item.stage = "FAILED"
                failed_item.error = _safe_processing_error(failure_stage, exc)
                failed_item.updated_at = utcnow()
                session.add(failed_item)
                session.commit()

    advance_post_decision_items(session, run)

    items = list(
        session.scalars(
            select(DailyTenderRunItem)
            .where(DailyTenderRunItem.run_id == run.run_id)
            .order_by(DailyTenderRunItem.created_at.asc(), DailyTenderRunItem.id.asc())
        )
    )
    run = session.scalar(select(DailyTenderRun).where(DailyTenderRun.run_id == run_id))
    if run is None:
        raise NotFoundError(f"Daily Tender Run '{run_id}' was not found")
    run.counts_json = {**_counts(items), "discovery_incomplete": int(bool(run.error_summary))}
    run.digest_json = _digest(run, items)
    if run.counts_json["needs_manager"] or run.counts_json["deferred"]:
        run.current_stage = "WAIT_HUMAN"
        run.status = "WAITING_HUMAN"
    elif run.counts_json["readiness_blocked"]:
        run.current_stage = "POST_DECISION"
        run.status = "WAITING_READINESS"
    elif run.counts_json["awaiting_submission"]:
        run.current_stage = "TRACK_SUBMISSION"
        run.status = "WAITING_SUBMISSION"
    elif run.counts_json["awaiting_outcome"]:
        run.current_stage = "TRACK_OUTCOME"
        run.status = "WAITING_OUTCOME"
    elif run.counts_json["failed"] or run.error_summary:
        run.current_stage = "DONE"
        run.status = "COMPLETED_WITH_ERRORS"
    else:
        run.current_stage = "DONE"
        run.status = "COMPLETED"
    run.completed_at = utcnow()
    run.updated_at = utcnow()
    session.add(run)
    session.commit()
    session.refresh(run)

    # MOB-3 notifications are non-authoritative side effects. The canonical
    # Daily Tender Run is already committed before any APNs work starts.
    from src.modules.mobile_api.push import (
        dispatch_due_deferred_notifications,
        safely_dispatch_mobile_push_event,
    )

    notification_now = datetime.now(UTC)
    for item in items:
        if item.status != "MANAGER_READY" or not item.deal_id:
            continue
        safely_dispatch_mobile_push_event(
            session,
            event_type="REPORT_READY",
            source_key=f"dtr:{run.run_id}:{item.id}:report-ready",
            title="Новый отчёт Tender Agent",
            body=item.title,
            deal_id=item.deal_id,
        )
        if item.changed_since_previous:
            safely_dispatch_mobile_push_event(
                session,
                event_type="PROCUREMENT_CHANGED",
                source_key=f"dtr:{run.run_id}:{item.id}:changed",
                title="Закупка изменилась",
                body=item.title,
                deal_id=item.deal_id,
            )
        deadline_at = _as_utc(item.deadline_at)
        if (
            deadline_at is not None
            and notification_now < deadline_at <= notification_now + timedelta(hours=24)
        ):
            safely_dispatch_mobile_push_event(
                session,
                event_type="DEADLINE_RISK",
                source_key=f"dtr:{run.run_id}:{item.id}:deadline:{deadline_at.isoformat()}",
                title="Срок подачи менее 24 часов",
                body=item.title,
                deal_id=item.deal_id,
            )
    try:
        dispatch_due_deferred_notifications(session, now=notification_now)
    except Exception:  # noqa: BLE001 - notifications must not change DTR outcome
        session.rollback()

    return run


def get_daily_tender_run(session: Session, run_id: str) -> DailyTenderRun:
    run = session.scalar(select(DailyTenderRun).where(DailyTenderRun.run_id == run_id))
    if run is None:
        raise NotFoundError(f"Daily Tender Run '{run_id}' was not found")
    return run


def get_latest_daily_tender_run(
    session: Session,
    *,
    profile_id: str | None = None,
) -> DailyTenderRun | None:
    query = select(DailyTenderRun)
    if profile_id:
        query = query.where(DailyTenderRun.profile_id == profile_id)
    return session.scalar(
        query.order_by(DailyTenderRun.created_at.desc(), DailyTenderRun.id.desc()).limit(1)
    )


def resume_pending_daily_tender_runs(
    session: Session,
    *,
    profile_id: str | None = None,
    retry_failed: bool = False,
) -> list[DailyTenderRun]:
    resumable_statuses = {
        "PENDING",
        "RUNNING",
        "WAITING_HUMAN",
        "WAITING_READINESS",
        "WAITING_SUBMISSION",
        "WAITING_OUTCOME",
        "COMPLETED_WITH_ERRORS",
    }
    query = select(DailyTenderRun).where(
        DailyTenderRun.status.in_(tuple(resumable_statuses))
    )
    if profile_id:
        query = query.where(DailyTenderRun.profile_id == profile_id)
    runs = list(
        session.scalars(
            query.order_by(DailyTenderRun.created_at.asc(), DailyTenderRun.id.asc())
        )
    )
    return [
        execute_daily_tender_run(
            session,
            run.run_id,
            retry_failed=retry_failed,
        )
        for run in runs
    ]


def list_daily_tender_run_items(
    session: Session,
    run_id: str,
) -> list[DailyTenderRunItem]:
    return list(
        session.scalars(
            select(DailyTenderRunItem)
            .where(DailyTenderRunItem.run_id == run_id)
            .order_by(
                DailyTenderRunItem.screening_score.desc(),
                DailyTenderRunItem.created_at.asc(),
            )
        )
    )


def to_run_response(session: Session, run: DailyTenderRun) -> DailyTenderRunResponse:
    items = list_daily_tender_run_items(session, run.run_id)
    return DailyTenderRunResponse(
        run_id=run.run_id,
        profile_id=run.profile_id,
        profile_version=run.profile_version,
        status=run.status,
        current_stage=run.current_stage,
        counts=dict(run.counts_json or {}),
        digest=run.digest_json,
        error_summary=public_discovery_error_summary(run.error_summary),
        started_at=run.started_at,
        completed_at=run.completed_at,
        created_at=run.created_at,
        updated_at=run.updated_at,
        items=[
            DailyTenderRunItemResponse(
                registry_number=item.registry_number,
                law=item.law,
                source=item.source,
                source_url=item.source_url,
                title=item.title,
                customer_name=item.customer_name,
                nmck_amount=item.nmck_amount,
                deadline_at=item.deadline_at,
                query_hits=list(item.query_hits_json or []),
                stage=item.stage,
                status=item.status,
                screening_status=item.screening_status,
                screening_score=item.screening_score,
                screening_reasons=list(item.screening_reasons_json or []),
                changed_since_previous=item.changed_since_previous,
                deal_id=item.deal_id,
                analysis_run_id=item.analysis_run_id,
                analysis_status=item.analysis_status,
                analysis_report_path=item.analysis_report_path,
                agent_recommendation=item.agent_recommendation,
                agent_confidence=item.agent_confidence,
                agent_rationale=item.agent_rationale,
                strongest_reasons=list(item.strongest_reasons_json or []),
                blockers=list(item.blockers_json or []),
                unknowns=list(item.unknowns_json or []),
                human_decision=item.human_decision,
                human_decision_id=item.human_decision_id,
                post_decision=public_post_decision_state(item.post_decision_json),
                error=public_failure_code(
                    item.error, post_decision=item.status == "POST_DECISION_FAILED"
                ),
                created_at=item.created_at,
                updated_at=item.updated_at,
            )
            for item in items
        ],
    )
