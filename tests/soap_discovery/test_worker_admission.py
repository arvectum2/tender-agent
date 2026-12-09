import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.modules.daily_tender_run.soap_discovery import (
    official_transport,
    progress,
    runner,
)
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    Store,
    js,
    put,
)
from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest
from src.modules.tender_operator_agent_demo import settings

from .test_launcher import launcher
from .test_runner import gov


@pytest.fixture
def pilot(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "pilot"
    root.mkdir(mode=0o700)
    (root / "scratch").mkdir(mode=0o700)
    Store.create(root / "store")
    put(root / "cycle.lock", b"")
    now = datetime.now(UTC)
    day = now.date() - timedelta(days=1)
    k = SliceKey("PRIZ", "77", day)
    raw = js(
        {
            "schema": 1,
            "first_day": day.isoformat(),
            "last_day": (day + timedelta(days=1)).isoformat(),
            "regions": ["77"],
            "document_types": [k.document_type],
        }
    )
    put(root / "plan.json", raw)
    g = tmp_path.resolve() / "governor.json"
    put(g, gov(checked_at_utc=now.isoformat()))
    dev, ino = runner.marker_identity(root)
    admission = [
        digest(raw),
        str(g),
        str(os.getppid()),
        str(dev),
        str(ino),
        str(time.monotonic() + 25),
        "1",
    ]
    monkeypatch.setattr(runner, "disk_admitted", lambda r: True)
    monkeypatch.setattr(
        settings, "get_zakupki_soap_settings", lambda: pytest.fail("settings reached")
    )
    return root, k, g, admission


@pytest.mark.parametrize(
    "bad,reason",
    [
        ("none", "pinned_admission_required"),
        ("parent", "parent_changed"),
        ("marker", "cycle_lock_changed"),
        ("deadline", "admission_deadline"),
        ("stale", "governor_hold"),
        ("hold", "governor_hold"),
        ("reduced_second", "governor_hold"),
        ("plan", "plan_identity"),
        ("out_of_plan", "plan_scope_or_clock"),
        ("future", "plan_scope_or_clock"),
        ("future_intent", "future_intent"),
        ("existing", "existing_attempt"),
        ("disk", "disk_admission"),
    ],
)
def test_reject_before_settings(pilot, monkeypatch, bad, reason):
    root, k, g, a = pilot
    if bad == "none":
        a = None
    elif bad == "parent":
        a[2] = "1"
    elif bad == "marker":
        a[4] = "0"
    elif bad == "deadline":
        a[5] = str(time.monotonic() - 1)
    elif bad == "stale":
        g.write_bytes(
            gov(checked_at_utc=(datetime.now(UTC) - timedelta(seconds=101)).isoformat())
        )
    elif bad == "hold":
        g.write_bytes(gov("hold", checked_at_utc=datetime.now(UTC).isoformat()))
    elif bad == "reduced_second":
        g.write_bytes(gov("reduced", checked_at_utc=datetime.now(UTC).isoformat()))
        a[6] = "2"
    elif bad == "plan":
        (root / "plan.json").write_bytes(b"{}")
    elif bad == "out_of_plan":
        k = SliceKey("PRIZ", "78", k.day)
    elif bad == "future":
        k = SliceKey("PRIZ", "77", k.day + timedelta(days=1))
    elif bad == "future_intent":
        st = Store(root / "store")
        with st.locked():
            st.begin(
                SliceKey("PRIZ", "77", k.day + timedelta(days=1)), datetime.now(UTC)
            )
    elif bad == "existing":
        st = Store(root / "store")
        with st.locked():
            st.begin(k, datetime.now(UTC))
    elif bad == "disk":
        monkeypatch.setattr(runner, "disk_admitted", lambda r: False)
    with runner.cycle_lock(root) as fd, pytest.raises(CollectionHold, match=reason):
        runner.worker(root, k, fd, a)


def test_guard_each_request(pilot, monkeypatch):
    root, k, g, a = pilot
    calls = []
    monkeypatch.setattr(
        settings,
        "get_zakupki_soap_settings",
        lambda: settings.ZakupkiSoapSettings(
            enabled=True,
            token="synthetic",
            disable_proxy_for_eis=True,
            trust_env_proxy=False,
        ),
    )
    monkeypatch.setattr(
        official_transport,
        "fetch",
        lambda *args: calls.append("fetch") or (b"fake", "text/xml"),
    )
    monkeypatch.setattr(os, "umask", lambda *a: 0o077)

    def acquire(store, key, t, **kw):
        assert t.request("first") == (b"fake", "text/xml")
        g.write_bytes(gov("hold", checked_at_utc=datetime.now(UTC).isoformat()))
        t.request("second")

    monkeypatch.setattr(progress, "acquire_slice", acquire)
    with (
        runner.cycle_lock(root) as fd,
        pytest.raises(CollectionHold, match="governor_hold"),
    ):
        runner.worker(root, k, fd, a)
    assert calls == ["fetch"]


def test_actual_child_admission(pilot):
    root, k, _g, a = pilot
    a[2] = str(os.getpid())
    a[5] = str(time.monotonic() + 25)
    code = """from pathlib import Path
import sys
from src.modules.daily_tender_run.soap_discovery import runner
from src.modules.tender_operator_agent_demo import settings
from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey
from datetime import date
runner.disk_admitted=lambda r:True
def sentinel():
 print('SETTINGS_SENTINEL',flush=True)
 raise SystemExit(73)
settings.get_zakupki_soap_settings=sentinel
runner.worker(Path(sys.argv[1]),SliceKey('PRIZ','77',date.fromisoformat(sys.argv[2])),int(sys.argv[3]),sys.argv[4:])"""
    with runner.cycle_lock(root) as fd:
        q = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                code,
                str(root),
                k.day.isoformat(),
                str(fd),
                *a,
            ],
            pass_fds=(fd,),
            cwd=Path(__file__).resolve().parents[2],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
        assert q.returncode == 73 and q.stdout.strip() == "SETTINGS_SENTINEL"


