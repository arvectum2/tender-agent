"""Bounded reviewed successors to exact pre-write failed analyses.

Caller holds daily, run and compute guards and rechecks read-only scope.
The review receipt is operator evidence, not authentication.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from contextlib import contextmanager, nullcontext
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


def _review_bytes(root, directory, review_sha, *, pinned_reviews=None):
    reviews = root / "reviewed-retries"
    with (
        _directory(reviews) if pinned_reviews is None else nullcontext(pinned_reviews)
    ) as fd:
        _same_directory(root, directory)
        _same_directory(reviews, fd)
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


_V1 = "reviewed_analysis_retry_v1"
_V2 = "reviewed_analysis_retry_v2"
_BASE_FIELDS = {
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
_CHAIN_FIELDS = {
    "initial_release",
    "initial_plan_sha256",
    "initial_journal_sha256",
    "previous_review_sha256",
}


def _validate_receipt(d, *, target_sha, release, plan_sha, count):
    if not isinstance(d, dict) or d.get("schema") not in (_V1, _V2):
        raise RuntimeError("review receipt scope mismatch")
    chained = d["schema"] == _V2
    required = _BASE_FIELDS | (_CHAIN_FIELDS if chained else set())
    if (
        set(d) != required
        or d["verdict"] != "NO_WRITE_CONFIRMED"
        or d["target_sha256"] != target_sha
        or d["release"] != release
        or d["plan_sha256"] != plan_sha
        or type(d["verified_chunks"]) is not int
        or d["verified_chunks"] != count
        or count <= 0
    ):
        raise RuntimeError("review receipt scope mismatch")
    for k in (
        "release",
        "previous_release",
        *(("initial_release",) if chained else ()),
    ):
        if not isinstance(d[k], str) or not re.fullmatch(r"[0-9a-f]{40}", d[k]):
            raise RuntimeError("review receipt scope mismatch")
    for k in required:
        if k.endswith("_sha256"):
            _hash(d[k])
    if chained and d["initial_journal_sha256"] == d["previous_journal_sha256"]:
        raise RuntimeError("ambiguous failed chain")


def _load_review(root, directory, review_sha, *, target, release, plan_sha, count):
    d = json.loads(_review_bytes(root, directory, review_sha))
    _validate_receipt(
        d,
        target_sha=identity_digest(target),
        release=release,
        plan_sha=plan_sha,
        count=count,
    )
    return d


def verify_failed_attempt(
    root, registry, review, *, previous_plan_sha, reports, initial_plan_sha=None
):
    if not re.fullmatch(r"[0-9]{19}", registry):
        raise ValueError("invalid registry")
    with _directory(root) as directory:
        _verify_failed_attempt(
            directory,
            registry,
            review,
            root=root,
            previous_plan_sha=previous_plan_sha,
            reports=reports,
            initial_plan_sha=initial_plan_sha,
        )
        _same_directory(root, directory)


def _consumed_name(registry, review):
    return registry + "-" + _hash(review["previous_journal_sha256"]) + ".consumed"


def _marker_bytes(review_sha, previous_journal_sha):
    return (
        json.dumps(
            {
                "review_sha256": review_sha,
                "previous_journal_sha256": previous_journal_sha,
            },
            sort_keys=True,
        )
        + "\n"
    ).encode()


def _admission_data(review, review_sha, previous_plan_sha):
    data = {
        "identity_sha256": review["plan_sha256"],
        "phase": "read_only_generation",
        "reviewed_retry_sha256": review_sha,
        "owner_confirmed_receipt_sha256": review_sha,
        "previous_journal_sha256": review["previous_journal_sha256"],
        "previous_plan_sha256": previous_plan_sha,
        "independent_review_sha256": review["independent_review_sha256"],
    }
    if review["schema"] == _V2:
        data.update({k: review[k] for k in _CHAIN_FIELDS})
    return data


def _prewrite_failure(directory, name, expected_sha, admitted, count):
    b = _private_bytes(directory, name)
    if hashlib.sha256(b).hexdigest() != expected_sha:
        raise RuntimeError("failed journal hash mismatch")
    rows = [json.loads(line) for line in b.splitlines()]
    expected = [
        ("admitted", admitted),
        ("analysis_started", {"verified_chunks": count}),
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
    return times


def _verify_failed_attempt(
    directory,
    registry,
    review,
    *,
    root,
    previous_plan_sha,
    reports,
    initial_plan_sha=None,
):
    names = os.listdir(directory)
    if _consumed_name(registry, review) in names:
        raise RuntimeError("retry already consumed")
    files = [
        name
        for name in names
        if name.startswith(registry + "-") and name.endswith(".jsonl")
    ]
    markers = [
        name
        for name in names
        if name.startswith(registry + "-") and name.endswith(".consumed")
    ]
    if previous_plan_sha != review["previous_plan_sha256"]:
        raise RuntimeError("historical analysis scope changed")
    count = review["verified_chunks"]
    checked = {}
    if review["schema"] == _V1:
        if len(files) != 1 or markers or initial_plan_sha is not None:
            raise RuntimeError("retry already consumed or ambiguous journal inventory")
        name = files[0]
        _prewrite_failure(
            directory,
            name,
            review["previous_journal_sha256"],
            {"identity_sha256": previous_plan_sha, "phase": "read_only_generation"},
            count,
        )
        checked[name] = review["previous_journal_sha256"]
    elif review["schema"] == _V2:
        # Exactly one prior reviewed retry may have failed before any write.
        # Never accept an arbitrary journal chain or a third exhausted attempt.
        if initial_plan_sha != review["initial_plan_sha256"]:
            raise RuntimeError("initial historical analysis scope changed")
        prior_sha = _hash(review["previous_review_sha256"])
        prior_name = registry + "-" + prior_sha + ".jsonl"
        initial_marker = (
            registry + "-" + _hash(review["initial_journal_sha256"]) + ".consumed"
        )
        if len(files) != 2 or prior_name not in files or markers != [initial_marker]:
            raise RuntimeError("ambiguous reviewed failure chain inventory")
        initial_name = next(n for n in files if n != prior_name)
        prior = json.loads(_review_bytes(root, directory, prior_sha))
        _validate_receipt(
            prior,
            target_sha=review["target_sha256"],
            release=review["previous_release"],
            plan_sha=previous_plan_sha,
            count=count,
        )
        if (
            prior["schema"] != _V1
            or prior["previous_release"] != review["initial_release"]
            or prior["previous_plan_sha256"] != initial_plan_sha
            or prior["previous_journal_sha256"] != review["initial_journal_sha256"]
        ):
            raise RuntimeError("prior reviewed receipt chain mismatch")
        expected_marker = _marker_bytes(prior_sha, review["initial_journal_sha256"])
        if _private_bytes(directory, initial_marker) != expected_marker:
            raise RuntimeError("prior consumption evidence changed")
        initial_times = _prewrite_failure(
            directory,
            initial_name,
            review["initial_journal_sha256"],
            {"identity_sha256": initial_plan_sha, "phase": "read_only_generation"},
            count,
        )
        prior_times = _prewrite_failure(
            directory,
            prior_name,
            review["previous_journal_sha256"],
            _admission_data(prior, prior_sha, initial_plan_sha),
            count,
        )
        if prior_times[0] < initial_times[-1]:
            raise RuntimeError("reviewed chain chronology changed")
        checked = {
            initial_name: review["initial_journal_sha256"],
            prior_name: review["previous_journal_sha256"],
            initial_marker: hashlib.sha256(expected_marker).hexdigest(),
        }
    else:
        raise RuntimeError("unknown review chain schema")
    with _directory(reports, private=False) as report_dir:
        require_empty_report_scope(reports, report_dir, registry)
    return checked


def require_empty_report_scope(reports, report_dir, registry):
    _same_directory(reports, report_dir, private=False)
    if any(
        name.startswith("analyze_tender_" + registry + "_recovery_")
        and name.endswith(".md")
        for name in os.listdir(report_dir)
    ):
        raise RuntimeError("nonempty report artifact scope")
    _same_directory(reports, report_dir, private=False)


@contextmanager
def reviewed_retry_journal(
    root,
    registry,
    *,
    review_sha,
    review,
    previous_plan_sha,
    reports,
    initial_plan_sha=None,
    report_directory_fd=None,
):
    # Durable consumption marker is keyed to the previous failed journal,
    # not the review SHA: deleting only the successor cannot re-enable it.
    # Same-UID destructive removal of all evidence is outside this contract.
    with (
        _directory(root) as directory,
        _directory(root / "reviewed-retries") as pinned_reviews,
        (
            _directory(reports, private=False)
            if report_directory_fd is None
            else nullcontext(report_directory_fd)
        ) as pinned_reports,
    ):
        _hash(review_sha)
        if not re.fullmatch(r"[0-9]{19}", registry):
            raise ValueError("invalid registry")

        def check_reviews():
            if (
                json.loads(
                    _review_bytes(
                        root, directory, review_sha, pinned_reviews=pinned_reviews
                    )
                )
                != review
            ):
                raise RuntimeError("review changed after admission")
            if review["schema"] == _V2:
                _review_bytes(
                    root,
                    directory,
                    review["previous_review_sha256"],
                    pinned_reviews=pinned_reviews,
                )

        check_reviews()
        checked = _verify_failed_attempt(
            directory,
            registry,
            review,
            root=root,
            previous_plan_sha=previous_plan_sha,
            reports=reports,
            initial_plan_sha=initial_plan_sha,
        )
        check_reviews()
        require_empty_report_scope(reports, pinned_reports, registry)
        _same_directory(root, directory)
        marker = _consumed_name(registry, review)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        marker_bytes = _marker_bytes(review_sha, review["previous_journal_sha256"])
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
                check_reviews()
                for ancestor, expected_sha in checked.items():
                    if (
                        hashlib.sha256(_private_bytes(directory, ancestor)).hexdigest()
                        != expected_sha
                    ):
                        raise RuntimeError("ancestor recovery evidence changed")
                if _private_bytes(directory, marker) != marker_bytes:
                    raise RuntimeError("consumption evidence changed")
                opened = os.fstat(f.fileno())
                linked = os.stat(name, dir_fd=directory, follow_symlinks=False)
                if opened.st_nlink != 1 or (opened.st_dev, opened.st_ino) != (
                    linked.st_dev,
                    linked.st_ino,
                ):
                    raise RuntimeError("successor journal identity changed")
                if event == "write_admitted":
                    require_empty_report_scope(reports, pinned_reports, registry)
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

            record("admitted", _admission_data(review, review_sha, previous_plan_sha))
            try:
                yield record
            except BaseException:
                record("requires_review", {"reason": "attempt_not_verified"})
                raise
