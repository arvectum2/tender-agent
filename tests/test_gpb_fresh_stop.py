"""Fresh GEH admission must respect STOP until first dispatch."""
import json
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.research import import_gpb_geh_snapshots as source
from scripts.research import ingest_verified_geh_snapshot as fresh
from scripts.research import geh_ta_backup as source_binding


@pytest.mark.parametrize("mode", ["gate", "backup", "payload", "inflight", "inflight_cleared", "after_dispatch", "none"])
def test_stop_boundary(tmp_path, monkeypatch, mode):
    snapshot = tmp_path / "parallel-sources/geh-active-refresh-20251201T000000Z"
    snapshot.mkdir(parents=True)
    run = tmp_path / "runner"
    run.mkdir()
    stop = run / "STOP"
    entry = {"observation": {"external_id": "etp:42", "content_hash": "synthetic"}}
    (snapshot / "capture-status.json").write_text(json.dumps(
        {"expected_pages": 1, "verified_pages": 1, "complete": True}))
    (snapshot / "gpb-geh-section-receipts.json").write_text(json.dumps(
        [{"current_page": 1, "advertised_last_page": 1}]))
    (snapshot / "verified-active-plan.json").write_text(json.dumps([entry], ensure_ascii=False, indent=2))
    monkeypatch.setattr(fresh, "ROOT", tmp_path)
    monkeypatch.setattr(fresh, "RUN", run)
    monkeypatch.setattr(fresh, "GPB", Path(__file__).resolve().parents[1])
    monkeypatch.setattr(source, "replay", lambda *a: [entry])
    monkeypatch.setattr(source, "normalize", lambda e: e["observation"])
    monkeypatch.setattr(fresh, "locks", lambda: SimpleNamespace(
        source_guard=lambda *a: nullcontext(), backup_guard=lambda *a: nullcontext()))
    monkeypatch.setattr(fresh.shutil, "disk_usage", lambda *a: SimpleNamespace(free=20*1024**3))
    calls = []
    monkeypatch.setattr(fresh, "bound_ids", lambda binding: {"etp:42": "synthetic"} if calls else {})
    monkeypatch.setattr(source_binding, "binding_from_environment", lambda: source_binding.SourceBinding("42","123456789","a"*64))
    monkeypatch.setattr(source_binding, "verify_source", lambda binding: None)

    def backup(*a):
        if mode == "backup":
            stop.touch()
        return {"sha256": "b"*64}

    monkeypatch.setattr(source_binding, "backup_ta_source", backup)
    original_sha = fresh.sha

    def sha(path):
        digest = original_sha(path)
        if mode == "payload" and path.name == "new-only.json":
            stop.touch()
        return digest

    monkeypatch.setattr(fresh, "sha", sha)

    original_atomic = fresh.atomic

    def atomic(path, obj):
        original_atomic(path, obj)
        if mode in {"inflight", "inflight_cleared"} and obj.get("inflight"):
            stop.touch()
        if mode == "inflight_cleared" and obj.get("stage") == "stopped_before_dispatch":
            stop.unlink(missing_ok=True)

    monkeypatch.setattr(fresh, "atomic", atomic)

    def cmd(args, **kw):
        if "scripts.market_intelligence.backup_pq_postgres" in args:
            return b'{"sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}'
        if "scripts.market_intelligence.verify_internal_runtime" in args:
            if mode == "gate":
                stop.touch()
            return json.dumps({"status": "pass", "backup": {"sha256": "a"*64},
                               "postgresql_mutated_by_preflight": False}).encode()
        calls.append("import")
        if mode == "after_dispatch":
            stop.touch()
        return json.dumps({"inserted": int(len(calls) == 1), "verified": 1}).encode()

    monkeypatch.setattr(fresh, "cmd", cmd)
    if mode in {"gate", "backup", "payload", "inflight", "inflight_cleared"}:
        with pytest.raises(OSError, match="STOP"):
            fresh.process(snapshot)
        assert not calls
    else:
        fresh.process(snapshot)
        assert calls == ["import", "import"]
    saved = json.loads((snapshot / "guarded-ingest/state.json").read_text())
    assert not saved.get("inflight")
    assert saved["status"] == ("blocked" if mode in {"gate", "backup", "payload", "inflight", "inflight_cleared"} else "completed")
