import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.modules.daily_tender_run.soap_discovery import runner
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    Store,
    put,
)
from src.modules.tender_operator_agent_demo import settings

from .test_runner import K


@pytest.fixture
def root(tmp_path):
    p = tmp_path.resolve() / "runner"
    p.mkdir(mode=0o700)
    (p / "scratch").mkdir(mode=0o700)
    Store.create(p / "store")
    put(p / "cycle.lock", b"")
    return p


def test_marker_replacement_does_not_allow_second_owner(root):
    with (
        pytest.raises(CollectionHold, match="cycle_lock_changed"),
        runner.cycle_lock(root),
    ):
        (root / "cycle.lock").rename(root / "old.lock")
        put(root / "cycle.lock", b"")
        with pytest.raises(CollectionHold, match="cycle_busy"), runner.cycle_lock(root):
            pytest.fail("second owner")


def test_matching_unlocked_directory_fd_rejected_before_settings(root, monkeypatch):
    monkeypatch.setattr(
        settings, "get_zakupki_soap_settings", lambda: pytest.fail("settings reached")
    )
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pytest.raises(CollectionHold, match="worker_lock_unheld"):
            runner.worker(root, K, fd)
    finally:
        os.close(fd)


def test_wrong_open_description_not_owner(root, monkeypatch):
    monkeypatch.setattr(
        settings, "get_zakupki_soap_settings", lambda: pytest.fail("settings reached")
    )
    with runner.cycle_lock(root):
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            with pytest.raises(CollectionHold, match="worker_lock_not_owned"):
                runner.worker(root, K, fd)
        finally:
            os.close(fd)


def test_old_marker_descriptor_rejected(root):
    fd = os.open(root / "cycle.lock", os.O_RDONLY)
    try:
        with pytest.raises(CollectionHold, match="worker_lock"):
            runner.require_owned_lock(root, fd)
    finally:
        os.close(fd)


def test_actual_inherited_description(root):
    code = 'from pathlib import Path;import sys;from src.modules.daily_tender_run.soap_discovery.runner import require_owned_lock;require_owned_lock(Path(sys.argv[1]),int(sys.argv[2]));print("held")'
    with runner.cycle_lock(root) as fd:
        q = subprocess.run(
            [sys.executable, "-B", "-c", code, str(root), str(fd)],
            pass_fds=(fd,),
            cwd=Path(__file__).resolve().parents[2],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        assert q.returncode == 0 and q.stdout.strip() == "held"


def test_replacement_before_launch_holds(root, monkeypatch):
    from .test_runner import NOW, gov

    def disk(_):
        (root / "cycle.lock").rename(root / "old.lock")
        put(root / "cycle.lock", b"")
        return True

    monkeypatch.setattr(runner, "disk_admitted", disk)
    with pytest.raises(CollectionHold, match="cycle_lock_changed"):
        runner.run_cycle(
            root,
            (K,),
            governor=gov,
            clock=lambda: NOW,
            launch=lambda *a, **kw: pytest.fail("child launched"),
        )
