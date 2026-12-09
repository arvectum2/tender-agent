import importlib.util
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from src.modules.daily_tender_run.soap_discovery import runner
from src.modules.daily_tender_run.soap_discovery.cancellation import PURCHASE
from src.modules.daily_tender_run.soap_discovery.resumable import Store, ident, put

from .test_runner import AGE, NOW, fake_launch, gov
from .test_soap_catalog import K2, K, evidence

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/run_soap_discovery_preview.py"
spec = importlib.util.spec_from_file_location("soap_launcher_fixture", SCRIPT)
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


@pytest.fixture
def root(tmp_path):
    r = tmp_path.resolve() / "runner"
    r.mkdir(mode=0o700)
    (r / "scratch").mkdir(mode=0o700)
    Store.create(r / "store")
    put(r / "cycle.lock", b"")
    return r


def test_scope_and_boundary():
    assert len(launcher.scope(NOW, ("77", "78"))) == 8
    assert len(launcher.scope(NOW, ("77", "78"), include_events=True)) == 12
    assert launcher.scope(NOW, ("77",), types=("epNotificationEF2020",)) == (K,)
    at = datetime(2026, 12, 7, 22, tzinfo=UTC)
    assert all(k.day == K.day for k in launcher.scope(at, ("77",)))
    with pytest.raises(ValueError):
        launcher.scope(at, ("77",), at.date())


@pytest.mark.parametrize(
    "regions,types,events",
    [
        (("77", "77"), None, False),
        (("77", "78", "50"), None, True),
        (("77",), (PURCHASE,), False),
        (("77",), ("unknown",), False),
    ],
)
def test_invalid_scope(regions, types, events):
    with pytest.raises(ValueError):
        launcher.scope(NOW, regions, types=types, include_events=events)


def test_preview_missing_and_hold_distinct(root):
    st = Store(root / "store")
    st.admit(K, evidence(), now=NOW, max_age=AGE)
    with st.locked():
        st.begin(K2, NOW)
    result = launcher.report(root, (K, K2), ("arvectum-it", "arvectum-it-223"), now=NOW)
    assert result["status"] == "HOLD" and not result["current_market_complete"]
    assert {c["slice"]: c["status"] for c in result["cells"]} == {
        ident(K): "VERIFIED_SLICE",
        ident(K2): "REVIEW",
    }
    assert result["selected"] == 1 and result["profiles"][1]["screened"] == 0


def test_preview_success_not_market_complete(root):
    Store(root / "store").admit(K, evidence(), now=NOW, max_age=AGE)
    r = launcher.report(root, (K,), ("arvectum-it",), now=NOW)
    assert r["status"] == "OBSERVED_SCOPE_VERIFIED" and not r["current_market_complete"]
    assert r["profiles"][0]["cancellation_scope_verified"] is False


def test_cycle_error_preserved(root):
    Store(root / "store").admit(K, evidence(), now=NOW, max_age=AGE)
    r = launcher.report(root, (K,), ("arvectum-it",), now=NOW, cycle={"status": "HOLD"})
    assert r["status"] == "HOLD"


def test_budget_one(root, monkeypatch):
    monkeypatch.setattr(runner, "disk_admitted", lambda r: True)
    result = runner.run_cycle(
        root, (K, K2), governor=gov, clock=lambda: NOW, budget=1, launch=fake_launch
    )
    assert result["attempts"] == 1 and result["status"] == "HOLD"


def test_cli_read_only_from_other_cwd(root, tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    p = subprocess.run(
        [
            sys.executable,
            "-B",
            str(SCRIPT),
            "--store-root",
            str(root),
            "--region",
            "77",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=8,
        check=False,
    )
    assert p.returncode == 20 and not p.stderr
    r = json.loads(p.stdout)
    assert (
        r["cycle"] is None
        and r["status"] == "HOLD"
        and all(c["status"] == "MISSING" for c in r["cells"])
    )
    assert not list((root / "store/cells").iterdir())


def test_collect_without_governor_no_attempt(root, capsys):
    assert (
        launcher.main(["--store-root", str(root), "--region", "77", "--collect"]) == 20
    )
    assert json.loads(capsys.readouterr().out)["reason"] == "INPUT_OR_EVIDENCE_REVIEW"
    assert not list((root / "store/cells").iterdir())
