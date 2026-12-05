import pytest

from scripts.research.run_gpb_archive_details import select


def test_selection_never_overlaps_prior_queue_or_seen():
    q={"candidates":[{"external_id":str(x)} for x in range(6)]}
    assert select(q,{"0","3"},{"1"},2)==[{"external_id":"2"},{"external_id":"4"}]


@pytest.mark.parametrize("stop_on", ["refresh", "details", "protocols"])
def test_archive_detail_lane_does_not_dispatch_after_stop(tmp_path, monkeypatch, stop_on):
    from types import SimpleNamespace

    from scripts.research import run_gpb_archive_details as m

    (tmp_path / "parallel-sources/geh-deadline-archive").mkdir(parents=True)
    r = m.ArchiveRunner(tmp_path, tmp_path, tmp_path)
    r.update(m.LANE, status="running")
    for name in ("receipts.json", "document-pilot-receipts.json"):
        m.atomic(r.output / name, [])
    calls = []
    def stage(name, result):
        def run(*args):
            calls.append(name)
            if name == stop_on:
                (r.run / "STOP").touch()
            return result
        return run
    monkeypatch.setattr(r, "refresh", stage("refresh", {}))
    monkeypatch.setattr(r, "capture_details", stage("details", 1))
    monkeypatch.setattr(r, "capture_protocols", stage("protocols", 1))
    monkeypatch.setattr(r, "sync", stage("sync", None))
    monkeypatch.setattr(m.shutil, "disk_usage", lambda *a: SimpleNamespace(free=20*1024**3))
    monkeypatch.setattr(m.time, "sleep", lambda *a: None)
    r.lane()
    order = ["refresh", "details", "protocols"]
    assert calls == order[:order.index(stop_on)+1]
    assert r.state["lanes"][m.LANE]["status"] == "stopped"


@pytest.mark.parametrize("parent_stop", [False, True])
def test_recovery_preexisting_stop_prevents_sync(tmp_path, monkeypatch, parent_stop):
    from scripts.research import resume_gpb_blocked_lane as m

    parent = tmp_path / "autonomous-runner"
    parent.mkdir()
    m.atomic(parent / "state.json", {"lanes": {"gpb": {"status": "blocked", "error": m.EXPECTED_ERROR}}})
    r = m.Recovery(tmp_path, tmp_path, tmp_path)
    r.update("gpb", status="running")
    (parent if parent_stop else r.run).joinpath("STOP").touch()
    calls = []
    monkeypatch.setattr(r, "gpb_sync", lambda stage: calls.append(stage))
    r.lane()
    assert not calls
    assert r.state["lanes"]["gpb"]["status"] == "stopped"
