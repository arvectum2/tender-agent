"""One reviewed successor to an exact pre-write failed analysis.

Caller holds daily, run and compute guards and rechecks read-only scope.
The review receipt is operator evidence, not authentication.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from contextlib import contextmanager
from datetime import UTC, datetime

from scripts.ops.recover_daily_index import identity_digest, private_directory


def _hash(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("full evidence SHA256 required")
    return value


def _private_bytes(path, limit=1_000_000):
    if path.resolve() != path:
        raise RuntimeError("unsafe evidence path")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        s = os.fstat(f.fileno())
        if (
            not stat.S_ISREG(s.st_mode)
            or s.st_uid != os.getuid()
            or stat.S_IMODE(s.st_mode) != 0o600
            or s.st_nlink != 1
            or s.st_size > limit
        ):
            raise RuntimeError("unsafe evidence file")
        data = f.read(limit + 1)
        z = os.fstat(f.fileno())
        final = path.lstat()
        if (
            len(data) != s.st_size
            or (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
            != (z.st_dev, z.st_ino, z.st_size, z.st_mtime_ns, z.st_ctime_ns)
            or (z.st_dev, z.st_ino) != (final.st_dev, final.st_ino)
        ):
            raise RuntimeError("evidence changed while reading")
    return data


def load_review(root, review_sha, *, target, release, plan_sha, count):
    _hash(review_sha)
    private_directory(root)
    reviews = root / "reviewed-retries"
    private_directory(reviews)
    b = _private_bytes(reviews / (review_sha + ".json"), limit=16384)
    if hashlib.sha256(b).hexdigest() != review_sha:
        raise RuntimeError("review receipt hash mismatch")
    d = json.loads(b)
    required = {
        "schema",
        "verdict",
        "target_sha256",
        "previous_release",
        "previous_plan_sha256",
        "previous_journal_sha256",
        "release",
        "plan_sha256",
        "verified_chunks",
        "independent_review_sha256",
    }
    if (
        not isinstance(d, dict)
        or set(d) != required
        or d["schema"] != "reviewed_analysis_retry_v1"
        or d["verdict"] != "NO_WRITE_CONFIRMED"
        or d["target_sha256"] != identity_digest(target)
        or d["release"] != release
        or d["plan_sha256"] != plan_sha
        or type(d["verified_chunks"]) is not int
        or d["verified_chunks"] != count
        or count <= 0
        or not isinstance(d["previous_release"], str)
        or not re.fullmatch(r"[0-9a-f]{40}", d["previous_release"])
    ):
        raise RuntimeError("review receipt scope mismatch")
    for k in (
        "previous_plan_sha256",
        "previous_journal_sha256",
        "independent_review_sha256",
    ):
        _hash(d[k])
    evidence = _private_bytes(reviews / (d["independent_review_sha256"] + ".md"))
    if hashlib.sha256(evidence).hexdigest() != d["independent_review_sha256"]:
        raise RuntimeError("independent review evidence hash mismatch")
    return d


def verify_failed_attempt(root, registry, review, *, previous_plan_sha, reports):
    if not re.fullmatch(r"[0-9]{19}", registry):
        raise ValueError("invalid registry")
    private_directory(root)
    files = list(root.glob(registry + "-*.jsonl"))
    if len(files) != 1:
        raise RuntimeError("retry already consumed or ambiguous journal inventory")
    b = _private_bytes(files[0])
    if hashlib.sha256(b).hexdigest() != review["previous_journal_sha256"]:
        raise RuntimeError("failed journal hash mismatch")
    if previous_plan_sha != review["previous_plan_sha256"]:
        raise RuntimeError("historical analysis scope changed")
    rows = [json.loads(line) for line in b.splitlines()]
    expected = [
        (
            "admitted",
            {"identity_sha256": previous_plan_sha, "phase": "read_only_generation"},
        ),
        ("analysis_started", {"verified_chunks": review["verified_chunks"]}),
        ("requires_review", {"reason": "attempt_not_verified"}),
    ]
    if (
        not b.endswith(b"\n")
        or len(rows) != 3
        or any(set(r) != {"at", "event", "data"} for r in rows)
        or [(r["event"], r["data"]) for r in rows] != expected
    ):
        raise RuntimeError("journal is not an exact pre-write failed attempt")
    times = [datetime.fromisoformat(r["at"]) for r in rows]
    if any(t.tzinfo is None for t in times) or times != sorted(times):
        raise RuntimeError("invalid attempt chronology")
    if (
        reports.resolve() != reports
        or not reports.is_dir()
        or any(reports.glob("analyze_tender_" + registry + "_recovery_*.md"))
    ):
        raise RuntimeError("unsafe or nonempty report artifact scope")


@contextmanager
def reviewed_retry_journal(
    root, registry, *, review_sha, review, previous_plan_sha, reports
):
    # New journal consumes permission. Even an interrupted append blocks reuse.
    verify_failed_attempt(
        root, registry, review, previous_plan_sha=previous_plan_sha, reports=reports
    )
    path = root / (registry + "-" + _hash(review_sha) + ".jsonl")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
        directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)

        def record(event, data):
            f.write(
                json.dumps(
                    {"at": datetime.now(UTC).isoformat(), "event": event, "data": data}
                )
                + "\n"
            )
            f.flush()
            os.fsync(f.fileno())

        record(
            "admitted",
            {
                "identity_sha256": review["plan_sha256"],
                "phase": "read_only_generation",
                "reviewed_retry_sha256": review_sha,
                "previous_journal_sha256": review["previous_journal_sha256"],
                "previous_plan_sha256": previous_plan_sha,
                "independent_review_sha256": review["independent_review_sha256"],
            },
        )
        try:
            yield record
        except BaseException:
            record("requires_review", {"reason": "attempt_not_verified"})
            raise