def test_unpinned_cli_denied(pilot, capsys):
    root, _k, g, _a = pilot
    assert (
        launcher.main(
            [
                "--store-root",
                str(root),
                "--region",
                "77",
                "--collect",
                "--governor",
                str(g),
            ]
        )
        == 20
    )
    assert not list((root / "store/cells").iterdir())
    assert "HOLD" in capsys.readouterr().out


def test_expired_plan(pilot):
    root, k, _g, a = pilot
    day = k.day - timedelta(days=1)
    raw = js(
        {
            "schema": 1,
            "first_day": day.isoformat(),
            "last_day": day.isoformat(),
            "regions": ["77"],
            "document_types": [k.document_type],
        }
    )
    (root / "plan.json").write_bytes(raw)
    a[0] = digest(raw)
    with (
        runner.cycle_lock(root) as fd,
        pytest.raises(CollectionHold, match="plan_scope_or_clock"),
    ):
        runner.worker(root, SliceKey("PRIZ", "77", day), fd, a)


def test_plan_change_between_parent_and_child(pilot):
    root, k, g, a = pilot
    calls = []

    def launch(argv, *, timeout, lock_fd):
        calls.append(argv)
        assert argv[11] == a[0] and argv[12] == str(g) and int(argv[13]) == os.getpid()
        (root / "plan.json").write_bytes(b"{}")
        # Actual parent argv and inherited fd, without a real settings load.
        code = """import sys
from src.modules.daily_tender_run.soap_discovery import runner
from src.modules.tender_operator_agent_demo import settings
runner.disk_admitted=lambda r:True
settings.get_zakupki_soap_settings=lambda:sys.exit(73)
sys.exit(runner.main(sys.argv[1:]))"""
        q = subprocess.run(
            [sys.executable, "-B", "-c", code, *argv[4:]],
            pass_fds=(lock_fd,),
            cwd=Path(__file__).resolve().parents[2],
            capture_output=True,
            timeout=8,
            check=False,
        )
        assert q.returncode == int(runner.Failure.ADMISSION_REJECTED)
        return "CHILD_HOLD"

    r = runner.run_cycle(
        root,
        (k,),
        governor=g.read_bytes,
        clock=lambda: datetime.now(UTC),
        budget=1,
        plan_sha=a[0],
        governor_path=g,
        launch=launch,
    )
    assert (
        len(calls) == 1
        and r["status"] == "HOLD"
        and r["child_outcome"] == "CHILD_HOLD"
        and not list((root / "store/cells").iterdir())
    )
