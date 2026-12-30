"""Exercise stock source-to-inventory handoff on synthetic archives only."""

import json
from datetime import UTC, date, datetime

import pytest

from src.modules.daily_tender_run.soap_discovery.archive_acquisition_plan import (
    ArchivedControl,
    archive_acquisition_plan,
)
from src.modules.daily_tender_run.soap_discovery.archive_document_inventory import (
    inventory_from_notice,
)
from src.modules.daily_tender_run.soap_discovery.full_screen import export_screened
from src.modules.daily_tender_run.soap_discovery.soap_catalog import (
    SliceKey,
    scan_slice,
)
from tests.soap_discovery.test_archive_document_inventory import ref44, sha
from tests.soap_discovery.test_owner_active_shortlist import FixtureQueue, buyer44
from tests.soap_discovery.test_soap_projection import archive

KEY = SliceKey("PRIZ", "77", date(2026, 12, 29), "epNotificationEF2020")
NOW = datetime(2026, 12, 30, 10, tzinfo=UTC)


def test_one_observed_moscow_notice_inventory_is_not_admitted_for_download(tmp_path):
    raw = (
        buyer44(ref44(), "Fixture buyer")
        .replace(b"2026-12-06", b"2026-12-29")
        .replace(b"2026-12-20", b"2027-01-11")
        .replace(b"125.50", b"120000")
    )
    blob = archive([("notice.xml", raw)])
    (notice,) = scan_slice(blob, sha(blob), KEY)
    q = FixtureQueue(tmp_path / "queue", {KEY: (notice,)})
    report = export_screened(
        q, (KEY,), ("arvectum-it",), now=NOW, output=tmp_path / "report"
    )
    shortlist = (tmp_path / "report/active-shortlist.jsonl").read_bytes()
    assert report["active_shortlist"]["sha256"] == sha(shortlist)
    candidate = json.loads(shortlist)
    assert candidate["registry_number"] == notice.registry
    assert candidate["revision"] == notice.version
    assert candidate["notice_sha256"] == notice.xml_sha256 == sha(raw)
    assert candidate["official_live_status"] == candidate["eligibility"] == "UNVERIFIED"
    inv = inventory_from_notice(
        raw,
        law=notice.law,
        registry=notice.registry,
        edition=notice.version,
        held_notice_sha256=notice.xml_sha256,
        document_type=notice.document_type,
    )
    plan = archive_acquisition_plan(
        (ArchivedControl(inv, (), notice.archive_sha256, "a" * 64, notice.member),),
        seed_sha256="b" * 64,
        availability_sha256="c" * 64,
    )
    assert plan["cases"][0]["census"]["declared"] == 1
    assert plan["cases"][0]["census"]["verified_local"] == 0
    assert plan["cases"][0]["census"]["unconfirmed"] == 1
    assert len(plan["conditional_batches"]) == 1
    assert not plan["execution_enabled"] and plan["admitted_request_cap"] == 0
    # Proof of the notice is not proof of the attachment, and never legal current status.
    with pytest.raises(ValueError):
        inventory_from_notice(
            raw.replace(b"scope.pdf", b"changed.pdf"),
            law=notice.law,
            registry=notice.registry,
            edition=notice.version,
            held_notice_sha256=notice.xml_sha256,
            document_type=notice.document_type,
        )


def test_listing_or_absent_archives_not_evidence_of_empty_procurement_market(tmp_path):
    q = FixtureQueue(tmp_path / "queue", {})
    report = export_screened(
        q, (KEY,), ("arvectum-it",), now=NOW, output=tmp_path / "report"
    )
    assert report["status"] == "PARTIAL_OR_REVIEW"
    assert report["profile_coverage"]["profiles"]["arvectum-it"]["counts"] is None
    assert (
        not report["current_market_complete"]
        and not report["cancellation_scope_verified"]
    )
    assert (tmp_path / "report/active-shortlist.jsonl").read_bytes() == b""
