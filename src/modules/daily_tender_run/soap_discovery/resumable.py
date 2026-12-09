"""Bounded private collector, with immutable attempts and content-addressed ZIPs.
Single-host cooperative writers, no defense against hostile same-UID rollback.
The transport is injected; ambiguous or stale attempts need explicit review.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import stat
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

from src.modules.daily_tender_run.soap_discovery.soap_catalog import (
    MAX_ARCHIVES,
    MAX_BATCH_BYTES,
    MAX_RECEIPT_BYTES,
    MAX_SLICES,
    Evidence,
    SliceKey,
    scan_slice,
    unique_object,
    verify,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import (
    MAX_ZIP,
    digest,
)


class CollectionHold(RuntimeError):
    pass


def syncdir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def directory(path):
    if not path.is_dir() or path.is_symlink() or path.resolve() != path:
        raise CollectionHold("directory_identity")
    s = path.stat()
    if s.st_uid != os.getuid() or stat.S_IMODE(s.st_mode) != 0o700:
        raise CollectionHold("directory_permissions")


def read(path, cap):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        s = os.fstat(fd)
        if (
            not stat.S_ISREG(s.st_mode)
            or s.st_nlink != 1
            or s.st_uid != os.getuid()
            or stat.S_IMODE(s.st_mode) != 0o600
            or s.st_size > cap
        ):
            raise CollectionHold("file_identity_or_cap")
        with os.fdopen(os.dup(fd), "rb") as f:
            b = f.read(cap + 1)
        if len(b) != s.st_size or not os.path.samestat(s, path.lstat()):
            raise CollectionHold("file_changed")
        return b
    finally:
        os.close(fd)


def put(path, b):
    # No overwrite; incomplete writes remain detectable.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(b)
        f.flush()
        os.fsync(f.fileno())
    syncdir(path.parent)


def js(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def load(path):
    return json.loads(read(path, MAX_RECEIPT_BYTES), object_pairs_hook=unique_object)


def ident(k):
    prefix = f"{k.subsystem}-{k.day.isoformat()}-{k.region}"
    # Preserve R1 keys for default document types. New types never alias them.
    return (
        prefix
        if k.document_type in ("epNotificationEF2020", "purchaseNotice")
        else f"{prefix}-{k.document_type}"
    )


class Store:
    def __init__(self, root):
        self.root = Path(root)
        directory(self.root)
        self.blobs = self.root / "blobs"
        self.cells = self.root / "cells"
        directory(self.blobs)
        directory(self.cells)

    @classmethod
    def create(cls, root):
        root = Path(root)
        root.mkdir(mode=0o700)
        directory(root)
        for name in ("blobs", "cells"):
            (root / name).mkdir(mode=0o700)
        put(root / "lock", b"")
        syncdir(root.parent)
        return cls(root)

    @contextmanager
    def locked(self):
        directory(self.root)
        directory(self.blobs)
        directory(self.cells)
        p = self.root / "lock"
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            st = os.fstat(fd)
            if (
                not stat.S_ISREG(st.st_mode)
                or st.st_uid != os.getuid()
                or st.st_nlink != 1
                or stat.S_IMODE(st.st_mode) != 0o600
                or not os.path.samestat(st, p.lstat())
            ):
                raise CollectionHold("lock_identity")
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as e:
                raise CollectionHold("busy") from e
            if not os.path.samestat(st, p.lstat()):
                raise CollectionHold("lock_changed")
            yield
            if not os.path.samestat(st, p.lstat()):
                raise CollectionHold("lock_changed")
        finally:
            os.close(fd)

    def blob(self, raw):
        if type(raw) is not bytes or len(raw) > MAX_ZIP:
            raise CollectionHold("archive_cap")
        h = digest(raw)
        p = self.blobs / h
        if os.path.lexists(p):
            if read(p, MAX_ZIP) != raw:
                raise CollectionHold("blob_conflict")
        else:
            put(p, raw)
        return h

    def existing(self, k, now, max_age):
        if os.path.lexists(self.root / "queue-format"):
            raise CollectionHold("queue_format")
        d = self.cells / ident(k)
        if not os.path.lexists(d):
            return None
        directory(d)
        intent = read(d / "intent.json", MAX_RECEIPT_BYTES)
        if not os.path.lexists(d / "commit.json"):
            raise CollectionHold("unresolved_attempt")
        c = load(d / "commit.json")
        r = read(d / "receipt.json", MAX_RECEIPT_BYTES)
        if c.get("intent_sha256") != digest(intent) or c.get(
            "receipt_sha256"
        ) != digest(r):
            raise CollectionHold("receipt_binding")
        hashes = c.get("archives")
        if (
            not isinstance(hashes, list)
            or not 1 <= len(hashes) <= MAX_ARCHIVES
            or any(
                not isinstance(h, str) or not re.fullmatch("[a-f0-9]{64}", h)
                for h in hashes
            )
        ):
            raise CollectionHold("manifest")
        archives = tuple(read(self.blobs / h, MAX_ZIP) for h in hashes)
        if sum(map(len, archives)) > MAX_BATCH_BYTES or any(
            digest(b) != h for b, h in zip(archives, hashes, strict=True)
        ):
            raise CollectionHold("blob_binding")
        e = Evidence(r, digest(r), archives)
        if verify(k, e, now, max_age).status != "VERIFIED_SLICE":
            raise CollectionHold("stored_evidence_not_verified")
        return e

    def begin(self, k, now):
        d = self.cells / ident(k)
        d.mkdir(mode=0o700)
        syncdir(self.cells)
        intent = js({"slice": ident(k), "attempt_utc": now.isoformat()})
        put(d / "intent.json", intent)
        return d, intent

    def commit(self, d, intent, e):
        hashes = [self.blob(b) for b in e.archives]
        put(d / "receipt.json", e.receipt_bytes)
        put(
            d / "commit.json",
            js(
                {
                    "intent_sha256": digest(intent),
                    "receipt_sha256": e.receipt_sha256,
                    "archives": hashes,
                }
            ),
        )

    def admit(self, k, e, *, now, max_age):
        """Import exact previously collected evidence; does not call source."""
        with self.locked():
            if (
                verify(k, e, now, max_age).status != "VERIFIED_SLICE"
                or sum(map(len, e.archives)) > MAX_BATCH_BYTES
            ):
                raise CollectionHold("admission_invalid")
            old = self.existing(k, now, max_age)
            if old is not None:
                if old != e:
                    raise CollectionHold("already_committed_different_evidence")
                return False
            d, intent = self.begin(k, now)
            self.commit(d, intent, e)
            return True

    def collect(self, keys, fetch, *, clock, max_age, budget):
        if (
            not keys
            or len(keys) > MAX_SLICES
            or len(set(keys)) != len(keys)
            or any(type(k) is not SliceKey for k in keys)
            or type(budget) is not int
            or not 0 <= budget <= MAX_SLICES
        ):
            raise ValueError("scope_or_budget")
        if max_age <= timedelta(0) or max_age > timedelta(days=366):
            raise ValueError("freshness")
        now = clock()
        if now.utcoffset() is None or any(k.day >= now.date() for k in keys):
            raise ValueError("clock_or_open_day")
        result = {}
        attempts = 0
        holds = {}
        size = 0
        count = 0
        with self.locked():
            for k in sorted(keys):
                try:
                    old = self.existing(k, now, max_age)
                except (
                    CollectionHold,
                    OSError,
                    ValueError,
                    TypeError,
                    KeyError,
                    AttributeError,
                    RecursionError,
                ):
                    holds[k] = "stored_evidence_hold"
                    continue
                if old is not None:
                    size += sum(map(len, old.archives))
                    count += len(old.archives)
                    if size > MAX_BATCH_BYTES or count > MAX_ARCHIVES:
                        raise CollectionHold("batch_budget")
                    result[k] = old
            # Never refresh stale, invalid or ambiguous slices automatically.
            for k in sorted(keys):
                if k in result or k in holds or attempts >= budget:
                    continue
                if size >= MAX_BATCH_BYTES or count >= MAX_ARCHIVES:
                    break
                d, intent = self.begin(k, now)
                attempts += 1
                try:
                    status, archives = fetch(
                        k, MAX_BATCH_BYTES - size, MAX_ARCHIVES - count
                    )
                    if (
                        status != "completed"
                        or type(archives) is not tuple
                        or not 1 <= len(archives) <= MAX_ARCHIVES - count
                        or any(type(a) is not bytes for a in archives)
                        or sum(map(len, archives)) > MAX_BATCH_BYTES - size
                    ):
                        raise CollectionHold("provider_or_budget_hold")
                    entries = []
                    hashes = []
                    for i, b in enumerate(archives, 1):
                        h = digest(b)
                        rows = scan_slice(b, h, k)
                        if h in hashes:
                            raise CollectionHold("duplicate_archive")
                        hashes.append(h)
                        entries.append(
                            {
                                "index": i,
                                "archive_sha256": h,
                                "xml_documents_inspected": len(rows),
                            }
                        )
                    receipt = js(
                        {
                            "schema_version": "mi-eis-soap-receipt/0.1",
                            "subsystem": k.subsystem,
                            "region": k.region,
                            "exact_date": k.day.isoformat(),
                            "document_type": k.document_type,
                            "attempt_utc": now.isoformat(),
                            "status": "complete_with_archive_scan",
                            "archive_scan_complete": True,
                            "soap_status": "completed",
                            "archive_count": len(entries),
                            "archives": entries,
                        }
                    )
                    e = Evidence(receipt, digest(receipt), archives)
                    if verify(k, e, clock(), max_age).status != "VERIFIED_SLICE":
                        raise CollectionHold("verification_failed")
                    self.commit(d, intent, e)
                    result[k] = e
                    size += sum(map(len, archives))
                    count += len(archives)
                except Exception:  # noqa: BLE001 - any uncertain callback outcome is held
                    # No exception bodies or bearer URLs. Circuit-break new network calls.
                    holds[k] = "attempt_outcome_review"
                    break
        return result, attempts, holds
