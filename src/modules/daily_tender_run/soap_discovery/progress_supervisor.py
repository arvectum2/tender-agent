"""Owned worker watchdog: idle time, not overall useful work duration."""

from __future__ import annotations

import os
import select
import signal
import subprocess
import time
from pathlib import Path

from src.modules.daily_tender_run.soap_discovery.failure import Failure


class ProgressStopped(Exception):
    """Lost parent or progress channel; not a corrupt archive."""


def notify(fd):
    try:
        os.write(fd, b".")
    except BlockingIOError:
        # Already queued progress is sufficient to reset the parent's idle clock.
        pass
    except BrokenPipeError:
        raise ProgressStopped("parent_changed") from None


def supervise_progress(argv, *, lock_fd, idle=30):
    """Do not reset idle timer without bytes from an inherited progress pipe."""
    if not 0 < idle <= 60:
        raise ValueError("idle")
    rd, wr = os.pipe()
    os.set_blocking(wr, False)
    p = None
    try:
        p = subprocess.Popen(
            [*argv, str(wr)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            cwd=Path(__file__).resolve().parents[4],
            pass_fds=(lock_fd, wr),
        )
        os.close(wr)
        wr = None
        deadline = time.monotonic() + idle
        readers = [rd]
        while p.poll() is None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                p.wait(timeout=3)
                return "TIMEOUT_HOLD"
            readable, _, _ = select.select(readers, [], [], min(remaining, 0.2))
            if readable:
                if os.read(rd, 65536):
                    deadline = time.monotonic() + idle
                else:
                    readers = []
        rc = p.returncode
        if rc == 0:
            return "EXIT_OK"
        try:
            return Failure(rc)
        except ValueError:
            return Failure.UNCLASSIFIED
    except BaseException:
        if p is not None and p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            p.wait(timeout=3)
        raise
    finally:
        os.close(rd)
        if wr is not None:
            os.close(wr)
