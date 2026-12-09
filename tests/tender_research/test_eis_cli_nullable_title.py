"""Collection display must not fail after a valid seed was written."""

import json
from argparse import Namespace
from unittest.mock import Mock

import pytest

from src.tender_research import cli
from src.tender_research.providers.public_44fz_search import (
    Public44FzSearchProvider,
    PublicTenderSearchItem,
    PublicTenderSearchPage,
)


@pytest.mark.parametrize(
    "law,number,provider_name",
    [
        ("44fz", "0123456789012345678", "Public44FzSearchProvider"),
        ("223fz", "32600000001", "Public223FzSearchProvider"),
    ],
)
@pytest.mark.parametrize("title", [None, "", "synthetic title"])
def test_collect_nullable_title(
    law, number, provider_name, title, monkeypatch, tmp_path, capsys
):
    provider = Mock()
    provider.search_pages.return_value = [
        PublicTenderSearchPage(
            items=[
                PublicTenderSearchItem(
                    registry_number=number, law_type=law, title=title
                )
            ]
        )
    ]
    provider.extract_registry_numbers.side_effect = (
        Public44FzSearchProvider.extract_registry_numbers
    )
    monkeypatch.setattr(cli, provider_name, Mock(return_value=provider))
    output = tmp_path / "seed.json"
    cli.cmd_collect_registry_numbers(
        Namespace(
            law_type=law,
            timeout=1,
            delay=1,
            use_proxy=False,
            days_back=1,
            output=str(output),
            limit=1,
            page_size=1,
        )
    )
    item = json.loads(output.read_text())["items"][0]
    assert item["title"] == title and item["registry_number"] == number
    captured = capsys.readouterr().out
    assert "collect-registry-numbers complete:" in captured and number in captured
    if title:
        assert title in captured
