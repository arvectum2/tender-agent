import hashlib
import json

import pytest

from scripts.research.refresh_sibur_archive_index import approved_queue, candidates, merge
from scripts.research.prepare_sibur_archive_index import prepare
from tests.test_sibur_archive_index_bridge import fixture


def test_committed_only_and_deduplicated_refresh(tmp_path):
    q, db, sha, target = fixture(tmp_path)
    priorities = {"1/1": {"p0": True, "project_ids": ["AGHK"]}}
    selected = candidates(tmp_path, priorities, db, set())
    assert selected["candidate_count"] == 1
    new = prepare(selected, tmp_path, db, set())
    assert new["counts"]["ready"] == 1
    assert candidates(tmp_path, priorities, db, {sha})["rows"] == []
    assert candidates(tmp_path, priorities, [], set())["rows"] == []
    assert candidates(tmp_path, {}, db, set())["rows"] == []
    old = {"schema": "sibur_archive_index_bridge_v1", "ready": [], "review": []}
    result = merge(old, new, set(), {})
    assert result["ready"] == new["ready"]
    assert old["ready"] == []
    with pytest.raises(ValueError, match="duplicate"):
        merge(result, new, set(), {})
    with pytest.raises(ValueError, match="duplicate"):
        merge(old, new, {sha}, {})


def test_queue_is_pinned_to_checkpoint(tmp_path):
    p = tmp_path / "commercial-outcome-queue-v35.json"
    p.write_text("{}")
    h = hashlib.sha256(p.read_bytes()).hexdigest()
    c = tmp_path / "checkpoint.yaml"
    c.write_text(f"    {p.name}: {h}\n")
    (tmp_path / "commercial-outcome-queue-v99.json").write_text("unverified")
    assert approved_queue(c, tmp_path) == (p, h)
    p.write_text("changed")
    with pytest.raises(ValueError, match="digest mismatch"):
        approved_queue(c, tmp_path)


def test_limits_and_unreconciled_identity(tmp_path):
    q, db, sha, target = fixture(tmp_path)
    with pytest.raises(ValueError, match="bound"):
        candidates(tmp_path, {}, db, set(), 161)
    db[0]["raw_meta"]["dp_index"] = {"unexpected": True}
    with pytest.raises(ValueError, match="unreconciled"):
        candidates(tmp_path, {"1/1": {"p0": True}}, db, set())
