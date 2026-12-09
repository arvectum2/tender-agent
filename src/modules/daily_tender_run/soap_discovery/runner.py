"""Bounded private collection pass, not an installed service.
Cooperative single host; admission quota is not an OS filesystem quota.
"""

from __future__ import annotations

import fcntl
import json
import math
import os
import signal
import stat
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from src.modules.daily_tender_run.soap_discovery.failure import (
    Failure,
    FailureHold,
    failure_code,
)
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    Store,
    directory,
    ident,
    read,
)
from src.modules.daily_tender_run.soap_discovery.soap_catalog import (
    MAX_SLICES,
    SliceKey,
    unique_object,
)

MIB = 1024 * 1024
GIB = 1024 * MIB
SLICE_BYTES = 8 * MIB
RESERVE = 24 * MIB
STORE_CAP = 512 * MIB
MIN_FREE = 20 * GIB
MAX_ENTRIES = 4096
MODULE = "src.modules.daily_tender_run.soap_discovery.runner"


def governor_limit(raw: bytes, now: datetime) -> int:
    try:
        if len(raw) > 65536 or now.utcoffset() is None:
            return 0
        d = json.loads(raw, object_pairs_hook=unique_object)
        at = datetime.fromisoformat(d["checked_at_utc"])
        age = (now - at).total_seconds()
        if (
            d["schema"] != 1
            or type(d["schema"]) is not int
            or d["status"] != "pass"
            or not 0 <= age <= 100
        ):
            return 0
        s = d["sample"]
        fields = ("memory_free", "pressure", "thermal", "disk_free_gib")
        if any(
            type(s[k]) not in (int, float) or not math.isfinite(s[k]) for k in fields
        ):
            return 0
        if (
            not 25 <= s["memory_free"] <= 100
            or s["pressure"] not in (1, 2)
            or s["thermal"] not in (0, 1)
            or s["disk_free_gib"] < 20
        ):
            return 0
        cap = d["batch_limit"]
        if type(cap) is not int or cap <= 0:
            return 0
        return min(cap, {"normal": 2, "reduced": 1}.get(d["mode"], 0))
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        OverflowError,
        RecursionError,
    ):
        return 0


