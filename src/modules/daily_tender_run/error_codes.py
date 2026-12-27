"""Safe, stable DTR failure codes for persistent and API-visible diagnostics."""
from __future__ import annotations

import json
from collections.abc import Callable

_FAILURE_PHASES = {
    "ACQUIRE_DOCS": "source_acquisition_failed",
    "INDEX_DATA_PLATFORM": "source_or_index_not_ready",
    "ANALYZE": "analysis_failed",
    "SUMMARIZE": "manager_summary_failed",
    "POST_DECISION": "post_decision_failed",
}
_TIMEOUT_NAMES = {"ReadTimeout", "ConnectTimeout", "Timeout", "TimeoutException"}
_CONNECTION_NAMES = {"ConnectError", "ConnectionError"}


_PREPARATION_REASONS = frozenset({
    "tender_missing", "original_verification_failed", "projection_failed",
    "metadata_missing", "originals_missing", "text_missing", "projection_empty",
    "index_pending", "index_incomplete",
})


class PreparationNotReady(RuntimeError):
    """Carry a bounded reason, never upstream error strings or signed URLs."""

    def __init__(self, prepared: object):
        reason = "failure"
        steps = getattr(prepared, "steps", None)
        states = {
            (getattr(step, "name", None), getattr(step, "status", None))
            for step in steps
            if type(getattr(step, "name", None)) is str
            and type(getattr(step, "status", None)) is str
        } if isinstance(steps, (tuple, list)) else set()
        if getattr(prepared, "status", None) == "no_tender":
            reason = "tender_missing"
        elif ("verify_originals", "failed") in states:
            reason = "original_verification_failed"
        elif ("extract_text", "failed") in states:
            reason = "projection_failed"
        elif ("build_embeddings", "pending") in states or ("readiness_check", "pending") in states:
            reason = "index_pending"
        elif ("readiness_check", "failed") in states:
            counts = [getattr(prepared, name, None) for name in (
                "documents_total", "documents_downloaded", "extracted_texts_total", "chunks_total",
            )]
            if all(type(count) is int and count >= 0 for count in counts):
                total, downloaded, extracted, chunks = counts
                if chunks:
                    reason = "index_incomplete"
                elif not total:
                    reason = "metadata_missing"
                elif not downloaded:
                    reason = "originals_missing"
                elif not extracted:
                    reason = "text_missing"
                else:
                    reason = "projection_empty"
        self.reason = reason
        super().__init__(reason)


def safe_processing_error(stage: str, exc: Exception) -> str:
    """Store only stage/type diagnostics; upstream errors may include signed EIS URLs.

    This code is returned through the DTR API and persisted in the database;
    exception messages must never cross this boundary, even when truncated.
    """
    phase = _FAILURE_PHASES.get(stage, "processing_failed")
    name = type(exc).__name__
    if stage == "INDEX_DATA_PLATFORM" and isinstance(exc, PreparationNotReady):
        reason = exc.reason if isinstance(exc.reason, str) and exc.reason in _PREPARATION_REASONS else "failure"
    elif isinstance(exc, TimeoutError) or name in _TIMEOUT_NAMES:
        reason = "timeout"
    elif isinstance(exc, ConnectionError) or name in _CONNECTION_NAMES:
        reason = "connection_unavailable"
    elif isinstance(exc, OSError):
        reason = "io_failure"
    elif isinstance(exc, ValueError):
        reason = "invalid_input"
    else:
        reason = "failure"
    return f"{phase}:{reason}"


# Legacy failures may contain signed URLs or arbitrary network exception bodies.
# The historical rows are preserved for audit; only read-model fields are masked.
_VISIBLE_PHASES = {*_FAILURE_PHASES.values(), "processing_failed"}
_VISIBLE_REASONS = {
    "timeout", "connection_unavailable", "io_failure", "invalid_input", "failure",
    "legacy_error_redacted",
}


def public_failure_code(value: object, *, post_decision: bool = False) -> str | None:
    """Allow only our own exact stable codes in API-visible error fields."""
    if value is None:
        return None
    if isinstance(value, str):
        parts = value.split(":")
        if (
            len(parts) == 2
            and parts[0] in _VISIBLE_PHASES
            and (parts[1] in _VISIBLE_REASONS or (
                parts[0] == "source_or_index_not_ready" and parts[1] in _PREPARATION_REASONS
            ))
        ):
            return value
    phase = "post_decision_failed" if post_decision else "processing_failed"
    return f"{phase}:legacy_error_redacted"


