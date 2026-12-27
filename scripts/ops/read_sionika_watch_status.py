"""Read and project only the private SIBUR/GEH watch's receipt metadata."""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
from datetime import UTC, datetime
from pathlib import Path

SCHEMA = "tender.owner-status-input/1"
SOURCE = "SIONIKA_GEH_SIBUR_COMMERCIAL_WATCH"
MAX_RECEIPT = 256 * 1024
RUN_ID = re.compile(r"[0-9]{8}T[0-9]{12}Z")
ATTEMPT = "last_attempt.json"
SUCCESS = "last_success.json"


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate field")
        result[key] = value
    return result


def _read(root_fd, name, *, optional=False):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=root_fd)
    except FileNotFoundError:
        if optional:
            return None
        raise
    with os.fdopen(fd, "rb") as stream:
        meta = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(meta.st_mode)
            or stat.S_IMODE(meta.st_mode) != 0o600
            or meta.st_uid != os.getuid()
            or meta.st_nlink != 1
            or not 0 < meta.st_size <= MAX_RECEIPT
        ):
            raise ValueError("invalid receipt custody")
        raw = stream.read(MAX_RECEIPT + 1)
        after = os.fstat(stream.fileno())
        if len(raw) != meta.st_size or (
            after.st_size,
            after.st_mtime_ns,
            after.st_ctime_ns,
            after.st_nlink,
        ) != (meta.st_size, meta.st_mtime_ns, meta.st_ctime_ns, meta.st_nlink):
            raise ValueError("receipt changed during read")
        return raw


def _stamp(raw, now):
    if type(raw) is not str or not 20 <= len(raw) <= 35:
        raise ValueError("invalid timestamp")
    stamp = datetime.fromisoformat(raw)
    if stamp.tzinfo is None or stamp.utcoffset() != UTC.utcoffset(stamp) or stamp > now:
        raise ValueError("invalid timestamp")
    if raw not in (stamp.isoformat(), stamp.isoformat().replace("+00:00", "Z")):
        raise ValueError("noncanonical timestamp")
    return stamp


def _pointer(raw, now, *, success=False):
    value = json.loads(raw, object_pairs_hook=_pairs)
    if type(value) is not dict:
        raise ValueError("invalid receipt")
    status = value.get("status")
    rid = value.get("run_id")
    if type(rid) is not str or RUN_ID.fullmatch(rid) is None:
        raise ValueError("invalid run ID")
    run = datetime.strptime(rid, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=UTC)
    result = {"source_schema": "UNVERSIONED_RECEIPT", "status": status, "run_id": rid}
    if status == "completed":
        if (
            value.get("production_database_modified") is not False
            or value.get("external_submissions_sent") is not False
        ):
            raise ValueError("invalid receipt scope")
        keys = ("completed_at",)
        for key in ("sibur_relevant", "geh_relevant"):
            count = value.get(key)
            if type(count) is int and 0 <= count <= 1_000_000:
                result[key] = count
    elif not success and status == "in_progress":
        keys = ("started_at",)
    elif not success and status == "blocked":
        keys = ("started_at", "finished_at")
    else:
        raise ValueError("invalid receipt status")
    at = run
    for key in keys:
        stamp = _stamp(value.get(key), now)
        if stamp < at:
            raise ValueError("nonmonotonic timestamp")
        at = stamp
        result[key] = value[key]
    return result, at


def read_status(root: Path, *, now: datetime | None = None):
    """Return observation metadata, not report contents or freshness claims."""
    now = datetime.now(UTC) if now is None else now
    if now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if not root.is_absolute() or root.resolve(strict=True) != root:
        raise ValueError("invalid private receipt directory")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        d = os.fstat(fd)
        if d.st_uid != os.getuid() or stat.S_IMODE(d.st_mode) != 0o700:
            raise ValueError("invalid private receipt directory")
        attempt_raw = _read(fd, ATTEMPT)
        success_raw = _read(fd, SUCCESS, optional=True)
        if (attempt_raw, success_raw) != (
            _read(fd, ATTEMPT),
            _read(fd, SUCCESS, optional=True),
        ):
            raise ValueError("inconsistent receipt snapshot")
    finally:
        os.close(fd)
    attempt, at = _pointer(attempt_raw, now)
    payload = {"source": SOURCE, "last_attempt": attempt}
    if success_raw is not None:
        past, past_at = _pointer(success_raw, now, success=True)
        if past_at > at or (
            attempt["status"] != "completed"
            and (
                past["run_id"] == attempt["run_id"]
                or past_at > _stamp(attempt["started_at"], now)
            )
        ):
            raise ValueError("inconsistent receipt lineage")
        payload["last_success"] = past
    if attempt["status"] == "completed" and attempt_raw != success_raw:
        raise ValueError("inconsistent completed receipts")
    return {"schema": SCHEMA, "sionika": payload}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        data = read_status(args.root)
    except (OSError, ValueError, OverflowError, RecursionError):
        print("SIONIKA_STATUS_UNAVAILABLE", file=sys.stderr)
        return 2
    print(json.dumps(data, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
