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

from scripts.ops.recover_daily_index import identity_digest


def _hash(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("full evidence SHA256 required")
    return value


def require_owner_confirmation(review_sha, owner_sha):
    if review_sha is None and owner_sha is None:
        return
    if _hash(review_sha) != _hash(owner_sha):
        raise RuntimeError("exact owner-approved retry receipt required")


@contextmanager
def _directory(path, *, private=True):
    if not path.is_absolute() or path.resolve() != path:
        raise RuntimeError("unsafe evidence directory")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for component in path.parts[1:]:
            child = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        if private and (info.st_uid != os.getuid() or info.st_mode & 0o077):
            raise RuntimeError("unsafe private directory")
        yield fd
    finally:
        os.close(fd)


def _same_directory(path, fd, *, private=True):
    with _directory(path, private=private) as current:
        a, b = os.fstat(fd), os.fstat(current)
        if (a.st_dev, a.st_ino) != (b.st_dev, b.st_ino):
            raise RuntimeError("evidence directory identity changed")


def _private_bytes(directory, name, limit=1_000_000):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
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
        final = os.stat(name, dir_fd=directory, follow_symlinks=False)
        if (
            len(data) != s.st_size
            or (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
            != (z.st_dev, z.st_ino, z.st_size, z.st_mtime_ns, z.st_ctime_ns)
            or (z.st_dev, z.st_ino, z.st_size, z.st_mtime_ns, z.st_ctime_ns)
            != (
                final.st_dev,
                final.st_ino,
                final.st_size,
                final.st_mtime_ns,
                final.st_ctime_ns,
            )
        ):
            raise RuntimeError("evidence changed while reading")
    return data


def load_review(root, review_sha, *, target, release, plan_sha, count):
    _hash(review_sha)
    with _directory(root) as directory:
        return _load_review(
            root,
            directory,
            review_sha,
            target=target,
            release=release,
            plan_sha=plan_sha,
            count=count,
        )


def _review_bytes(root, directory, review_sha):
    reviews = root / "reviewed-retries"
    with _directory(reviews) as fd:
        _same_directory(root, directory)
        b = _private_bytes(fd, review_sha + ".json", limit=16384)
        if hashlib.sha256(b).hexdigest() != review_sha:
            raise RuntimeError("review receipt hash mismatch")
        d = json.loads(b)
        evidence_sha = _hash(d["independent_review_sha256"])
        evidence = _private_bytes(fd, evidence_sha + ".md")
        if hashlib.sha256(evidence).hexdigest() != evidence_sha:
            raise RuntimeError("independent review evidence hash mismatch")
        _same_directory(reviews, fd)
        _same_directory(root, directory)
        return b


def _load_review(root, directory, review_sha, *, target, release, plan_sha, count):
    b = _review_bytes(root, directory, review_sha)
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
    return d


def verify_failed_attempt(root, registry, review, *, previous_plan_sha, reports):
    if not re.fullmatch(r"[0-9]{19}", registry):
        raise ValueError("invalid registry")
    with _directory(root) as directory:
        _verify_failed_attempt(
            directory,
            registry,
            review,
            previous_plan_sha=previous_plan_sha,
            reports=reports,
        )
        _same_directory(root, directory)


def _consumed_name(registry, review):
    return registry + "-" + _hash(review["previous_journal_sha256"]) + ".consumed"


def _verify_failed_attempt(directory, registry, review, *, previous_plan_sha, reports):
    names = os.listdir(directory)
    if _consumed_name(registry, review) in names:
        raise RuntimeError("retry already consumed")
    files = [
        name
        for name in names
        if name.startswith(registry + "-") and name.endswith(".jsonl")
    ]
    if len(files) != 1:
        raise RuntimeError("retry already consumed or ambiguous journal inventory")
    b = _private_bytes(directory, files[0])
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
    with _directory(reports, private=False) as report_dir:
        if any(
            name.startswith("analyze_tender_" + registry + "_recovery_")
            and name.endswith(".md")
            for name in os.listdir(report_dir)
        ):
            raise RuntimeError("nonempty report artifact scope")
        _same_directory(reports, report_dir, private=False)


@contextmanager
def reviewed_retry_journal(
    root, registry, *, review_sha, review, previous_plan_sha, reports
):
    # Durable consumption marker is keyed to the previous failed journal,
    # not the review SHA: deleting only the successor cannot re-enable it.
    # Same-UID destructive removal of all evidence is outside this contract.
    with _directory(root) as directory:
        _hash(review_sha)
        if not re.fullmatch(r"[0-9]{19}", registry):
            raise ValueError("invalid registry")
        if json.loads(_review_bytes(root, directory, review_sha)) != review:
            raise RuntimeError("review changed after admission")
        _verify_failed_attempt(
            directory,
            registry,
            review,
            previous_plan_sha=previous_plan_sha,
            reports=reports,
        )
        _same_directory(root, directory)
        marker = _consumed_name(registry, review)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        marker_bytes = (
            json.dumps(
                {
                    "review_sha256": review_sha,
                    "previous_journal_sha256": review["previous_journal_sha256"],
                },
                sort_keys=True,
            )
            + "\n"
        ).encode()
        with os.fdopen(
            os.open(marker, flags, 0o600, dir_fd=directory), "wb"
        ) as consumed:
            consumed.write(marker_bytes)
            consumed.flush()
            os.fsync(consumed.fileno())
        os.fsync(directory)
        _same_directory(root, directory)
        name = registry + "-" + review_sha + ".jsonl"
        fd = os.open(name, flags, 0o600, dir_fd=directory)
        with os.fdopen(fd, "w") as f:
            os.fsync(directory)

            def record(event, data):
                _same_directory(root, directory)
                if _private_bytes(directory, marker) != marker_bytes:
                    raise RuntimeError("consumption evidence changed")
                opened = os.fstat(f.fileno())
                linked = os.stat(name, dir_fd=directory, follow_symlinks=False)
                if opened.st_nlink != 1 or (opened.st_dev, opened.st_ino) != (
                    linked.st_dev,
                    linked.st_ino,
                ):
                    raise RuntimeError("successor journal identity changed")
                f.write(
                    json.dumps(
                        {
                            "at": datetime.now(UTC).isoformat(),
                            "event": event,
                            "data": data,
                        }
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
                    "owner_confirmed_receipt_sha256": review_sha,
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
