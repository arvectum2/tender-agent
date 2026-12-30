"""Cross-law archived-control readiness with no synthetic PASS for the live flow."""

import hashlib
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from src.modules.owner_manual_register.analysis_catalog import load_catalog_version
from src.modules.owner_manual_register.archive_catalog_readiness import (
    ArchiveControl,
    archive_catalog_readiness,
)
from tests.soap_discovery.test_soap_projection import xml44, xml223

AT = datetime(2026, 12, 30, 18, tzinfo=UTC)
CATALOG = load_catalog_version("1.2.0")


def control(xml, law="44fz"):
    return ArchiveControl(
        xml,
        law,
        "0123456789012345678" if law == "44fz" else "32612345678",
        1,
        "epNotificationEF2020" if law == "44fz" else "purchaseNotice",
        "a" * 64,
        "notice.xml",
        hashlib.sha256(xml).hexdigest(),
        AT,
    )


def run(xml, law="44fz"):
    return archive_catalog_readiness(control(xml, law), catalog=CATALOG, checked_at=AT)


def test_44_exact_and_no_full_claim():
    r = run(xml44())
    f = r["fields"]
    assert f["procedure.number"]["value"] == "0123456789012345678"
    assert f["procedure.deadline_at"]["value"] == "2026-12-20T05:30:00Z"
    assert f["economics.nmc"]["value"] == {"minor": 12550, "currency": "RUB"}
    assert f["customer.name"]["state"] == "SOURCE_BUYER_MISSING_OR_AMBIGUOUS"
    for fid in ("procedure.deadline_at", "economics.nmc"):
        assert all(
            hashlib.sha256(e["excerpt"].encode()).hexdigest() == e["text_sha256"]
            for e in f[fid]["source_excerpts"]
        )
    assert not r["full_document_extraction_verified"]
    assert not r["saved_card_verified"]
    assert not r["mutation_performed"]
    assert set(r["unresolved_document_fields"].values()) == {
        "REQUIRED_DOCUMENT_COVERAGE_UNVERIFIED"
    }


def test_223_local_clock_is_not_utc():
    f = run(xml223(), "223fz")["fields"]
    assert f["economics.nmc"]["value"] == {"minor": 20000, "currency": "RUB"}
    for k in ("procedure.published_at", "procedure.deadline_at"):
        assert f[k]["state"] == "EXPLICIT_TIMEZONE_REQUIRED"
        assert f[k]["value"] is None and f[k]["source_excerpts"]


def test_223_explicit_offset_can_be_normalized():
    f = run(xml223().replace(b"T10:30:00", b"T10:30:00+03:00"), "223fz")["fields"]
    assert f["procedure.deadline_at"]["value"] == "2026-12-20T07:30:00Z"


def test_223_absent_deadline_is_not_absence_of_requirement():
    f = run(
        xml223().replace(
            b"<submissionCloseDateTime>2026-12-20T10:30:00</submissionCloseDateTime>",
            b"",
        ),
        "223fz",
    )["fields"]
    assert f["procedure.deadline_at"]["state"] == "SOURCE_DATE_UNAVAILABLE"


def test_223_multilot_holds_price():
    f = run(xml223(True), "223fz")["fields"]
    assert f["economics.nmc"]["state"] == "LOT_SCOPE_NOT_SINGLE"
    assert f["economics.nmc"]["value"] is None


def test_unsupported_currency_and_fraction_and_malformed_date():
    assert (
        run(xml44(currency="USD"))["fields"]["economics.nmc"]["state"]
        == "SOURCE_CURRENCY_UNSUPPORTED"
    )
    assert (
        run(xml44().replace(b"125.50", b"125.501"))["fields"]["economics.nmc"]["state"]
        == "CATALOG_MONEY_PRECISION_OR_RANGE_UNSUPPORTED"
    )
    f = run(xml44(published="invalid"))["fields"]
    assert f["procedure.published_at"]["state"] == "SOURCE_DATE_FORMAT_UNSUPPORTED"


@pytest.mark.parametrize(
    "changes",
    [
        {"edition": 2},
        {"procedure_id": "1123456789012345678"},
        {"xml_sha256": "b" * 64},
        {"law": "223fz"},
        {"observed_at": datetime(2027, 1, 1, tzinfo=UTC)},
    ],
)
def test_wrong_pin_scope_clock_held(changes):
    with pytest.raises(ValueError):
        archive_catalog_readiness(
            replace(control(xml44()), **changes), catalog=CATALOG, checked_at=AT
        )


def test_223_buyer_witness():
    s = xml223().replace(
        b"<lots>",
        b'<customer><mainInfo xmlns="http://zakupki.gov.ru/223fz/types/1"><fullName>TEST BUYER</fullName></mainInfo></customer><lots>',
    )
    f = run(s, "223fz")["fields"]["customer.name"]
    assert f["value"] == "TEST BUYER"
    assert f["source_excerpts"][0]["locator"].endswith(
        "/customer[1]/mainInfo[1]/fullName[1]"
    )


@pytest.mark.parametrize(
    "published", ["2027-01-01T00:00:01+00:00", "2026-12-30T21:00:00.000001+03:00"]
)
def test_publication_after_archive_observation_is_held(published):
    row = run(xml44(published=published))["fields"]["procedure.published_at"]
    assert row["state"] == "PUBLICATION_AFTER_ARCHIVE_OBSERVATION"
    assert row["value"] is None
    assert row["source_excerpts"][0]["excerpt"] == published
    assert (
        row["source_excerpts"][0]["text_sha256"]
        == hashlib.sha256(published.encode()).hexdigest()
    )


def test_publication_equal_to_observation_is_valid_and_older_deadline_not_rejected():
    rows = run(xml44(published="2026-12-30T21:00:00+03:00"))["fields"]
    assert rows["procedure.published_at"]["value"] == AT.isoformat().replace(
        "+00:00", "Z"
    )
    # Edition publication may postdate the earlier archived deadline; no live implication.
    assert rows["procedure.deadline_at"]["value"] == "2026-12-20T05:30:00Z"


def test_223_explicit_future_publication_is_held_but_naive_stays_unresolved():
    baseline = xml223()
    future = baseline.replace(b"2026-12-06T09:00:00", b"2027-01-01T00:00:00Z")
    assert (
        run(future, "223fz")["fields"]["procedure.published_at"]["state"]
        == "PUBLICATION_AFTER_ARCHIVE_OBSERVATION"
    )
    assert (
        run(baseline, "223fz")["fields"]["procedure.published_at"]["state"]
        == "EXPLICIT_TIMEZONE_REQUIRED"
    )
