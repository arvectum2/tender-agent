"""A source restriction after a successful page must not admit more requests."""

from argparse import Namespace
from unittest.mock import Mock

import pytest

from src.tender_research import cli
from src.tender_research.config import TenderResearchConfig
from src.tender_research.eis_access import AccessReason, observe
from src.tender_research.pipeline import TenderResearchPipeline
from src.tender_research.providers.public_44fz_search import (
    PublicSearchStatus,
    PublicTenderSearchItem,
    PublicTenderSearchPage,
)
from src.tender_research.registry_discovery import RegistryNumberDiscovery


@pytest.mark.parametrize("law", ["44fz", "223fz"])
@pytest.mark.parametrize(
    "status,reason,code",
    [
        ("blocked", AccessReason.HTTP_429, 429),
        ("blocked", AccessReason.HTTP_403, 403),
        ("bad_gateway", AccessReason.HTTP_503, 503),
        ("timeout", AccessReason.TIMEOUT, None),
    ],
)
def test_partial_discovery_retains_evidence_and_never_ingests(
    law, status, reason, code, monkeypatch, tmp_path
):
    number = "0123456789012345678" if law == "44fz" else "32600000001"
    obs = observe(
        reason, channel="public_http", stage="search", status=code, retry_after="60"
    )
    pages = [
        PublicTenderSearchPage(
            items=[PublicTenderSearchItem(registry_number=number, law_type=law)],
            page=1,
            has_next=True,
        ),
        PublicTenderSearchPage(
            page=2, status=status, error=reason.value, access_failure=obs
        ),
    ]
    d = RegistryNumberDiscovery(config=TenderResearchConfig(data_dir=str(tmp_path)))
    provider = d._public_provider if law == "44fz" else d._public_223fz_provider
    monkeypatch.setattr(provider, "search_pages", Mock(return_value=pages))
    source = f"external_public_{law}"
    r = d.discover(source=source, days_back=1, limit=100)
    assert (
        r.coverage_incomplete
        and r.network_status == status
        and r.access_failures == [obs]
    )
    assert [x.registry_number for x in r.numbers] == [number] and r.errors
    pipeline = object.__new__(TenderResearchPipeline)
    pipeline.discover_registry_numbers = Mock(return_value=r)
    pipeline._ingest_discovered_tender = Mock(
        side_effect=AssertionError("unexpected ingest")
    )
    assert pipeline.run_discovered_batch(source=source) == []
    summary = pipeline.last_discovered_batch_summary
    assert (
        summary["coverage_incomplete"]
        and summary["pending_registry_numbers"] == [number]
        and summary["access_failures"] == [obs]
    )
    assert summary["ingest_attempts"] == 0
    pipeline._ingest_discovered_tender.assert_not_called()


def test_auto_does_not_replace_typed_refusal_with_seed_or_demo(monkeypatch, tmp_path):
    obs = observe(
        AccessReason.HTTP_403, channel="public_http", stage="search", status=403
    )
    d = RegistryNumberDiscovery(
        config=TenderResearchConfig(
            eis_mode="demo", allow_demo_discovery=True, data_dir=str(tmp_path)
        )
    )
    monkeypatch.setattr(
        d._public_provider,
        "search_pages",
        Mock(
            return_value=[PublicTenderSearchPage(status="blocked", access_failure=obs)]
        ),
    )
    monkeypatch.setattr(d, "_seed_file", Mock(side_effect=AssertionError("fallback")))
    monkeypatch.setattr(
        d, "_demo_discover", Mock(side_effect=AssertionError("fallback"))
    )
    r = d.discover(source="auto", days_back=1, limit=30)
    assert (
        r.coverage_incomplete
        and r.network_status == "blocked"
        and r.access_failures == [obs]
        and not r.numbers
    )
    d._seed_file.assert_not_called()
    d._demo_discover.assert_not_called()


def test_collection_cli_keeps_output_on_later_refusal(monkeypatch, tmp_path, capsys):
    output = tmp_path / "seed.json"
    output.write_text("previous valid output")
    obs = observe(
        AccessReason.HTTP_429,
        channel="public_http",
        stage="search",
        status=429,
        retry_after="180",
    )
    provider = Mock()
    provider.search_pages.return_value = [
        PublicTenderSearchPage(
            items=[PublicTenderSearchItem(registry_number="0123456789012345678")],
            has_next=True,
        ),
        PublicTenderSearchPage(page=2, status="blocked", access_failure=obs),
    ]
    monkeypatch.setattr(cli, "Public44FzSearchProvider", Mock(return_value=provider))
    cli.cmd_collect_registry_numbers(
        Namespace(
            law_type="44fz",
            timeout=1,
            delay=1,
            use_proxy=False,
            days_back=1,
            output=str(output),
            limit=2,
            page_size=1,
        )
    )
    captured = capsys.readouterr().out
    assert (
        "incomplete" in captured
        and "http_429" in captured
        and "pending_registry_number: 0123456789012345678" in captured
    )
    assert output.read_text() == "previous valid output"
    provider.extract_registry_numbers.assert_not_called()


def test_success_and_structural_empty_controls(tmp_path, monkeypatch):
    d = RegistryNumberDiscovery(config=TenderResearchConfig(data_dir=str(tmp_path)))
    for page in [
        PublicTenderSearchPage(status=PublicSearchStatus.EMPTY),
        PublicTenderSearchPage(
            items=[PublicTenderSearchItem(registry_number="0123456789012345678")]
        ),
    ]:
        monkeypatch.setattr(
            d._public_provider, "search_pages", Mock(return_value=[page])
        )
        r = d.discover(source="external_public_44fz", days_back=1, limit=10)
        assert (
            not r.coverage_incomplete
            and not r.access_failures
            and r.network_status == page.status
        )


@pytest.mark.parametrize(
    "pages",
    [
        [],
        [PublicTenderSearchPage(status="blocked")],
        [PublicTenderSearchPage(status="success", access_failure={})],
    ],
)
def test_missing_or_untyped_interruption_stops_auto(monkeypatch, tmp_path, pages):
    d = RegistryNumberDiscovery(
        config=TenderResearchConfig(allow_demo_discovery=True, data_dir=str(tmp_path))
    )
    monkeypatch.setattr(d._public_provider, "search_pages", Mock(return_value=pages))
    monkeypatch.setattr(
        d, "_seed_file", Mock(side_effect=AssertionError("unexpected fallback"))
    )
    monkeypatch.setattr(
        d, "_demo_discover", Mock(side_effect=AssertionError("unexpected fallback"))
    )
    result = d.discover(source="auto", days_back=1, limit=10)
    assert result.coverage_incomplete and not result.numbers
    d._seed_file.assert_not_called()
    d._demo_discover.assert_not_called()
