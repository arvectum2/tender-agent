"""Verify the latest saved SIBUR public slice, without requests or writes."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from scripts.ops.read_sionika_watch_status import RUN_ID, _pairs, _stamp, read_status
from scripts.research.commercial_watch import (
    MAX_FRESH_SNAPSHOT_AGE,
    MAX_INPUT_BYTES,
    MAX_PAGE_BYTES,
    _sibur_current,
)
from src.modules.tender_connectors.sibur.parser import page_url, parse_page

SCHEMA = "tender.sibur-private-source-slice/2"
SOURCE = "SIBUR_PUBLIC_LIST"
SHORTLIST_SCHEMA = "tender.sibur-private-shortlist/1"
CONTEXT_SCHEMA = "tender.sibur-private-shortlist/2"


def _dir(path):
    if not path.is_absolute() or path.resolve(strict=True) != path:
        raise ValueError("invalid evidence directory")
    s = path.stat()
    if (
        not stat.S_ISDIR(s.st_mode)
        or s.st_uid != os.getuid()
        or stat.S_IMODE(s.st_mode) != 0o700
    ):
        raise ValueError("invalid evidence custody")


def _blob(path, bound=MAX_INPUT_BYTES, *, curated=False):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as fp:
        s = os.fstat(fp.fileno())
        allowed = (0o600, 0o644) if curated else (0o600,)
        if (
            not stat.S_ISREG(s.st_mode)
            or s.st_uid != os.getuid()
            or stat.S_IMODE(s.st_mode) not in allowed
            or s.st_nlink != 1
            or not 0 < s.st_size <= bound
        ):
            raise ValueError("invalid evidence file")
        raw = fp.read(bound + 1)
        t = os.fstat(fp.fileno())
        if len(raw) != s.st_size or (
            s.st_mtime_ns,
            s.st_ctime_ns,
            s.st_nlink,
            s.st_size,
        ) != (t.st_mtime_ns, t.st_ctime_ns, t.st_nlink, t.st_size):
            raise ValueError("changing evidence file")
        return raw


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _status(now):
    return {
        "schema": SCHEMA,
        "source": SOURCE,
        "source_only": True,
        "evaluated_at_utc": now.isoformat(),
        "state": "UNAVAILABLE",
    }


def _completed_capture(watch_root, sibur_root, attempt_raw, report_id, finished, now, pin):
    """Bind a completed report to its own immutable receipt and actual capture."""
    attempt = json.loads(attempt_raw, object_pairs_hook=_pairs)
    report_started = datetime.strptime(report_id, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=UTC)
    runs = watch_root / "runs"
    report_dir = runs / report_id
    _dir(runs)
    _dir(report_dir)
    report_json = report_dir / "commercial-watch.json"
    raw_report = Path(attempt["report_json"])
    if (
        not raw_report.is_absolute()
        or ".." in raw_report.parts
        or str(raw_report) != attempt["report_json"]
        or raw_report.name != report_json.name
        or raw_report.parent.name != report_id
        or raw_report.is_symlink()
        or raw_report.parent.is_symlink()
        or raw_report.resolve(strict=True) != report_json
        or pin(watch_root / "last_success.json") != attempt_raw
        or pin(report_dir / "receipt.json") != attempt_raw
    ):
        raise ValueError("completed report custody mismatch")
    report_raw = pin(report_json)
    if _sha(report_raw) != attempt.get("report_json_sha256"):
        raise ValueError("completed report hash mismatch")
    report = json.loads(report_raw, object_pairs_hook=_pairs)
    generated = _stamp(report.get("generated_for_utc"), now)
    if (
        report.get("schema") != "arvectum_commercial_watch_v1"
        or generated != report_started
        or generated > finished
        or report.get("production_database_modified") is not False
        or report.get("submissions_sent") is not False
    ):
        raise ValueError("completed report scope mismatch")
    raw_path = attempt.get("sibur_capture")
    if (
        type(raw_path) is not str
        or report["source_paths"].get("sibur_capture") != raw_path
    ):
        raise ValueError("completed capture path mismatch")
    logical_capture = Path(raw_path)
    prefix = "daily-commercial-"
    if (
        not logical_capture.is_absolute()
        or ".." in logical_capture.parts
        or logical_capture.is_symlink()
        or not logical_capture.name.startswith(prefix)
        or str(logical_capture) != raw_path
        or logical_capture.parent.resolve(strict=True) != sibur_root
    ):
        raise ValueError("completed capture outside source root")
    snapshot = logical_capture.resolve(strict=True)
    if snapshot.parent != sibur_root or snapshot.name != logical_capture.name:
        raise ValueError("completed capture alias mismatch")
    capture_id = snapshot.name.removeprefix(prefix)
    if RUN_ID.fullmatch(capture_id) is None:
        raise ValueError("invalid capture run ID")
    capture_started = datetime.strptime(capture_id, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=UTC)
    if capture_started > report_started:
        raise ValueError("capture named after report")
    _dir(snapshot)
    pins = attempt["source_sha256"]
    summary = report["sibur"]["summary"]
    if (
        type(pins) is not dict
        or any(type(pins.get(k)) is not str for k in ("receipts.json", "normalized.json"))
        or type(summary["unexpired_relevant"]) is not int
        or type(attempt["sibur_relevant"]) is not int
        or summary["unexpired_relevant"] != attempt["sibur_relevant"]
    ):
        raise ValueError("completed SIBUR count mismatch")
    capture_observed = _stamp(summary["snapshot_at_utc"], now)
    return (
        snapshot,
        capture_id,
        capture_started,
        finished if capture_id == report_id else report_started,
        pins,
        capture_observed,
    )


def _evaluate(watch_root: Path, sibur_root: Path, older_watch: Path, *, now=None):
    """Project only validated source metadata. Never substitute a prior capture."""
    now = datetime.now(UTC) if now is None else now
    if now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(UTC)
    result = _status(now)
    try:
        _dir(watch_root)
        _dir(sibur_root)
        if older_watch.parent != sibur_root:
            raise ValueError("curated comparison outside source root")
        attempt_raw = _blob(watch_root / "last_attempt.json")
        watch = read_status(watch_root, now=now)
        attempt = watch["sionika"]["last_attempt"]
        if attempt["status"] not in {"blocked", "completed"}:
            return result, None
        run_id = attempt["run_id"]
        started = datetime.strptime(run_id, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=UTC)
        finished = _stamp(attempt.get("finished_at", attempt.get("completed_at")), now)
        if attempt["status"] == "blocked":
            started = _stamp(attempt["started_at"], now)
        files = {}

        def pin(path, bound=MAX_INPUT_BYTES, *, curated=False):
            raw = _blob(path, bound, curated=curated)
            files[path] = (_sha(raw), bound, curated)
            return raw

        completed_pins = completed_observed = None
        if attempt["status"] == "completed":
            (
                snapshot, run_id, started, finished, completed_pins, completed_observed
            ) = _completed_capture(
                watch_root, sibur_root, attempt_raw, run_id, finished, now, pin
            )
        else:
            snapshot = sibur_root / f"daily-commercial-{run_id}"
            _dir(snapshot)
        pin(older_watch, curated=True)
        receipt_raw = pin(snapshot / "receipts.json")
        normalized_raw = pin(snapshot / "normalized.json")
        if completed_pins is not None and (
            _sha(receipt_raw) != completed_pins.get("receipts.json")
            or _sha(normalized_raw) != completed_pins.get("normalized.json")
        ):
            raise ValueError("completed capture hash mismatch")
        receipt = json.loads(receipt_raw, object_pairs_hook=_pairs)
        count = receipt.get("announced_pages")
        if any(
            type(receipt.get(name)) is not int
            for name in ("validated_pages", "raw_rows", "unique_ids", "repeated_ids")
        ):
            raise ValueError("invalid receipt counts")
        if (
            type(count) is not int
            or not 1 <= count <= 40
            or type(receipt.get("pages")) is not list
            or len(receipt["pages"]) != count
        ):
            raise ValueError("invalid source pagination")
        expected_files = {"receipts.json", "normalized.json"} | {
            f"page-{i:03d}.json" for i in range(1, count + 1)
        }
        if {entry.name for entry in snapshot.iterdir()} != expected_files:
            raise ValueError("incomplete source file set")
        grouped = defaultdict(list)
        observed = []
        for i, page in enumerate(receipt["pages"], 1):
            at = _stamp(page.get("observed_at"), now)
            if (
                any(
                    type(page.get(name)) is not int
                    for name in ("page", "last_page", "rows", "bytes")
                )
                or page["page"] != i
            ):
                raise ValueError("page identity mismatch")
            if not started <= at <= finished or (observed and at < observed[-1]):
                raise ValueError("page clock outside receipt")
            observed.append(at)
            raw = pin(snapshot / f"page-{i:03d}.json", MAX_PAGE_BYTES)
            parsed = parse_page(raw, i)
            if (
                parsed.sha256 != page.get("sha256")
                or parsed.last_page != count
                or len(parsed.records) != page.get("rows")
                or len(raw) != page.get("bytes")
            ):
                raise ValueError("original page mismatch")
            for row in parsed.records:
                grouped[row["external_id"]].append(row)
        replay = [
            {"external_id": key, "observations": rows} for key, rows in grouped.items()
        ]
        if replay != json.loads(normalized_raw, object_pairs_hook=_pairs):
            raise ValueError("normalized records do not match original pages")
        if completed_observed is not None and completed_observed != max(observed):
            raise ValueError("completed capture observation time mismatch")
        valid_until = min(observed) + MAX_FRESH_SNAPSHOT_AGE
        stale = now > valid_until
        # Verify historical coverage at the capture cutoff for a stale slice,
        # but never emit its historical counts as current.
        candidates, summary = _sibur_current(
            snapshot, max(observed) if stale else now, older_watch
        )
        if summary["pages_sha_verified"] != count or summary[
            "unexpired_relevant"
        ] != len(candidates):
            raise ValueError("source summary mismatch")
        for path, (expected_sha, bound, curated) in files.items():
            if _sha(_blob(path, bound, curated=curated)) != expected_sha:
                raise ValueError("source changed during verification")
        if (
            attempt_raw != _blob(watch_root / "last_attempt.json")
            or watch != read_status(watch_root, now=now)
            or {entry.name for entry in snapshot.iterdir()} != expected_files
        ):
            raise ValueError("source context changed during verification")
        result.update(
            state="STALE" if stale else "VERIFIED_PUBLIC_SNAPSHOT",
            run_id=run_id,
            oldest_observed_at_utc=min(observed).isoformat(),
            observed_at_utc=max(observed).isoformat(),
            source_valid_until_utc=valid_until.isoformat(),
            pages_verified=count,
            source_receipt_sha256=_sha(receipt_raw),
            normalized_sha256=_sha(normalized_raw),
        )
        if not stale:
            result.update(
                public_source_ids=summary["public_source_ids"],
                relevant_unexpired=len(candidates),
                shortlist=min(14, len(candidates)),
            )
        return result, None if stale else candidates
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RecursionError,
        OverflowError,
    ):
        return _status(now), None


def read_sibur(watch_root: Path, sibur_root: Path, older_watch: Path, *, now=None):
    """Return the existing minimal V2 metadata only."""
    status, _ = _evaluate(watch_root, sibur_root, older_watch, now=now)
    return status


def _project_items(scope, candidates, *, with_context=False):
    if len(candidates) != scope["relevant_unexpired"]:
        raise ValueError("shortlist count mismatch")
    urls = {page_url(page) for page in range(1, scope["pages_verified"] + 1)}
    now = datetime.fromisoformat(scope["evaluated_at_utc"])
    oldest = _stamp(scope["oldest_observed_at_utc"], now)
    newest = _stamp(scope["observed_at_utc"], now)

    def order(c):
        return (
            -c["priority_score"],
            c["deadline_utc"] or "9999-12-31T00:00:00+00:00",
            c["external_id"],
        )

    items = []
    for c in sorted(candidates, key=order)[:14]:
        title = c["title"]
        url = c["first_party_source_url"]
        deadline = c["deadline_as_published"]
        precision = c["deadline_precision"]
        seen = _stamp(c["observed_at_utc"], now)
        if (
            not isinstance(title, str)
            or not title.strip()
            or len(title.encode("utf-8")) > 2048
            or not title.isprintable()
            or url not in urls
            or not oldest <= seen <= newest
            or precision not in {"date_only", "exact_time"}
            or not isinstance(deadline, str)
            or len(deadline) > 24
        ):
            raise ValueError("invalid shortlist projection")
        fmt = "%d.%m.%Y" if precision == "date_only" else "%d.%m.%Y %H:%M:%S"
        datetime.strptime(deadline, fmt)
        item = {
            "title": title,
            "url": url,
            "deadline": deadline,
            "deadline_precision": precision,
            "source_time_utc": c["observed_at_utc"],
        }
        if with_context:
            organizer = c.get("organizer_as_published")
            # The public SIBUR list reports organizer text, not legal buyer or
            # a declared price. Keep the latter unknown even if another source
            # (such as GEH) includes them in a shared candidate type.
            if not (
                isinstance(organizer, str)
                and organizer.strip()
                and organizer.isprintable()
                and len(organizer.encode("utf-8")) <= 2048
            ):
                organizer = None
            item.update(
                organizer_as_published=organizer,
                buyer_as_published=None,
                price_as_published=None,
            )
        items.append(item)
    if len(items) != scope["shortlist"]:
        raise ValueError("shortlist cardinality mismatch")
    return items


def read_sibur_shortlist(
    watch_root: Path,
    sibur_root: Path,
    older_watch: Path,
    *,
    now=None,
    with_context=False,
):
    """Separate private list: official registry pages, never direct-card claims."""
    scope, candidates = _evaluate(watch_root, sibur_root, older_watch, now=now)
    result = {
        "schema": CONTEXT_SCHEMA if with_context else SHORTLIST_SCHEMA,
        "state": "UNAVAILABLE",
        "scope": scope,
        "link_kind": "OFFICIAL_REGISTRY_PAGE",
        "items": None,
    }
    if with_context:
        result["context_kind"] = "ORGANIZER_AS_PUBLISHED_NOT_BUYER"
    if scope["state"] == "STALE":
        result["state"] = "STALE"
    elif scope["state"] == "VERIFIED_PUBLIC_SNAPSHOT" and candidates is not None:
        try:
            result["items"] = _project_items(
                scope, candidates, with_context=with_context
            )
            result["state"] = "VERIFIED_PUBLIC_SHORTLIST"
        except (ValueError, TypeError, KeyError, OverflowError, AttributeError):
            # Keep independently verified source coverage but never expose an
            # invalid candidate as a link, or substitute stale historical rows.
            pass
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--sibur-root", required=True, type=Path)
    parser.add_argument("--older-watch", required=True, type=Path)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "--shortlist",
        action="store_true",
        help="Private bounded official registry shortlist",
    )
    selection.add_argument(
        "--shortlist-context",
        action="store_true",
        help="Shortlist with published organizer context",
    )
    args = parser.parse_args(argv)
    if args.shortlist or args.shortlist_context:
        result = read_sibur_shortlist(
            args.root,
            args.sibur_root,
            args.older_watch,
            with_context=args.shortlist_context,
        )
    else:
        result = read_sibur(args.root, args.sibur_root, args.older_watch)
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return 2 if result["state"] == "UNAVAILABLE" else 0


if __name__ == "__main__":
    raise SystemExit(main())
