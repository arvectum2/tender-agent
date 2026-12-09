import json
from datetime import timedelta

import pytest

from src.modules.daily_tender_run.soap_discovery.backlog import inspect, load_plan, tick
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    Store,
    ident,
    js,
    put,
)
from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

from .test_launcher import launcher
from .test_runner import AGE, NOW, fake_launch, gov
from .test_soap_catalog import K2, K, evidence


@pytest.fixture
def root(tmp_path):
    r = tmp_path.resolve() / "runner"
    r.mkdir(mode=0o700)
    (r / "scratch").mkdir(mode=0o700)
    Store.create(r / "store")
    put(r / "cycle.lock", b"")
    return r


def plan(root, **kw):
    p = {
        "schema": 1,
        "first_day": "2026-12-06",
        "last_day": "2026-12-12",
        "regions": ["77", "78"],
        "document_types": ["epNotificationEF2020", "purchaseNotice"],
    }
    p.update(kw)
    raw = js(p)
    put(root / "plan.json", raw)
    return digest(raw)


def forbidden(*a, **kw):
    pytest.fail("unexpected cycle")


def test_rollover_preserves_missing_and_order(root):
    sha = plan(root)
    a, next_a = inspect(root, sha, now=NOW)
    assert len(a["missing"]) == 4 and len(a["not_due"]) == 24
    b, next_b = inspect(root, sha, now=NOW + timedelta(days=1))
    assert len(b["missing"]) == 8 and next_b[:4] == next_a
    assert set(a["missing"]) <= set(b["missing"]) and not b["current_market_complete"]


def test_restart_advances_after_success(root):
    sha = plan(root)
    store = Store(root / "store")
    assert store.admit(K, evidence(), now=NOW, max_age=AGE)
    _a, eligible = inspect(root, sha, now=NOW)
    assert K not in eligible and eligible[0] == K2
    with store.locked():
        store.begin(K2, NOW)
    b, eligible = inspect(root, sha, now=NOW + timedelta(days=1))
    assert (
        ident(K2) in b["review"] and K2 not in eligible and eligible[0].region == "78"
    )


def test_stale_not_replayed(root):
    sha = plan(root)
    Store(root / "store").admit(K, evidence(), now=NOW, max_age=AGE)
    a, eligible = inspect(root, sha, now=NOW + timedelta(days=3))
    assert ident(K) in a["review"] and K not in eligible


def test_window_end_retains_gaps_no_collection(root):
    sha = plan(root)
    a = tick(
        root,
        sha,
        clock=lambda: NOW + timedelta(days=8),
        governor=gov,
        collect=True,
        cycle=forbidden,
    )
    assert (
        a["window_ended"]
        and len(a["missing"]) == 28
        and not a["next"]
        and a["status"] == "HOLD"
    )


def test_dry_read_only(root):
    sha = plan(root)
    a = tick(root, sha, clock=lambda: NOW, cycle=forbidden)
    assert (
        a["cycle"] is None
        and len(a["missing"]) == 4
        and not list((root / "store/cells").iterdir())
    )


def test_future_intent_clock_conflict(root):
    sha = plan(root)
    k = SliceKey("PRIZ", "77", K.day + timedelta(days=1))
    st = Store(root / "store")
    with st.locked():
        st.begin(k, NOW + timedelta(days=1))
    a = tick(root, sha, clock=lambda: NOW, governor=gov, collect=True, cycle=forbidden)
    assert ident(k) in a["review"] and ident(k) not in a["not_due"] and not a["next"]


def test_plan_pin(root):
    sha = plan(root)
    p = root / "plan.json"
    p.write_bytes(p.read_bytes() + b" ")
    with pytest.raises(CollectionHold, match="plan_identity"):
        tick(root, sha, clock=lambda: NOW, collect=True, governor=gov, cycle=forbidden)


@pytest.mark.parametrize(
    "bad",
    [
        {"schema": True},
        {"last_day": "2026-12-13"},
        {"first_day": "20261206"},
        {"regions": ["77", "77"]},
        {"regions": ["77", "78", "50"]},
        {"document_types": ["epNotificationCancel"]},
        {"document_types": []},
        {"extra": True},
    ],
)
def test_bad_plan(root, bad):
    sha = plan(root, **bad)
    with pytest.raises(ValueError):
        load_plan(root, sha)


def test_tick_actual_runner_selection(root, monkeypatch):
    from src.modules.daily_tender_run.soap_discovery import runner

    sha = plan(root)
    monkeypatch.setattr(runner, "disk_admitted", lambda r: True)

    def cycle(*a, **kw):
        return runner.run_cycle(*a, **kw, launch=fake_launch)

    a = tick(
        root, sha, clock=lambda: NOW, collect=True, governor=gov, budget=1, cycle=cycle
    )
    assert (
        a["cycle"]["attempts"] == 1
        and a["verified"] == [ident(K)]
        and a["next"][0] == ident(K2)
    )


def test_cli_plan_default_no_network(root, capsys):
    sha = plan(root)
    assert launcher.main(["--store-root", str(root), "--plan-sha256", sha]) == 20
    r = json.loads(capsys.readouterr().out)
    assert r["cycle"] is None and r["plan_sha256"] == sha and r["status"] == "HOLD"
    assert not list((root / "store/cells").iterdir())


def test_cli_rejects_mixed_scope(root, capsys):
    sha = plan(root)
    assert (
        launcher.main(
            ["--store-root", str(root), "--plan-sha256", sha, "--region", "77"]
        )
        == 20
    )
    assert json.loads(capsys.readouterr().out)["reason"] == "INPUT_OR_EVIDENCE_REVIEW"
