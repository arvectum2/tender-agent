from dataclasses import replace
from datetime import UTC, datetime

import pytest

from src.modules.daily_tender_run.soap_discovery.ri223_clock_review import (
    metadata_for_notice,
)

from .test_soap_projection import run, xml223


def notice():
    return run(xml223(), "223fz")


def test_naive_source_values_remain_literal_without_timezone_guess():
    n = notice()
    v = metadata_for_notice(n)
    assert v["schema"] == "tender.dtr-ri223-clock-review/1"
    assert v["notice_sha256"] == n.xml_sha256
    assert v["publication"] == {
        "state": "SOURCE_WALL_CLOCK_UNCONFIRMED",
        "source_as_published": n.published_raw,
        "utc": None,
    }
    assert v["deadline"]["state"] == "SOURCE_WALL_CLOCK_UNCONFIRMED"
    assert v["deadline"]["source_as_published"] == n.deadline_raw
    assert v["deadline"]["utc"] is None
    assert v["state"] == "NEEDS_TIMEZONE_REVIEW"
    assert not any(
        v[k]
        for k in (
            "customer_or_region_timezone_inferred",
            "automatic_expiry_allowed",
            "live_status_verified",
            "eligibility_verified",
        )
    )


def test_independent_explicit_offset_remains_explicit_and_missing_deadline_null():
    n = replace(
        notice(),
        published_raw="2026-12-06T10:15:00+05:30",
        published_utc=datetime(2026, 12, 6, 4, 45, tzinfo=UTC),
        deadline_raw=None,
        deadline_utc=None,
    )
    v = metadata_for_notice(n)
    assert v["publication"]["state"] == "EXPLICIT_SOURCE_OFFSET"
    assert v["publication"]["utc"] == "2026-12-06T04:45:00+00:00"
    assert v["deadline"] == {
        "state": "SOURCE_ABSENT",
        "source_as_published": None,
        "utc": None,
    }
    assert not v["automatic_expiry_allowed"]


@pytest.mark.parametrize(
    "raw, parsed",
    [
        ("2026-02-30T10:00:00", None),
        ("2026-12-06T10:00:00\u202e", None),
        ("2026-12-06T10:00:00", datetime(2026, 12, 6, 10, tzinfo=UTC)),
        ("2026-12-06T10:00:00+14:01", None),
        ("2026-12-06T10:00:00+01:60", None),
        ("2026-12-06T10:00:00Z", datetime(2026, 12, 6, 9, tzinfo=UTC)),
        (" 2026-12-06T10:00:00", None),
        ("<script>synthetic</script>", None),
    ],
)
def test_invalid_or_contradictory_scalar_is_not_exposed(raw, parsed):
    r = metadata_for_notice(replace(notice(), published_raw=raw, published_utc=parsed))
    assert r["publication"] == {
        "state": "SOURCE_INVALID_OR_CONTRADICTORY",
        "source_as_published": None,
        "utc": None,
    }


def test_no_manual_metadata_for_other_law_or_both_explicit_fields():
    n = notice()
    assert metadata_for_notice(replace(n, law="44fz")) is None
    both = replace(
        n,
        published_raw="2026-12-06T10:00:00Z",
        published_utc=datetime(2026, 12, 6, 10, tzinfo=UTC),
        deadline_raw="2026-12-07T10:00:00+03:00",
        deadline_utc=datetime(2026, 12, 7, 7, tzinfo=UTC),
    )
    assert metadata_for_notice(both) is None


def test_exact_notice_binding_not_a_free_form_label():
    n = notice()
    for kwargs in (
        {"version": True},
        {"registry": "bad"},
        {"xml_sha256": "a" * 63},
        {"document_type": "other"},
    ):
        with pytest.raises(ValueError, match="RI223 notice identity"):
            metadata_for_notice(replace(n, **kwargs))