def public_post_decision_state(value: object) -> dict:
    """Mask historical last_error without mutating SQLAlchemy's JSON value."""
    if not isinstance(value, dict):
        return {}
    result = dict(value)
    if "last_error" in result:
        original = result["last_error"]
        code = public_failure_code(
            original.get("code") if isinstance(original, dict) else None,
            post_decision=True,
        ) or "post_decision_failed:legacy_error_redacted"
        # The legacy record may contain a secret in type/message/other keys.
        result["last_error"] = {"type": "redacted", "code": code, "message": code}
    return result


_DISCOVERY_CATEGORIES = frozenset({
    "source_unavailable", "source_not_configured", "source_error",
    "unsupported_search_mode", "validation_error", "invalid_search_outcome",
    "invalid_search_payload", "search_timeout", "search_connection_unavailable",
    "search_failure",
})
_DISCOVERY_PREFIX = "discovery_incomplete:v1:"
DISCOVERY_ACCESS_HOLD_PREFIX = "eis_discovery_access_hold_v1:"
# Public output is separately allowlisted; a newly added internal reason must
# not escape implicitly. Values are verified against AccessReason by tests.
_DISCOVERY_ACCESS_REASONS = frozenset({
    "anubis_challenge", "captcha_challenge", "http_403", "http_429", "http_503",
    "http_other", "tls_error", "timeout", "transport_error", "empty_body",
    "unexpected_html", "unverified_layout", "unverified_format",
})


def discovery_exception_category(exc: Exception) -> str:
    name = type(exc).__name__
    if isinstance(exc, TimeoutError) or name in _TIMEOUT_NAMES:
        return "search_timeout"
    if isinstance(exc, ConnectionError) or name in _CONNECTION_NAMES:
        return "search_connection_unavailable"
    return "search_failure"


def discovery_category_summary(categories: list[str]) -> str | None:
    counts: dict[str, int] = {}
    for category in categories:
        category = category if category in _DISCOVERY_CATEGORIES else "search_failure"
        counts[category] = counts.get(category, 0) + 1
    if not counts:
        return None
    return _DISCOVERY_PREFIX + ",".join(
        f"{category}={counts[category]}" for category in sorted(counts)
    )


def public_discovery_error_summary(
    value: object,
    *,
    validate_access_observation: Callable[[object], dict | None] | None = None,
) -> str | None:
    """Expose only canonical aggregate or validated search-hold codes."""
    if (
        validate_access_observation is not None
        and isinstance(value, str)
        and len(value) <= 2048
        and value.startswith(DISCOVERY_ACCESS_HOLD_PREFIX)
    ):
        raw = value.removeprefix(DISCOVERY_ACCESS_HOLD_PREFIX)
        try:
            hold = json.loads(raw)
        except (ValueError, RecursionError):
            hold = None
        if (
            type(hold) is dict
            and set(hold) == {"observation", "requires_review"}
            and hold["requires_review"] is True
        ):
            observation = validate_access_observation(hold["observation"])
            if (
                observation is not None
                and json.dumps(
                    {"observation": observation, "requires_review": True},
                    sort_keys=True, separators=(",", ":"),
                ) == raw
            ):
                channel = observation.get("channel")
                reason = observation.get("reason")
                if (
                    type(channel) is str
                    and channel in {"public_http", "browser"}
                    and type(reason) is str
                    and reason in _DISCOVERY_ACCESS_REASONS
                ):
                    return f"discovery_incomplete:access_hold:v1:{channel}:{reason}"
    if not value:
        return None
    if isinstance(value, str) and value.startswith(_DISCOVERY_PREFIX):
        pairs = value[len(_DISCOVERY_PREFIX):].split(",")
        seen: set[str] = set()
        if 0 < len(pairs) <= len(_DISCOVERY_CATEGORIES):
            for pair in pairs:
                category, sep, count = pair.partition("=")
                if (sep != "=" or category not in _DISCOVERY_CATEGORIES
                    or category in seen or not count.isascii() or not count.isdecimal()
                    or len(count) > 9 or count.startswith("0")):
                    break
                seen.add(category)
            else:
                if pairs == sorted(pairs):
                    return value
    return "discovery_incomplete:details_redacted"
