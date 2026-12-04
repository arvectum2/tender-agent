"""A closed platform card beats a future printed deadline."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from src.tender_research.corporate_lead_gate import triage_corporate_card

NOW = datetime(2026, 10, 13, 9, 17, tzinfo=timezone(timedelta(hours=3)))


def card(**updates):
    data = {
        "source_url": "https://workspace.ru/tenders/internet-portal-19004/",
        "organizer_type": "Юридическое лицо",
        "platform_status": "Идет прием заявок",
        "source_observed_at": "2026-10-13T09:15:00+03:00",
        "submission_deadline": "2026-10-14",
    }
    data.update(updates)
    return data


@pytest.mark.parametrize("status", [
    "Завершён", "Прием заявок завершен", "Отменён", "Closed",
    "Completed", "Cancelled",
])
def test_terminal_status_outranks_future_deadline(status):
    result = triage_corporate_card(card(platform_status=status), checked_at=NOW)
    assert (result.state, result.reason, result.bid_ready) == (
        "CLOSED", "terminal_platform_status", False,
    )


def test_public_open_future_day_is_only_unverified_candidate():
    result = triage_corporate_card(card(), checked_at=NOW)
    assert result.state == "PUBLIC_CANDIDATE_ONLY"
    assert result.bid_ready is False


def test_same_day_date_only_cutoff_remains_unknown():
    result = triage_corporate_card(card(submission_deadline="2026-10-13"), checked_at=NOW)
    assert result.state == "REVIEW_REQUIRED"
    assert result.reason == "same_day_cutoff_time_unknown"


def test_same_day_with_explicit_future_time_still_not_bid_ready():
    result = triage_corporate_card(
        card(submission_deadline="2026-10-13T15:00:00+03:00"),
        checked_at=NOW,
    )
    assert result.state == "PUBLIC_CANDIDATE_ONLY"
    assert result.bid_ready is False


@pytest.mark.parametrize("deadline", ["2026-10-12", "2026-10-13T08:00:00+03:00"])
def test_expired_deadline_never_open(deadline):
    assert triage_corporate_card(card(submission_deadline=deadline), checked_at=NOW).state == "CLOSED"


@pytest.mark.parametrize(("key", "value", "reason"), [
    ("organizer_type", "Частное лицо", "legal_entity_buyer_unverified"),
    ("organizer_type", "", "legal_entity_buyer_unverified"),
    ("platform_status", "Опубликован", "platform_receiving_status_unverified"),
    ("platform_status", "", "platform_receiving_status_unverified"),
    ("source_observed_at", "", "source_status_timestamp_missing"),
    ("source_observed_at", "2026-10-09T12:00:00+03:00", "source_status_stale_or_in_future"),
    ("source_observed_at", "2026-10-14T12:00:00+03:00", "source_status_stale_or_in_future"),
    ("submission_deadline", "unknown", "deadline_missing_or_invalid"),
])
def test_incomplete_or_stale_evidence_fails_closed(key, value, reason):
    result = triage_corporate_card(card(**{key: value}), checked_at=NOW)
    assert result.state == "REVIEW_REQUIRED"
    assert result.reason == reason
    assert result.bid_ready is False


@pytest.mark.parametrize("url", [
    "http://workspace.ru/tenders/19004",
    "https://workspace.ru.evil.example/tenders/19004",
    "https://example.com/tenders/19004",
    "https://workspace.ru/private/19004",
    "https://alice:secret@workspace.ru/tenders/19004",
])
def test_only_exact_original_https_hosts_accepted(url):
    result = triage_corporate_card(card(source_url=url), checked_at=NOW)
    assert result.state == "REVIEW_REQUIRED"
    assert result.reason == "unsupported_original_platform_url"



@pytest.mark.parametrize("url", [
    "https://workspace.ru/tenders/",
    "https://workspace.ru/tenders/web-development/",
    "https://workspace.ru/tenders/arbitrary/page/",
    "https://workspace.ru/tenders/internet-portal/",
    "https://www.b2b-center.ru/market/",
    "https://www.b2b-center.ru/market/skvoznaia-analitika/",
    "https://www.b2b-center.ru/market/skvoznaia-analitika/tender-something/",
])
def test_catalog_homepage_and_non_notice_urls_never_pass_original_gate(url):
    result = triage_corporate_card(card(source_url=url), checked_at=NOW)
    assert (result.state, result.reason, result.bid_ready) == (
        "REVIEW_REQUIRED", "unsupported_original_platform_url", False,
    )


@pytest.mark.parametrize("url", [
    "https://workspace.ru/tenders/integraciya-gotovogo-frontend-v-deystvuyuschiy-1s-bitriks-aspro-19023/",
    "https://www.b2b-center.ru/market/skvoznaia-analitika/tender-4637497/",
    "https://b2b-center.ru/market/okazanie-uslug/tender-4628040/",
])
def test_real_original_notice_url_shapes_remain_provisional_candidates(url):
    result = triage_corporate_card(card(source_url=url), checked_at=NOW)
    assert result.state == "PUBLIC_CANDIDATE_ONLY"
    assert result.bid_ready is False


def test_naive_check_time_rejected():
    with pytest.raises(ValueError, match="timezone"):
        triage_corporate_card(card(), checked_at=datetime.fromisoformat("2026-10-13T09:17:00"))


def test_terminal_status_does_not_require_live_clock_but_stays_closed():
    result = triage_corporate_card(
        card(platform_status="Завершён", source_observed_at="2026-10-09T09:00:00+03:00"),
        checked_at=NOW,
    )
    assert result.state == "CLOSED"
    assert result.bid_ready is False

@pytest.mark.parametrize("offset", ["+00:00", "+03:00", "-05:00"])
@pytest.mark.parametrize("deadline,expected", [
    ("2026-12-04","CLOSED"), ("2026-12-05","REVIEW_REQUIRED"),
    ("2026-12-06","PUBLIC_CANDIDATE_ONLY"),
])
def test_moscow_calendar_independent_of_observation_zone(offset,deadline,expected):
    now=datetime.fromisoformat("2026-12-04T22:00:00+00:00")
    zone=datetime.fromisoformat("2026-12-04T00:00:00"+offset).tzinfo
    value=card(source_observed_at=(now-timedelta(minutes=1)).astimezone(zone).isoformat(),
               submission_deadline=deadline)
    result=triage_corporate_card(value,checked_at=now)
    assert result.state==expected and not result.bid_ready


@pytest.mark.parametrize("url", [
    "https://workspace.ru:/tenders/example-99999/",
    " https://workspace.ru/tenders/example-99999/",
    "https://work\nspace.ru/tenders/example-99999/",
    "https://workspace.ru/tenders/example-99999/\t",
    "https://WORKSPACE.ru/tenders/example-99999/",
    "https://b2b-center.ru:/market/example/tender-123/",
    "https://workspace.ru/tenders/example-９９９９９/",
])
def test_raw_url_must_match_exact_original(url):
    result=triage_corporate_card(card(source_url=url),checked_at=NOW)
    assert result.state=="REVIEW_REQUIRED" and not result.bid_ready
