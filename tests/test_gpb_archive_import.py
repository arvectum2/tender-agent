import pytest

from scripts.research.import_gpb_archive_observations import separate


def test_skip_old_identity_without_changing_observation(monkeypatch):
    monkeypatch.setattr("scripts.research.import_gpb_archive_observations.normalize", lambda e: e)
    entries = [{"external_id": "etp:1", "content_hash": "new"},
               {"external_id": "etp:2", "content_hash": "same"},
               {"external_id": "etp:3", "content_hash": "unique"}]
    novel, replay, changed = separate(entries, {"etp:1": "prior", "etp:2": "same"})
    assert novel == [entries[2]]
    assert replay == ["etp:2"]
    assert changed == [{"external_id": "etp:1", "prior_hash": "prior", "incoming_hash": "new"}]
    with pytest.raises(ValueError, match="repeated"):
        separate(entries + [entries[0]], {})


@pytest.mark.parametrize("variant", ["different", "mutated", "missing_flag", "valid"])
def test_archive_import_requires_exact_fresh_mi_gate(tmp_path, monkeypatch, variant):
    import json
    from types import SimpleNamespace

    from scripts.research import run_gpb_archive_import as m

    archive, out, runtime = (tmp_path / x for x in ("archive", "out", "runtime"))
    for folder in (archive, out, runtime):
        folder.mkdir()
    month = "2025-01"
    (archive / "state.json").write_text(json.dumps({month: {"status": "verified_complete"}}))
    monkeypatch.setattr(m, "prepare", lambda *a: {"accepted": []})
    monkeypatch.setattr(m, "source_running", lambda *a: False)
    monkeypatch.setattr(m, "db_code", lambda *a: "synthetic")
    monkeypatch.setattr(m.shutil, "disk_usage", lambda *a: SimpleNamespace(free=20*1024**3))
    calls = []
    gate = {"status": "pass", "backup": {"sha256": "a"*64}, "postgresql_mutated_by_preflight": False}
    if variant == "different":
        gate["backup"]["sha256"] = "b"*64
    if variant == "mutated":
        gate["postgresql_mutated_by_preflight"] = True
    if variant == "missing_flag":
        del gate["postgresql_mutated_by_preflight"]

    def command(args, *a):
        if "scripts.market_intelligence.backup_pq_postgres" in args:
            return json.dumps({"sha256": "a"*64}).encode()
        if "scripts.market_intelligence.verify_internal_runtime" in args:
            return json.dumps(gate).encode()
        calls.append("import")
        return json.dumps({"inserted": 0, "before": 1, "after": 1}).encode()

    monkeypatch.setattr(m, "command", command)
    monkeypatch.setattr(m, "backup_ta", lambda *a: {"sha256": "c"*64})
    state = {"status": "new", "imported_months": []}
    if variant == "valid":
        m.execute(archive, runtime, tmp_path, tmp_path, out, state)
        assert calls == ["import", "import"]
        assert state["status"] == "finished"
    else:
        with pytest.raises((RuntimeError, ValueError), match="gate|backup"):
            m.execute(archive, runtime, tmp_path, tmp_path, out, state)
        assert not calls and not state.get("inflight")
