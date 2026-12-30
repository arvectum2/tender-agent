"""Full-scope collection using existing lock, Governor and owned-child supervisor.
Schema 2 plans are explicit finite scopes, not time-expiring pilot windows.
A batch caps work in this invocation; all remaining tasks stay eligible.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
import time
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from zoneinfo import ZoneInfo

from src.modules.daily_tender_run.soap_discovery.backlog import load_plan
from src.modules.daily_tender_run.soap_discovery.failure import (
    Failure,
    FailureHold,
    failure_code,
)
from src.modules.daily_tender_run.soap_discovery.full_queue import (
    checked_key,
)
from src.modules.daily_tender_run.soap_discovery.generations import GenerationQueue
from src.modules.daily_tender_run.soap_discovery.progress_supervisor import (
    ProgressStopped,
    notify,
    supervise_progress,
)
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    directory,
    ident,
    read,
)
from src.modules.daily_tender_run.soap_discovery.runner import (
    admission_guard,
    cycle_lock,
    governor_limit,
    marker_identity,
    queue_disk_admitted,
)
from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey

MODULE = "src.modules.daily_tender_run.soap_discovery.queue_runner"


def closed_day(now):
    return min(
        now.astimezone(UTC).date(), now.astimezone(ZoneInfo("Europe/Moscow")).date()
    ) - timedelta(days=1)


def fair_closed_order(eligible, states, region_order):
    """Prioritize oldest days, then least-served law/type lanes and resume.

    Existing eligibility and admission are not changed. Region order breaks
    ties inside a lane; an archive continuation does not consume a new
    listing slot merely because another region was added.
    """
    counts = defaultdict(lambda: [0, 0, 0])
    for key, state in states.items():
        if state["status"] == "NOT_DUE":
            continue
        lane = (key.day, key.subsystem, key.document_type)
        counts[lane][0] += 1
        counts[lane][1] += state["status"] == "VERIFIED"
        counts[lane][2] += state["status"] != "MISSING"
        for key_name in ("verified", "review"):
            count = state.get(key_name, 0)
            if type(count) is not int or count < 0:
                raise CollectionHold("fair_progress_shape")
            counts[lane][2] += count
    positions = {region: i for i, region in enumerate(region_order)}

    def priority(key):
        total, complete, served = counts[(key.day, key.subsystem, key.document_type)]
        status = states[key]["status"]
        return (
            key.day,
            Fraction(served, total),
            Fraction(complete, total),
            0 if status in {"READY", "PENDING"} else 1 if status == "MISSING" else 2,
            positions[key.region],
            key.subsystem,
            key.document_type,
        )

    return sorted(eligible, key=priority)


def inspect(root, pin, queue, now):
    plan = load_plan(root, pin, full=True)
    latest = closed_day(now)
    cells = []
    states = {}
    eligible = []
    future_conflict = False
    planned = plan.keys()
    for k in planned:
        try:
            s = queue.status(k, now=now)
        except (
            CollectionHold,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
        ):
            s = {
                "status": "REVIEW",
                "listed": None,
                "verified": 0,
                "pending": 0,
                "review": 1,
                "documents": 0,
            }
        if k.day > latest:
            if s["status"] != "MISSING":
                future_conflict = True
                s["status"] = "REVIEW"
                s["reason"] = "FUTURE_EVIDENCE"
            else:
                s["status"] = "NOT_DUE"
        elif (
            s.get("refresh_ready")
            or s["status"] in ("MISSING", "READY")
            or (s["status"] == "PENDING" and s["pending"] > s.get("retry_waiting", 0))
        ):
            eligible.append(k)
        cells.append({"slice": ident(k), **s})
        states[k] = s
    rate_limits = [
        c["rate_limit_until_utc"] for c in cells if c.get("rate_limit_until_utc")
    ]
    if future_conflict or rate_limits:
        eligible = []
    else:
        eligible = fair_closed_order(eligible, states, plan.regions)
    return {
        "status": "OBSERVED_SLICES_VERIFIED"
        if all(c["status"] == "VERIFIED" for c in cells)
        else "PENDING"
        if eligible
        else "HOLD",
        "current_market_complete": False,
        "rate_limit_until_utc": max(rate_limits) if rate_limits else None,
        "cells": cells,
        "cycle": None,
    }, eligible


def provider_window(cutoff, deadline, *, wall_clock=None, monotonic_clock=None):
    """Seconds of the intersection of the absolute UTC and monotonic allowances."""
    wall = (wall_clock or (lambda: datetime.now(UTC)))()
    mono = (monotonic_clock or time.monotonic)()
    if (
        type(cutoff) is not datetime
        or cutoff.utcoffset() != timedelta(0)
        or wall.utcoffset() != timedelta(0)
        or not math.isfinite(deadline)
    ):
        raise CollectionHold("admission_deadline")
    remaining = min((cutoff - wall).total_seconds(), deadline - mono)
    if not math.isfinite(remaining) or remaining <= 0:
        raise CollectionHold("admission_deadline")
    return remaining


def group_provider_window(cutoff, deadline, *, wall_clock=None, monotonic_clock=None):
    """Exact group time window at every real transport byte boundary."""
    from src.modules.daily_tender_run.soap_discovery import finite_group

    wall = (wall_clock or (lambda: datetime.now(UTC)))()
    if cutoff != finite_group.CUTOFF or wall < finite_group.START:
        raise CollectionHold("admission_deadline")
    return provider_window(
        cutoff, deadline, wall_clock=lambda: wall, monotonic_clock=monotonic_clock
    )


def archive_scope(value):
    if (
        type(value) is not dict
        or set(value) != {"slice", "listing_sha256", "indices"}
        or type(value["slice"]) is not str
        or not re.fullmatch(
            r"[A-Z0-9-]+-\d{4}-\d{2}-\d{2}-\d{2}(?:-[A-Za-z0-9]+)?", value["slice"]
        )
        or type(value["listing_sha256"]) is not str
        or not re.fullmatch(r"[0-9a-f]{64}", value["listing_sha256"])
        or type(value["indices"]) is not list
        or not 1 <= len(value["indices"]) <= 2
        or any(type(n) is not int or not 1 <= n <= 16 for n in value["indices"])
        or sorted(set(value["indices"])) != value["indices"]
    ):
        raise CollectionHold("archive_only_scope")
    return value


def tick(
    root,
    pin,
    *,
    key_file=None,
    governor_path=None,
    batch_size=2,
    collect=False,
    before_dispatch=None,
    first_timeout=None,
    provider_cutoff=None,
    archive_only=None,
    strict_first=False,
):
    root = Path(root)
    directory(root)
    directory(root / "scratch")
    queue = GenerationQueue(root / "store")
    if type(batch_size) is not int or batch_size < 1:
        raise ValueError("batch_size")
    with cycle_lock(root) as fd:
        result, eligible = inspect(root, pin, queue, datetime.now(UTC))
        if not collect or not eligible:
            return result
        if key_file is None or governor_path is None:
            raise ValueError("admission_inputs")
        checked_key(key_file, root)
        g = Path(governor_path)
        if not g.is_absolute() or g.resolve() != g:
            raise CollectionHold("governor_identity")
        cap = governor_limit(read(g, 65536), datetime.now(UTC))
        if not cap or not queue_disk_admitted(root):
            result["cycle"] = {"status": "PAUSED", "reason": "RESOURCE_HOLD"}
            return result
        k = eligible[0]
        if strict_first and (
            archive_only is not None
            or first_timeout is not None
            or provider_cutoff is None
            or batch_size > 2
        ):
            raise CollectionHold("group_first_scope")
        if archive_only is not None:
            archive_scope(archive_only)
            if (
                first_timeout is not None
                or provider_cutoff is None
                or batch_size != len(archive_only["indices"])
            ):
                raise CollectionHold("archive_only_scope")
            if cap < batch_size:
                result["cycle"] = {"status": "PAUSED", "reason": "RESOURCE_HOLD"}
                return result
            selected = [z for z in eligible if ident(z) == archive_only["slice"]]
            cells = [c for c in result["cells"] if c["slice"] == archive_only["slice"]]
            if len(selected) != 1 or len(cells) != 1 or cells[0]["status"] != "PENDING":
                result["cycle"] = {"status": "HOLD", "reason": "ARCHIVE_ONLY_NOT_DUE"}
                return result
            k = selected[0]
        timeout_pin = None
        if first_timeout is not None:
            k, timeout_pin = first_timeout
            if k not in eligible or batch_size != 1 or type(timeout_pin) is not str:
                result["cycle"] = {"status": "HOLD", "reason": "TIMEOUT_NOT_DUE"}
                return result
        # An optional source-defined guard runs after fresh classification and
        # resource admission, under the very lock inherited by the real worker.
        if before_dispatch is not None and not before_dispatch(result, k):
            result["cycle"] = {"status": "HOLD", "reason": "CALLER_STATE_CHANGED"}
            return result
        dev, ino = marker_identity(root)
        mono = time.monotonic()
        deadline = mono + 30
        if provider_cutoff is not None:
            if first_timeout is not None:
                raise CollectionHold("admission_deadline")
            deadline = mono + min(
                30,
                provider_window(
                    provider_cutoff, deadline, monotonic_clock=lambda: mono
                ),
            )
            provider_window(provider_cutoff, deadline)
        argv = [
            sys.executable,
            "-B",
            "-m",
            MODULE,
            str(root),
            k.subsystem,
            k.region,
            k.day.isoformat(),
            k.document_type,
            str(fd),
            pin,
            str(g),
            str(os.getpid()),
            str(dev),
            str(ino),
            str(deadline),
            "1",
            str(key_file),
            str(min(batch_size, cap)),
        ]
        if timeout_pin is not None:
            argv.append(timeout_pin)
        if archive_only is not None:
            argv.append(
                "archive-only="
                + json.dumps(
                    {"scope": archive_only, "cutoff": provider_cutoff.isoformat()},
                    sort_keys=True,
                    separators=(",", ":"),
                )
            )
        elif provider_cutoff is not None:
            argv.append(
                ("group-cutoff=" if strict_first else "cutoff=")
                + provider_cutoff.isoformat()
            )
        outcome = supervise_progress(argv, lock_fd=fd)
        result, _ = inspect(root, pin, queue, datetime.now(UTC))
        result["cycle"] = {
            "slice": ident(k),
            "status": "PASS" if outcome == "EXIT_OK" else "HOLD",
            "reason": None
            if outcome == "EXIT_OK"
            else outcome.name
            if type(outcome) is Failure
            else "SUPERVISOR_TIMEOUT"
            if outcome == "TIMEOUT_HOLD"
            else "UNCLASSIFIED",
        }
        return result


def worker(
    root,
    k,
    fd,
    admission,
    key_file,
    batch_size,
    progress_fd,
    first_timeout_sha256=None,
    provider_cutoff=None,
    archive_only=None,
    strict_first=False,
):
    from src.modules.tender_operator_agent_demo.settings import (
        get_zakupki_soap_settings,
    )

    admission_guard(root, k, fd, admission, full=True)
    if strict_first:
        from src.modules.daily_tender_run.soap_discovery import finite_group

        if (
            provider_cutoff != finite_group.CUTOFF
            or admission[0] != finite_group.PLAN_PIN
            or not finite_group.START <= datetime.now(UTC) < finite_group.CUTOFF
            or not date(2026, 12, 29) <= k.day <= date(2026, 12, 30)
            or k.region not in ("77", "78")
            or ident(k) == finite_group.CELL
            or archive_only is not None
            or first_timeout_sha256 is not None
            or not 1 <= batch_size <= 2
        ):
            raise CollectionHold("group_first_scope")
    if archive_only is not None:
        archive_scope(archive_only)
        if (
            ident(k) != archive_only["slice"]
            or first_timeout_sha256 is not None
            or provider_cutoff is None
            or batch_size != len(archive_only["indices"])
        ):
            raise CollectionHold("archive_only_scope")
    from src.modules.daily_tender_run.soap_discovery.streaming import StreamingTransport

    checked_key(key_file, root)
    q = GenerationQueue(root / "store")
    directory(root / "scratch")
    os.umask(0o077)
    gets = 0
    g = Path(admission[1])
    parent = int(admission[2])

    def source_window():
        gate = group_provider_window if strict_first else provider_window
        return gate(provider_cutoff, float(admission[5]))

    window = source_window if provider_cutoff is not None else None
    if window is not None:
        window()

    def progress():
        if window is not None:
            window()
        if os.getppid() != parent:
            raise ProgressStopped("parent_changed")
        notify(progress_fd)

    def ready():
        if window is not None:
            window()
        if gets >= governor_limit(
            read(g, 65536), datetime.now(UTC)
        ) or not queue_disk_admitted(root):
            return False
        admission_guard(root, k, fd, admission, full=True, continuing=True)
        if window is not None:
            window()
        return True

    def admit_listing():
        if archive_only is not None:
            raise CollectionHold("archive_only_listing_forbidden")
        if not ready():
            raise CollectionHold("governor_hold")

    def admit_get():
        nonlocal gets
        admission_guard(root, k, fd, admission, full=True, continuing=True)
        if gets >= governor_limit(read(g, 65536), datetime.now(UTC)):
            raise CollectionHold("governor_hold")
        if window is not None:
            window()
        gets += 1

    try:
        t = StreamingTransport(
            get_zakupki_soap_settings(),
            root / "scratch",
            admit_listing=admit_listing,
            space=lambda: queue_disk_admitted(root),
            progress=progress,
            admit=admit_get,
            **({"provider_window": window} if window is not None else {}),
            **({"strict_first": True} if strict_first else {}),
        )
    except Exception:  # noqa: BLE001 - private settings boundary
        raise FailureHold(Failure.SETTINGS_REJECTED) from None
    q.batch(
        k,
        t,
        key_file=key_file,
        clock=lambda: datetime.now(UTC),
        batch_size=batch_size,
        before_request=ready,
        progress=progress,
        first_timeout_sha256=first_timeout_sha256,
        **({"archive_only": archive_only} if archive_only is not None else {}),
        **({"strict_first": True} if strict_first else {}),
    )


def main(args):
    if len(args) not in (16, 17):
        return 2
    root, sub, region, day, typ, fd, *tail = args
    try:
        # The real progress supervisor appends its inherited pipe FD LAST.
        # All optional source-specific pins belong immediately before it.
        extra = tail[-2] if len(args) == 17 else None
        cutoff = None
        archive_only = None
        strict_first = False
        if extra is not None and extra.startswith("archive-only="):
            try:
                raw = extra[len("archive-only=") :]
                value = json.loads(raw)
                if (
                    type(value) is not dict
                    or set(value) != {"scope", "cutoff"}
                    or json.dumps(value, sort_keys=True, separators=(",", ":")) != raw
                ):
                    raise ValueError("archive scope")
                archive_only = archive_scope(value["scope"])
                cutoff = datetime.fromisoformat(value["cutoff"])
                if (
                    cutoff.utcoffset() != timedelta(0)
                    or cutoff.isoformat() != value["cutoff"]
                ):
                    raise ValueError("archive cutoff")
            except (ValueError, TypeError, KeyError):
                raise CollectionHold("archive_only_scope") from None
            extra = None
        elif extra is not None and extra.startswith(("cutoff=", "group-cutoff=")):
            try:
                strict_first = extra.startswith("group-cutoff=")
                value = extra.split("=", 1)[1]
                cutoff = datetime.fromisoformat(value)
            except ValueError:
                raise CollectionHold("admission_deadline") from None
            if cutoff.utcoffset() != timedelta(0) or cutoff.isoformat() != value:
                raise CollectionHold("admission_deadline")
            extra = None
        elif extra is not None and not re.fullmatch(r"[0-9a-f]{64}", extra):
            raise CollectionHold("admission_changed")
        worker(
            Path(root),
            SliceKey(sub, region, date.fromisoformat(day), typ),
            int(fd),
            tail[:7],
            Path(tail[7]),
            int(tail[8]),
            int(tail[-1]),
            extra,
            **({"provider_cutoff": cutoff} if cutoff is not None else {}),
            **({"archive_only": archive_only} if archive_only is not None else {}),
            **({"strict_first": True} if strict_first else {}),
        )
        return 0
    except Exception as exc:  # noqa: BLE001 - fixed worker status only
        return int(failure_code(exc))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
