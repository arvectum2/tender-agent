import json
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from src.modules.daily_tender_run.soap_discovery import runner
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    Store,
    ident,
    put,
)
from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey

from .test_soap_catalog import K2, K, evidence

NOW = datetime(2026, 12, 7, 18, tzinfo=UTC)
AGE = timedelta(days=2)
K3 = SliceKey("PRIZ", "78", K.day)


def gov(mode="normal", **kw):
    obj = {
        "schema": 1,
        "status": "pass",
        "mode": mode,
        "batch_limit": 10,
        "checked_at_utc": NOW.isoformat(),
        "sample": {"memory_free": 50, "pressure": 1, "thermal": 0, "disk_free_gib": 40},
    }
    obj.update(kw)
    return json.dumps(obj).encode()


@pytest.mark.parametrize(
    "mode,cap", [("normal", 2), ("reduced", 1), ("hold", 0), ("bad", 0)]
)
def test_governor_mode(mode, cap):
    assert runner.governor_limit(gov(mode), NOW) == cap


@pytest.mark.parametrize(
    "change",
    [
        {"checked_at_utc": (NOW - timedelta(seconds=101)).isoformat()},
        {"checked_at_utc": (NOW + timedelta(seconds=1)).isoformat()},
        {"checked_at_utc": "2026-12-07T18:00:00"},
        {"status": "fail"},
        {"batch_limit": True},
        {"schema": True},
        {
            "sample": {
                "memory_free": 24,
                "pressure": 1,
                "thermal": 0,
                "disk_free_gib": 40,
            }
        },
        {
            "sample": {
                "memory_free": 50,
                "pressure": 3,
                "thermal": 0,
                "disk_free_gib": 40,
            }
        },
        {
            "sample": {
                "memory_free": 50,
                "pressure": 1,
                "thermal": 2,
                "disk_free_gib": 40,
            }
        },
        {
            "sample": {
                "memory_free": 50,
                "pressure": 1,
                "thermal": 0,
                "disk_free_gib": 19,
            }
        },
        {
            "sample": {
                "memory_free": float("nan"),
                "pressure": 1,
                "thermal": 0,
                "disk_free_gib": 40,
            }
        },
    ],
)
def test_governor_fail_closed(change):
    assert runner.governor_limit(gov(**change), NOW) == 0


@pytest.fixture
def root(tmp_path, monkeypatch):
    r = tmp_path.resolve() / "runner"
    r.mkdir(mode=0o700)
    (r / "scratch").mkdir(mode=0o700)
    Store.create(r / "store")
    put(r / "cycle.lock", b"")
    monkeypatch.setattr(runner, "disk_admitted", lambda r: True)
    return r


def cycle(root, launch, keys=(K, K2, K3), governor=gov):
    return runner.run_cycle(
        root, keys, governor=governor, clock=lambda: NOW, launch=launch
    )


def fake_launch(argv, *, timeout, lock_fd):
    _, _, _, _, _, root, sub, region, day, typ, fd = argv
    assert int(fd) == lock_fd and timeout > 0
    k = SliceKey(sub, region, NOW.date().fromisoformat(day), typ)
    Store(Path(root) / "store").admit(k, evidence(k), now=NOW, max_age=AGE)
    return "EXIT_OK"


def forbidden(*a, **kw):
    pytest.fail("unexpected child")


def test_cycle_budget_restart(root):
    a = cycle(root, fake_launch)
    assert a["attempts"] == 2 and len(a["verified"]) == 2 and a["status"] == "HOLD"
    b = cycle(root, fake_launch)
    assert b["attempts"] == 1 and b["status"] == "VERIFIED_SLICES"
    c = cycle(root, forbidden)
    assert (
        c["attempts"] == 0
        and c["status"] == "VERIFIED_SLICES"
        and not c["current_market_complete"]
    )


def test_reduced_and_hold(root):
    a = cycle(root, fake_launch, governor=lambda: gov("reduced"))
    assert a["attempts"] == 1
    b = cycle(root, forbidden, governor=lambda: gov("hold"))
    assert b["attempts"] == 0 and b["admission_reason"] == "GOVERNOR_HOLD"


def test_recheck_governor(root):
    seq = iter([gov(), gov(), gov("hold")])
    a = cycle(root, fake_launch, governor=lambda: next(seq))
    assert a["attempts"] == 1


def test_no_success_without_receipt(root):
    a = cycle(root, lambda *a, **kw: "EXIT_OK")
    assert (
        a["attempts"] == 1
        and a["child_outcome"] == "UNVERIFIED_CHILD"
        and a["status"] == "HOLD"
    )


def test_ambiguous_attempt_not_replayed(root):
    st = Store(root / "store")
    with st.locked():
        st.begin(K, NOW)
    a = cycle(root, forbidden, keys=(K,))
    assert a["attempts"] == 0 and a["review"] == [ident(K)]


def test_disk_hold(root, monkeypatch):
    monkeypatch.setattr(runner, "disk_admitted", lambda r: False)
    a = cycle(root, forbidden)
    assert a["attempts"] == 0 and a["admission_reason"] == "DISK_HOLD"


def test_inventory_rejects_symlink_and_quota(root, monkeypatch):
    assert runner.inventory(root) >= 0
    put(root / "payload", b"1234")
    monkeypatch.setattr(runner, "STORE_CAP", 3)
    with pytest.raises(CollectionHold, match="store_quota"):
        runner.inventory(root)
    monkeypatch.setattr(runner, "STORE_CAP", 1024 * 1024)
    (root / "payload").unlink()
    (root / "payload").symlink_to(root / "cycle.lock")
    with pytest.raises(CollectionHold, match="inventory_identity"):
        runner.inventory(root)


def test_cycle_lock(root):
    with runner.cycle_lock(root), pytest.raises(CollectionHold, match="cycle_busy"):
        cycle(root, forbidden)


def test_actual_timeout(root):
    start = time.monotonic()
    r = runner.supervise(
        [sys.executable, "-c", "import time;time.sleep(20)"], timeout=0.25
    )
    assert r == "TIMEOUT_HOLD" and time.monotonic() - start < 4


def test_inherited_lock(root):
    # A child inherits the same open file description. Parent closes its copy;
    # the next writer must remain blocked until the owned child exits.
    with runner.cycle_lock(root) as fd:
        p = subprocess.Popen(
            [sys.executable, "-c", "import time;time.sleep(20)"],
            pass_fds=(fd,),
            start_new_session=True,
        )
    try:
        with pytest.raises(CollectionHold, match="cycle_busy"), runner.cycle_lock(root):
            pass
    finally:
        p.kill()
        p.wait(timeout=3)
    with runner.cycle_lock(root):
        pass


def test_open_day(root):
    with pytest.raises(ValueError, match="open_day"):
        cycle(root, forbidden, keys=(SliceKey("PRIZ", "77", NOW.date()),))
