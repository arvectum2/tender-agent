"""Strict DP receipt identity at queue and lineage boundaries."""
import json

import pytest

from scripts.research.link_sibur_member_index import local_index, verify_dp
from scripts.research.process_sibur_document_batch import known_indexed_sources
from tests.test_sibur_queue_ready_receipts import add_reconciled_fixture

H = "a" * 64


def receipt(h=H, **changes):
    return {
        "canonical_uri": "content-sha256://" + h,
        "collection_id": "tender-agent:sibur-public-research",
        "extraction_status": "extracted",
        "resource_id": "resource",
        "document_id": "document",
        "chunks": 1,
        "embeddings": 1,
        **changes,
    }


@pytest.mark.parametrize("changes", [
    {"embeddings": True},
    {"resource_id": 42},
    {"document_id": True},
    {"resource_id": " "},
])
def test_lineage_receipt_requires_exact_types(changes):
    with pytest.raises(ValueError):
        verify_dp(H, receipt(**changes))


@pytest.mark.parametrize("reader", [local_index, known_indexed_sources])
@pytest.mark.parametrize("kind", ["missing_result", "bool_embedding", "wrong_uri", "wrong_filename"])
def test_invalid_persistent_receipt_never_suppresses_work(tmp_path, reader, kind):
    add_reconciled_fixture(tmp_path)
    name = "persistent-pilot-" + H[:12] + ".json"
    data = {"source_sha256": H, "result": receipt()}
    if kind == "missing_result":
        del data["result"]
    elif kind == "bool_embedding":
        data["result"]["embeddings"] = True
    elif kind == "wrong_uri":
        data["result"]["canonical_uri"] = "content-sha256://" + "b" * 64
    else:
        name = "persistent-pilot-" + "b" * 12 + ".json"
    (tmp_path / name).write_text(json.dumps(data))
    with pytest.raises(ValueError):
        reader(tmp_path)


def test_supplied_index_cannot_bypass_receipt_validation(tmp_path):
    with pytest.raises(ValueError):
        known_indexed_sources(tmp_path, {H: receipt(embeddings=True)})


def test_valid_receipt_still_reused(tmp_path):
    recovered = add_reconciled_fixture(tmp_path)
    (tmp_path / ("persistent-pilot-" + H[:12] + ".json")).write_text(
        json.dumps({"source_sha256": H, "result": receipt()}))
    assert local_index(tmp_path)[H] == receipt()
    assert known_indexed_sources(tmp_path) == {H, recovered}
