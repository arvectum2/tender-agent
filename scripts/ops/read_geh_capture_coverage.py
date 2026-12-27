"""Verify GEH captured-list coverage only; never ingest, fetch, or rank tenders."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
from datetime import UTC, datetime
from pathlib import Path

from scripts.research.commercial_watch import (
    MAX_FRESH_SNAPSHOT_AGE,
    MAX_INPUT_BYTES,
    MAX_PAGE_BYTES,
)
from scripts.research.run_geh_fresh_cycle import MAX_PAGES, plan_for

SCHEMA = "tender.geh-source-coverage/1"
SNAP = re.compile(r"geh-active-refresh-\d{8}T\d{6}Z")
STAGES = {
    "preflight",
    "reconciled",
    "fresh_MI_backup",
    "backups_verified",
    "inflight",
    "verified",
    "no_new",
    "stopped_before_dispatch",
}


def _private_dir(path):
    if not path.is_absolute() or path.resolve(strict=True) != path:
        raise ValueError("source directory identity")
    s = path.stat()
    if (
        not stat.S_ISDIR(s.st_mode)
        or s.st_uid != os.getuid()
        or stat.S_IMODE(s.st_mode) != 0o700
    ):
        raise ValueError("source directory custody")


def _read(path, bound):
    if path.resolve(strict=True) != path:
        raise ValueError("source identity")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as fp:
        s = os.fstat(fp.fileno())
        if (
            not stat.S_ISREG(s.st_mode)
            or s.st_uid != os.getuid()
            or stat.S_IMODE(s.st_mode) != 0o600
            or s.st_nlink != 1
            or not 0 < s.st_size <= bound
            or not os.path.samestat(s, path.lstat())
        ):
            raise ValueError("source file custody")
        raw = fp.read(bound + 1)
        t = os.fstat(fp.fileno())
        if (
            not os.path.samestat(t, path.lstat())
            or path.resolve(strict=True) != path
            or len(raw) != s.st_size
            or (s.st_size, s.st_mtime_ns, s.st_ctime_ns, s.st_nlink)
            != (t.st_size, t.st_mtime_ns, t.st_ctime_ns, t.st_nlink)
        ):
            raise ValueError("changing source")
        return raw


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate field")
        result[key] = value
    return result


def _stamp(raw, now):
    if type(raw) is not str or not 20 <= len(raw) <= 35:
        raise ValueError("source time")
    t = datetime.fromisoformat(raw)
    if t.utcoffset() != UTC.utcoffset(t) or t > now:
        raise ValueError("source time")
    if raw not in (t.isoformat(), t.isoformat().replace("+00:00", "Z")):
        raise ValueError("source clock format")
    return t


def _latest(root):
    entries = sorted(path for path in root.iterdir() if SNAP.fullmatch(path.name))
    if not entries:
        raise ValueError("no GEH snapshots")
    return entries[-1]


def read_coverage(root: Path, *, now=None):
    now = datetime.now(UTC) if now is None else now
    if now.utcoffset() is None:
        raise ValueError("clock")
    now = now.astimezone(UTC)
    base = {
        "schema": SCHEMA,
        "capture_state": "UNAVAILABLE",
        "evaluated_at_utc": now.isoformat(),
        "admission_verified": False,
        "current_shortlist_confirmed": False,
        "market_complete": False,
    }
    try:
        _private_dir(root)
        snap = _latest(root)
        _private_dir(snap)
        pins = {}

        def pin(rel, bound=MAX_INPUT_BYTES):
            raw = _read(snap / rel, bound)
            pins[rel] = (hashlib.sha256(raw).hexdigest(), bound)
            return raw

        def obj(rel):
            return json.loads(pin(rel), object_pairs_hook=_pairs)

        c = obj("capture-status.json")
        cy = obj("cycle-status.json")
        r = obj("gpb-geh-section-receipts.json")
        plan = obj("verified-active-plan.json")
        review = obj("review.json")
        if (
            cy["status"] not in ("blocked", "completed")
            or cy["source"] != "etp_gpb"
            or cy["scope"] != "geh_group"
        ):
            return base
        created = _stamp(cy["created_at"], now)
        finished = _stamp(cy["finished_at"], now)
        started = datetime.strptime(
            snap.name.removeprefix("geh-active-refresh-"), "%Y%m%dT%H%M%SZ"
        ).replace(tzinfo=UTC)
        if not started <= created < finished:
            raise ValueError("capture clocks")
        n = c["expected_pages"]
        if (
            type(n) is not int
            or not 1 <= n <= MAX_PAGES
            or c["complete"] is not True
            or c["failed"] != []
            or type(c["verified_pages"]) is not int
            or c["verified_pages"] != n
            or not isinstance(r, list)
            or len(r) != n
        ):
            raise ValueError("capture coverage")
        observed = []
        rows = 0
        for pg, evidence in enumerate(r, 1):
            if (
                evidence["name"] != f"geh_active_p{pg}"
                or type(evidence["current_page"]) is not int
                or evidence["current_page"] != pg
                or type(evidence["rows"]) is not int
                or evidence["rows"] < 0
                or type(evidence["advertised_last_page"]) is not int
                or evidence["advertised_last_page"] != n
            ):
                raise ValueError("source receipt page")
            obs = _stamp(evidence["observed_at"], now)
            # The deployed collector may complete pages out of order.
            if not created <= obs <= finished:
                raise ValueError("source receipt clock")
            observed.append(obs)
            name = f"geh_active_p{pg}.html"
            pin(name, MAX_PAGE_BYTES)
            if pins[name][0] != evidence["sha256"]:
                raise ValueError("source page hash")
            rows += evidence["rows"]
        if not max(observed) <= _stamp(c["observed_utc"], now) <= finished:
            raise ValueError("capture cutoff")
        a, rev = plan_for(snap)
        if (
            any(
                type(cy.get(k)) is not int
                for k in (
                    "source_rows",
                    "accepted",
                    "review",
                    "pages",
                    "reported_pages",
                )
            )
            or a != plan
            or rev != review
            or len(a) + len(rev) != rows
            or cy["source_rows"] != rows
            or cy["accepted"] != len(a)
            or cy["review"] != len(rev)
            or cy["pages"] != n
            or cy["reported_pages"] != n
            or cy["plan_sha256"] != pins["verified-active-plan.json"][0]
        ):
            raise ValueError("source replay mismatch")
        ingest_status = "NOT_RECORDED"
        ingest_stage = "UNKNOWN"
        ingest_path = snap / "guarded-ingest"
        ingest_present = ingest_path.exists() or ingest_path.is_symlink()
        if ingest_present:
            _private_dir(ingest_path)
            state_path = ingest_path / "state.json"
            if state_path.exists() or state_path.is_symlink():
                state = obj("guarded-ingest/state.json")
                if state.get("plan_sha256") != pins["verified-active-plan.json"][0]:
                    raise ValueError("ingest plan mismatch")
                if state.get("status") in {"in_progress", "blocked", "completed"}:
                    ingest_status = state["status"]
                if state.get("stage") in STAGES:
                    ingest_stage = state["stage"]
        for rel, (digest, bound) in pins.items():
            if hashlib.sha256(_read(snap / rel, bound)).hexdigest() != digest:
                raise ValueError("source changed during replay")
        if snap != _latest(root) or ingest_present != (
            ingest_path.exists() or ingest_path.is_symlink()
        ):
            raise ValueError("latest capture changed")
        if (
            ingest_present
            and "guarded-ingest/state.json" not in pins
            and (
                (ingest_path / "state.json").exists()
                or (ingest_path / "state.json").is_symlink()
            )
        ):
            raise ValueError("ingest state changed")
        limit = min(observed) + MAX_FRESH_SNAPSHOT_AGE
        return base | {
            "capture_state": "VERIFIED_SOURCE_ONLY" if now <= limit else "STALE",
            "snapshot_id": snap.name,
            "from_utc": min(observed).isoformat(),
            "through_utc": max(observed).isoformat(),
            "source_valid_until_utc": limit.isoformat(),
            "pages_verified": n,
            "source_rows": rows,
            "accepted_plan_rows": len(a),
            "review_rows": len(rev),
            "recorded_cycle_status": cy["status"],
            "recorded_ingest_status": ingest_status,
            "recorded_ingest_stage": ingest_stage,
            "source_receipt_sha256": pins["gpb-geh-section-receipts.json"][0],
            "plan_sha256": pins["verified-active-plan.json"][0],
            "review_sha256": pins["review.json"][0],
        }
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        RecursionError,
        OverflowError,
    ):
        return base


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args(argv)
    result = read_coverage(args.root)
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return 2 if result["capture_state"] == "UNAVAILABLE" else 0


if __name__ == "__main__":
    raise SystemExit(main())
