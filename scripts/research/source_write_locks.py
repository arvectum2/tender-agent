"""Opt-in source lanes sharing a compatibility fence with legacy writers.

Legacy LOCK_EX on mutation.lock excludes every scoped writer. Scoped writers
hold LOCK_SH there plus LOCK_EX on their own source; never unlink lock files.
The fresh priority lease is probed, not held, while working. Backup preparation
has a distinct global lock because the MI backup utility rejects overlapping runs.
"""

import fcntl
import time
from contextlib import contextmanager

SOURCES = frozenset({"gpb", "sibur"})


class LockStopped(RuntimeError):
    pass


@contextmanager
def source_guard(runtime, source, stop_requested, *, delay=0.25):
    if source not in SOURCES:
        raise ValueError("unregistered source lock domain")
    with (
        (runtime / ("mutation-" + source + ".lock")).open("a") as local,
        (runtime / "mutation.lock").open("a") as fence,
        (runtime / "fresh-procurement-priority.lock").open("a") as priority,
    ):
        while True:
            if stop_requested():
                raise LockStopped("STOP while waiting for source mutation lock")
            acquired = []
            try:
                for fd, mode in (
                    (local, fcntl.LOCK_EX),
                    (fence, fcntl.LOCK_SH),
                    (priority, fcntl.LOCK_SH),
                ):
                    fcntl.flock(fd, mode | fcntl.LOCK_NB)
                    acquired.append(fd)
            except BlockingIOError:
                for fd in reversed(acquired):
                    fcntl.flock(fd, fcntl.LOCK_UN)
                time.sleep(delay)
                continue
            fcntl.flock(priority, fcntl.LOCK_UN)
            try:
                if stop_requested():
                    raise LockStopped("STOP before source mutation")
                yield
            finally:
                fcntl.flock(fence, fcntl.LOCK_UN)
                fcntl.flock(local, fcntl.LOCK_UN)
            return


@contextmanager
def backup_guard(runtime, stop_requested, *, delay=0.25):
    with (runtime / "research-backup-gate.lock").open("a") as fd:
        while True:
            if stop_requested():
                raise LockStopped("STOP while waiting for backup gate")
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(delay)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