def inventory(root: Path) -> int:
    directory(root)
    total = 0
    count = 0
    todo = [root]
    while todo:
        p = todo.pop()
        with os.scandir(p) as entries:
            for e in entries:
                count += 1
                if count > MAX_ENTRIES:
                    raise CollectionHold("inventory_cap")
                st = e.stat(follow_symlinks=False)
                if st.st_uid != os.getuid():
                    raise CollectionHold("inventory_owner")
                if stat.S_ISDIR(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o700:
                    todo.append(Path(e.path))
                elif (
                    stat.S_ISREG(st.st_mode)
                    and st.st_nlink == 1
                    and stat.S_IMODE(st.st_mode) == 0o600
                ):
                    total += max(st.st_size, st.st_blocks * 512)
                else:
                    raise CollectionHold("inventory_identity")
                if total > STORE_CAP:
                    raise CollectionHold("store_quota")
    return total


def disk_admitted(root: Path) -> bool:
    try:
        v = os.statvfs(root)
        return (
            v.f_bavail * v.f_frsize >= MIN_FREE + RESERVE
            and inventory(root) + RESERVE <= STORE_CAP
        )
    except (OSError, CollectionHold):
        return False


def queue_disk_admitted(root: Path) -> bool:
    """Actual free space, not a cumulative lifetime byte/file-count quota."""
    directory(root)
    try:
        v = os.statvfs(root)
        return v.f_bavail * v.f_frsize >= MIN_FREE + RESERVE
    except OSError:
        return False


def marker_identity(root: Path):
    st = (root / "cycle.lock").lstat()
    if (
        not stat.S_ISREG(st.st_mode)
        or st.st_uid != os.getuid()
        or st.st_nlink != 1
        or stat.S_IMODE(st.st_mode) != 0o600
    ):
        raise CollectionHold("cycle_lock_identity")
    return st.st_dev, st.st_ino


def root_identity(root: Path, fd: int):
    directory(root)
    st = os.fstat(fd)
    if not stat.S_ISDIR(st.st_mode) or not os.path.samestat(st, root.lstat()):
        raise CollectionHold("worker_lock")


def require_owned_lock(root: Path, fd: int):
    # A separate open file description must see contention; the inherited
    # description must be the owner. Do not accept a merely matching inode.
    root_identity(root, fd)
    probe = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if not os.path.samestat(os.fstat(fd), os.fstat(probe)):
            raise CollectionHold("worker_lock")
        try:
            fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            pass
        else:
            raise CollectionHold("worker_lock_unheld")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise CollectionHold("worker_lock_not_owned") from exc
        root_identity(root, fd)
    finally:
        os.close(probe)


@contextmanager
def cycle_lock(root: Path):
    # Anchor to the stable root directory rather than a replaceable marker.
    # All cooperating runner versions must use this lock; no mixed-version pilot.
    directory(root)
    mark = marker_identity(root)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise CollectionHold("cycle_busy") from exc
        root_identity(root, fd)
        if marker_identity(root) != mark:
            raise CollectionHold("cycle_lock_changed")
        yield fd
        root_identity(root, fd)
        if marker_identity(root) != mark:
            raise CollectionHold("cycle_lock_changed")
    finally:
        os.close(fd)


def supervise(argv, *, timeout, lock_fd=None):
    """Only owned child process group; never persist provider output."""
    if not 0 < timeout <= 40:
        raise ValueError("timeout")
    p = subprocess.Popen(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        cwd=Path(__file__).resolve().parents[4],
        pass_fds=() if lock_fd is None else (lock_fd,),
    )
    try:
        rc = p.wait(timeout=timeout)
        if rc == 0:
            return "EXIT_OK"
        try:
            return Failure(rc)
        except ValueError:
            return Failure.UNCLASSIFIED
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        p.wait(timeout=3)
        return "TIMEOUT_HOLD"
    except BaseException:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        p.wait(timeout=3)
        raise


def classify(store, keys, now, max_age):
    verified = []
    review = []
    missing = []
    with store.locked():
        for k in keys:
            try:
                e = store.existing(k, now, max_age)
            except (
                CollectionHold,
                OSError,
                ValueError,
                TypeError,
                KeyError,
                AttributeError,
                RecursionError,
            ):
                review.append(k)
                continue
            (verified if e is not None else missing).append(k)
    return verified, review, missing


def run_cycle(
    root,
    keys,
    *,
    governor,
    clock,
    max_age=timedelta(days=2),
    timeout=30,
    budget=2,
    plan_sha=None,
    governor_path=None,
    launch=supervise,
):
    """Explicit ordered closed-day scope, at most two new slices per pass.
    No stale refresh, relist or reset. Trusted local caller only.
    """
    root = Path(root)
    if launch is supervise and (plan_sha is None or governor_path is None):
        raise CollectionHold("pinned_admission_required")
    directory(root)
    store = Store(root / "store")
    directory(root / "scratch")
    now = clock()
    if (
        not keys
        or len(keys) > MAX_SLICES
        or len(set(keys)) != len(keys)
        or any(type(k) is not SliceKey for k in keys)
        or now.utcoffset() is None
        or max_age != timedelta(days=2)
        or type(budget) is not int
        or not 0 <= budget <= 2
        or not 0 < timeout <= 30
    ):
        raise ValueError("scope")
    today = now.astimezone(ZoneInfo("Europe/Moscow")).date()
    # Existing collector also requires closed UTC day: no network near boundary.
    if any(k.day >= min(today, now.astimezone(UTC).date()) for k in keys):
        raise ValueError("open_day")
    result = {
        "status": "HOLD",
        "attempts": 0,
        "verified": [],
        "review": [],
        "missing": [],
        "current_market_complete": False,
    }
    start = time.monotonic()

    def limit():
        try:
            return governor_limit(governor(), clock())
        except (OSError, CollectionHold):
            return 0

    with cycle_lock(root) as fd:
        mark = marker_identity(root)
        verified, review, missing = classify(store, keys, clock(), max_age)
        admitted = min(budget, limit())
        if missing and not admitted:
            result["admission_reason"] = "GOVERNOR_HOLD"
        for key in missing[:admitted]:
            if not disk_admitted(root):
                result["admission_reason"] = "DISK_HOLD"
                break
            if result["attempts"] >= min(budget, limit()):
                result["admission_reason"] = "GOVERNOR_HOLD"
                break
            if plan_sha is not None:
                from src.modules.daily_tender_run.soap_discovery.backlog import (
                    load_plan,
                )

                plan = load_plan(root, plan_sha)
                planned = plan.keys()
                if key not in planned:
                    raise CollectionHold("plan_scope")
            remaining = timeout - (time.monotonic() - start)
            if remaining <= 0:
                break
            argv = [
                sys.executable,
                "-B",
                "-m",
                MODULE,
                "worker",
                str(root),
                key.subsystem,
                key.region,
                key.day.isoformat(),
                key.document_type,
                str(fd),
            ]
            if plan_sha is not None and governor_path is not None:
                argv.extend(
                    [
                        plan_sha,
                        str(governor_path),
                        str(os.getpid()),
                        str(mark[0]),
                        str(mark[1]),
                        str(start + timeout),
                        str(result["attempts"] + 1),
                    ]
                )
            require_owned_lock(root, fd)
            if marker_identity(root) != mark:
                raise CollectionHold("cycle_lock_changed")
            result["attempts"] += 1
            outcome = launch(argv, timeout=remaining, lock_fd=fd)
            if outcome != "EXIT_OK":
                result["child_outcome"] = (
                    "TIMEOUT_HOLD" if outcome == "TIMEOUT_HOLD" else "CHILD_HOLD"
                )
                result["child_reason"] = (
                    "SUPERVISOR_TIMEOUT"
                    if outcome == "TIMEOUT_HOLD"
                    else outcome.name
                    if type(outcome) is Failure
                    else Failure.UNCLASSIFIED.name
                )
                break
            if classify(store, (key,), clock(), max_age)[0] != [key]:
                result["child_outcome"] = "UNVERIFIED_CHILD"
                break
        verified, review, missing = classify(store, keys, clock(), max_age)
        result.update(
            verified=[ident(k) for k in verified],
            review=[ident(k) for k in review],
            missing=[ident(k) for k in missing],
            status="VERIFIED_SLICES"
            if len(verified) == len(keys) and "child_outcome" not in result
            else "HOLD",
        )
    return result


def admission_guard(root, key, fd, admission, *, full=False, continuing=False):
    """Cooperative parent contract, not authentication against same-UID callers."""
    from src.modules.daily_tender_run.soap_discovery.backlog import load_plan

    require_owned_lock(root, fd)
    if admission is None or len(admission) != 7:
        raise CollectionHold("pinned_admission_required")
    pin, governor_path, parent, dev, ino, deadline, ordinal = admission
    path = Path(governor_path)
    if not path.is_absolute() or path.resolve() != path:
        raise CollectionHold("governor_identity")
    if int(parent) <= 1 or os.getppid() != int(parent):
        raise CollectionHold("parent_changed")
    if marker_identity(root) != (int(dev), int(ino)):
        raise CollectionHold("cycle_lock_changed")
    remaining = float(deadline) - time.monotonic()
    if not math.isfinite(remaining) or (
        not (full and continuing) and not 0 < remaining <= 30
    ):
        raise CollectionHold("admission_deadline")
    if not (queue_disk_admitted(root) if full else disk_admitted(root)):
        raise CollectionHold("disk_admission")
    now = datetime.now(UTC)
    latest = min(
        now.date(), now.astimezone(ZoneInfo("Europe/Moscow")).date()
    ) - timedelta(days=1)
    plan = load_plan(root, pin, full=full)
    planned = plan.keys()
    if key not in planned or key.day > latest or (not full and latest > plan.last_day):
        raise CollectionHold("plan_scope_or_clock")
    # Future persisted intent indicates clock/scope inconsistency. Do not ignore it.
    if any(
        os.path.lexists(root / "store" / "cells" / ident(k))
        for k in planned
        if k.day > latest
    ):
        raise CollectionHold("future_intent")
    if not 1 <= int(ordinal) <= governor_limit(read(path, 65536), now):
        raise CollectionHold("governor_hold")
    # Last identity checks, after potentially slow I/O.
    require_owned_lock(root, fd)
    if (
        marker_identity(root) != (int(dev), int(ino))
        or os.getppid() != int(parent)
        or (not (full and continuing) and time.monotonic() >= float(deadline))
    ):
        raise CollectionHold("admission_changed")


def worker(root, key, fd, admission=None):
    from src.modules.daily_tender_run.soap_discovery.official_transport import (
        OfficialTransport,
        fetch,
    )
    from src.modules.daily_tender_run.soap_discovery.progress import acquire_slice
    from src.modules.tender_operator_agent_demo.settings import (
        get_zakupki_soap_settings,
    )

    admission_guard(root, key, fd, admission)
    directory(root / "scratch")
    store = Store(root / "store")
    if os.path.lexists(store.root / "queue-format"):
        raise CollectionHold("queue_format")
    # No worker-level replay of a previously attempted cell, even if caller errs.
    if os.path.lexists(store.cells / ident(key)):
        raise CollectionHold("existing_attempt")
    os.umask(0o077)

    def guarded_fetch(*args):
        admission_guard(root, key, fd, admission)
        return fetch(*args)

    admission_guard(root, key, fd, admission)
    try:
        t = OfficialTransport(
            get_zakupki_soap_settings(), root / "scratch", request=guarded_fetch
        )
    except Exception:  # noqa: BLE001 - private settings boundary
        raise FailureHold(Failure.SETTINGS_REJECTED) from None
    acquire_slice(
        store,
        key,
        t,
        clock=lambda: datetime.now(UTC),
        max_age=timedelta(days=2),
        byte_budget=SLICE_BYTES,
        archive_budget=2,
    )


def main(args):
    # Old unpinned worker invocations are intentionally rejected.
    if len(args) != 14 or args[0] != "worker":
        return 2
    _, root, sub, region, day, typ, fd, *admission = args
    try:
        worker(
            Path(root),
            SliceKey(sub, region, date.fromisoformat(day), typ),
            int(fd),
            admission,
        )
        return 0
    except Exception as exc:  # noqa: BLE001 - fail closed without external exception text
        return int(failure_code(exc))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
