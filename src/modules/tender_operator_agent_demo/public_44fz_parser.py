from __future__ import annotations

import os
import re

from src.tender_research.browser.eis_playwright_worker import fetch_eis_browser
from src.tender_research.eis_access import (
    challenge_reason,
    explicit_zero_html,
    observe,
)
from src.tender_research.providers.public_44fz_search import (
    MAX_RESPONSE_BYTES,
    Public44FzSearchProvider,
    PublicSearchStatus,
    PublicTenderSearchItem,
    PublicTenderSearchPage,
    _classify_search_html,
    _extract_between,
    _extract_first_date,
    _extract_label_value_pairs,
    _extract_price,
    _extract_procedure_type,
    _extract_reestr_from_card,
    _extract_reestr_from_text,
    _extract_registry_body_pairs,
    _fallback_extract_by_number_patterns,
    _first_matching_value,
    _normalize_law,
    _parse_single_entry,
    _split_registry_entries,
    _strip_html,
    parse_44fz_search_results,
)

__all__ = [
    "MAX_RESPONSE_BYTES",
    "Public44FzSearchProvider",
    "Public44FzSearchStatus",
    "PublicSearchStatus",
    "PublicTenderSearchItem",
    "PublicTenderSearchPage",
    "_classify_search_html",
    "_extract_between",
    "_extract_first_date",
    "_extract_label_value_pairs",
    "_extract_price",
    "_extract_procedure_type",
    "_extract_reestr_from_card",
    "_extract_reestr_from_text",
    "_extract_registry_body_pairs",
    "_fallback_extract_by_number_patterns",
    "_first_matching_value",
    "_normalize_law",
    "_parse_single_entry",
    "_split_registry_entries",
    "_strip_html",
    "classify_public_search_response",
    "extract_public_search_total_count",
    "extract_reestr_number_from_44fz_card",
    "fetch_public_44fz_search_page",
    "parse_44fz_search_results",
]

Public44FzSearchStatus = PublicSearchStatus
extract_reestr_number_from_44fz_card = _extract_reestr_from_card


def extract_public_search_total_count(html_content: str) -> int | None:
    if not html_content or not html_content.strip():
        return None
    csv_count_match = re.search(
        r'downloadCsv\([^\)]*?,\s*["\'](?P<count>\d+)["\']\)',
        html_content,
        re.IGNORECASE | re.DOTALL,
    )
    if csv_count_match:
        return int(csv_count_match.group("count"))
    match = re.search(
        r'<div class="search-results__total">\s*(?P<content>.*?)\s*</div>',
        html_content,
        re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return None
    content = _strip_html(match.group("content")).replace("\xa0", " ").strip()
    if not content:
        return None
    if "более" in content.lower():
        return None
    number_match = re.search(r"(\d[\d\s]*)", content)
    if not number_match:
        return None
    digits = number_match.group(1).replace(" ", "")
    return int(digits) if digits.isdigit() else None


def classify_public_search_response(html_content: str) -> str:
    if not html_content or not html_content.strip():
        return PublicSearchStatus.UNSUPPORTED_LAYOUT
    if challenge_reason(html_content):
        return PublicSearchStatus.CAPTCHA_OR_BLOCKED
    if parse_44fz_search_results(html_content):
        return PublicSearchStatus.PARSED
    lower = html_content.lower()
    if any(
        marker in lower
        for marker in (
            "your browser does not support javascript",
            "ваш браузер не поддерживает javascript",
            "включите javascript",
        )
    ):
        return PublicSearchStatus.JS_HEAVY
    classified = _classify_search_html(html_content)
    # The current EIS layout reports a zero count, an empty registry block,
    # and a noRecords marker. Do not confuse this with an unknown layout,
    # a blocked page, or a blank transport response.
    if classified != "captcha_or_blocked" and explicit_zero_html(html_content):
        return PublicSearchStatus.EMPTY_RESULTS
    if classified == "captcha_or_blocked":
        return PublicSearchStatus.CAPTCHA_OR_BLOCKED
    return PublicSearchStatus.UNSUPPORTED_LAYOUT


# Backward-compatible fetcher (uses shared provider under the hood)
_default_provider: Public44FzSearchProvider | None = None


def _get_provider() -> Public44FzSearchProvider:
    global _default_provider
    if _default_provider is None:
        _default_provider = Public44FzSearchProvider(bypass_proxy=True)
    return _default_provider


def _classify_fetched_html(html_content: str | None) -> dict:
    classification = classify_public_search_response(html_content or "")
    reason = challenge_reason(html_content or "")
    failure = (
        observe(
            reason,
            channel="public_http",
            stage="search",
            body=(html_content or "").encode(),
        )
        if reason
        else None
    )
    return {
        "status": classification,
        "html": html_content if classification == PublicSearchStatus.PARSED else None,
        "explicit_zero_count": classification == PublicSearchStatus.EMPTY_RESULTS
        and explicit_zero_html(html_content or ""),
        "error": failure["reason"] if failure else None,
        **({"access_failure": failure} if failure else {}),
    }


def fetch_public_44fz_search_page(url: str) -> dict:
    result = _get_provider()._fetch_page(url)
    status = result.get("status")
    primary = (
        _classify_fetched_html(result.get("html"))
        if status == PublicSearchStatus.SUCCESS
        else {
            "status": status or PublicSearchStatus.NETWORK_ERROR,
            "html": None,
            "error": result.get("error"),
            **(
                {"access_failure": result["access_failure"]}
                if result.get("access_failure")
                else {}
            ),
        }
    )
    worker = os.environ.get("ARVECTUM_EIS_PLAYWRIGHT_PYTHON", "").strip()
    eligible = primary["status"] in {
        PublicSearchStatus.TIMEOUT,
        PublicSearchStatus.BAD_GATEWAY,
        PublicSearchStatus.PARSE_ERROR,
        PublicSearchStatus.UNSUPPORTED_LAYOUT,
        PublicSearchStatus.JS_HEAVY,
    } or (
        primary["status"] == PublicSearchStatus.EMPTY_RESULTS
        and not primary.get("explicit_zero_count")
    )
    # Never retry explicit blocking, CAPTCHA, certificate failures or valid empty results.
    if not worker or not eligible or primary.get("access_failure"):
        return primary
    browser = fetch_eis_browser(url, worker)
    if browser.get("access_failure"):
        return {
            **primary,
            "fallback_access_failure": browser["access_failure"],
            "fallback_status": "blocked",
        }
    if browser.get("status") == "ok":
        fallback = _classify_fetched_html(browser.get("html"))
        if fallback.get("access_failure"):
            return {
                **primary,
                "fallback_access_failure": {
                    **fallback["access_failure"],
                    "channel": "browser",
                },
                "fallback_status": "blocked",
            }
        if fallback["status"] == PublicSearchStatus.PARSED or fallback.get(
            "explicit_zero_count"
        ):
            return {
                **fallback,
                "fetcher": "playwright",
                "primary_status": primary["status"],
            }
    return {**primary, "fallback_status": "unavailable_or_unverified"}
