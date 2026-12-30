"""Private durable full-list queue; batch size limits work, never coverage."""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.modules.daily_tender_run.soap_discovery import listing_index, retry_journal
from src.modules.daily_tender_run.soap_discovery.cancellation import (
    APPLICATION,
    PURCHASE,
    project_event,
    project_event_tree,
)
from src.modules.daily_tender_run.soap_discovery.failure import Failure, FailureHold
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    Store,
    directory,
    ident,
    js,
    put,
    read,
)
from src.modules.daily_tender_run.soap_discovery.soap_catalog import (
    unique_object,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import (
    MAX_ZIP,
    digest,
    document_for,
    iter_zip_documents,
    project,
    project_tree,
)

FORMAT = b"full-list-queue/7\n"
# Protect decoding memory; ample for the existing 2 MiB SOAP response guard.
META_BYTES = 32 * 1024 * 1024
SHA = re.compile(r"[0-9a-f]{64}")


def iter_queue_documents(path, sha, key, progress=lambda: None, on_reject=None):
    from src.modules.daily_tender_run.soap_discovery.streaming import (
        hash_stream,
        open_blob,
    )

    with open_blob(path) as f:
        if hash_stream(f, progress) != sha:
            raise CollectionHold("blob_binding")
        if key.document_type in (PURCHASE, APPLICATION):
            projector = lambda b, h, m: project_event(b, h, m, key.document_type)
        else:
            typ = document_for(key.law, key.document_type)
            projector = lambda b, h, m: project(b, key.law, h, m, typ)

        def stream_projector(source, size, h, m):
            from src.modules.daily_tender_run.soap_discovery.xml_stream import (
                parse_stream,
            )

            root, xml_sha = parse_stream(source, size, progress)
            if key.document_type in (PURCHASE, APPLICATION):
                return project_event_tree(root, xml_sha, h, m, key.document_type)
            return project_tree(root, xml_sha, key.law, h, m, key.document_type)

        yield from iter_zip_documents(
            f,
            sha,
            projector,
            full=True,
            progress=progress,
            on_reject=on_reject,
            stream_projector=stream_projector,
        )


def scan_summary(path, h, k, progress=lambda: None):
    rejected = 0
    chain = hashlib.sha256()

    def reject(record):
        nonlocal rejected
        rejected += 1
        chain.update(js(record))

    valid = sum(1 for _ in iter_queue_documents(path, h, k, progress, on_reject=reject))
    return {
        "xml_documents_inspected": valid,
        "rejected_members": rejected,
        "rejection_chain_sha256": chain.hexdigest(),
    }


def checked_key(path, root):
    p = Path(path)
    if not p.is_absolute() or p.resolve() != p or p.is_relative_to(root):
        raise CollectionHold("queue_key_location")
    directory(p.parent)
    key = read(p, 32)
    if len(key) != 32:
        raise CollectionHold("queue_key_identity")
    return key


def record(path):
    return json.loads(read(path, META_BYTES), object_pairs_hook=unique_object)


class FullQueue:
    def __init__(self, root):
        self.store = Store(root)
        self.root = self.store.root
        if read(self.root / "queue-format", len(FORMAT)) != FORMAT:
            raise CollectionHold("queue_format")

    @classmethod
    def create(cls, root):
        s = Store.create(root)
        put(s.root / "queue-format", FORMAT)
        return cls(s.root)

    def _cell(self, k):
        return self.store.cells / ident(k)

    def _listing(self, k, progress=lambda: None):
        d = self._cell(k)
        directory(d)
        intent = read(d / "intent.json", META_BYTES)
        obj = json.loads(intent, object_pairs_hook=unique_object)
        if obj.get("slice") != ident(k):
            raise CollectionHold("intent_binding")
        m = record(d / "listing-v2.json")
        if (
            set(m)
            != {
                "schema",
                "intent_sha256",
                "listed_count",
                "distinct_count",
                "sealed_sha256",
            }
            or type(m["schema"]) is not int
            or m["schema"] != 2
            or m["intent_sha256"] != digest(intent)
            or type(m["listed_count"]) is not int
            or type(m["distinct_count"]) is not int
            or not 1 <= m["distinct_count"] <= m["listed_count"]
            or type(m["sealed_sha256"]) is not str
            or not SHA.fullmatch(m["sealed_sha256"])
        ):
            raise CollectionHold("listing_binding")
        sealed = d / "listing.sealed"
        listing_index.validate(sealed, m, intent, progress)
        return d, intent, m, sealed

    def _urls(self, k, key_file, progress=lambda: None):
        d, intent, m, sealed = self._listing(k, progress)
        return (
            d,
            intent,
            m,
            listing_index.URLs(
                sealed, intent, checked_key(key_file, self.root), progress
            ),
        )

    def _capture(self, k, t, key_file, now, progress=lambda: None):
        key = checked_key(key_file, self.root)
        d, intent = self.store.begin(k, now)

        def produce(append):
            if hasattr(t, "list_into"):
                status = t.list_into(k, append)
            else:
                status, original = t.list(k)
                if type(original) is not tuple:
                    raise CollectionHold("listing_invalid")
                for url in original:
                    append(url)
            if status != "completed":
                raise CollectionHold("provider_incomplete")

        sealed = d / "listing.sealed"
        m = listing_index.create(
            sealed, intent, key, produce, getattr(t, "space", lambda: True), progress
        )
        put(d / "listing-v2.json", js(m))
        return d, intent, m, listing_index.URLs(sealed, intent, key, progress)

    @staticmethod
    def _paths(d, i):
        return d / f"archive-{i:08d}.intent", d / f"archive-{i:08d}.json"

    @staticmethod
    def _expected(d, i, listing_sha, h=None):
        return {
            "index": i,
            "url_sha256": h
            if h is not None
            else listing_index.hash_at(d / "listing.sealed", i),
            "listing_sha256": listing_sha,
        }

    @staticmethod
    def _transfer(d, i, expected):
        p = d / f"archive-{i:08d}.transfer.json"
        if not os.path.lexists(p):
            return None
        e = record(p)
        h = e.get("archive_sha256")
        retry = retry_journal.state(d, i, expected, record)
        proof = {} if retry is None else {"retry_sha256": retry.get("proof")}
        if retry is not None and (retry["kind"] != "SUCCESS" or retry["hash"] != h):
            raise CollectionHold("retry_binding")
        if (
            type(h) is not str
            or not SHA.fullmatch(h)
            or e != {**expected, "archive_sha256": h, **proof}
        ):
            raise CollectionHold("archive_binding")
        return e

    def _entries(self, k, d, m, *, verify_blobs=False, progress=lambda: None):
        listing_sha = digest(js(m))
        for i, h in listing_index.hashes(d / "listing.sealed"):
            progress()
            ip, rp = self._paths(d, i)
            expected = self._expected(d, i, listing_sha, h)
            has_intent = os.path.lexists(ip)
            if has_intent and record(ip) != expected:
                raise CollectionHold("archive_binding")
            transfer = self._transfer(d, i, expected)
            retry = retry_journal.state(d, i, expected, record)
            if retry is not None and not has_intent:
                raise CollectionHold("retry_binding")
            invalid = d / f"archive-{i:08d}.invalid.json"
            if transfer is not None and not has_intent:
                raise CollectionHold("archive_binding")
            if os.path.lexists(invalid):
                if (
                    transfer is None
                    or os.path.lexists(rp)
                    or record(invalid) != {**transfer, "reason": "ARCHIVE_INVALID"}
                ):
                    raise CollectionHold("archive_binding")
                yield i, "REVIEW", None
                continue
            if os.path.lexists(rp):
                e = record(rp)
                h = e.get("archive_sha256")
                if (
                    not has_intent
                    or type(h) is not str
                    or not SHA.fullmatch(h)
                    or transfer is None
                    or transfer["archive_sha256"] != h
                    or type(e.get("xml_documents_inspected")) is not int
                    or e["xml_documents_inspected"] < 0
                    or type(e.get("rejected_members")) is not int
                    or e["rejected_members"] < 0
                    or e["xml_documents_inspected"] + e["rejected_members"] < 1
                    or type(e.get("rejection_chain_sha256")) is not str
                    or not SHA.fullmatch(e["rejection_chain_sha256"])
                    or set(e)
                    != set(expected)
                    | {
                        "archive_sha256",
                        "xml_documents_inspected",
                        "rejected_members",
                        "rejection_chain_sha256",
                    }
                    | ({"retry_sha256"} if "retry_sha256" in transfer else set())
                    or e.get("retry_sha256") != transfer.get("retry_sha256")
                    or any(e.get(a) != b for a, b in expected.items())
                ):
                    raise CollectionHold("archive_binding")
                if verify_blobs and scan_summary(
                    self.store.blobs / h, h, k, progress
                ) != {
                    name: e[name]
                    for name in (
                        "xml_documents_inspected",
                        "rejected_members",
                        "rejection_chain_sha256",
                    )
                }:
                    raise CollectionHold("archive_binding")
                yield i, "PARTIAL" if e["rejected_members"] else "VERIFIED", e
            else:
                yield (
                    i,
                    "LOCAL_PENDING"
                    if transfer is not None
                    or (retry is not None and retry["kind"] == "SUCCESS")
                    else "RETRY_PENDING"
                    if retry is not None and retry["kind"] == "RETRY"
                    else "EXPIRED"
                    if retry is not None and retry["kind"] == "EXPIRED"
                    else "REVIEW"
                    if has_intent
                    else "PENDING",
                    None,
                )

    def _status(self, k, *, verify_blobs=False, progress=lambda: None, now=None):
        if now is None:
            now = datetime.now(UTC)
        d = self._cell(k)
        if not os.path.lexists(d):
            return {
                "status": "MISSING",
                "listed": 0,
                "verified": 0,
                "pending": 0,
                "review": 0,
                "documents": 0,
            }
        if not (d / "listing-v2.json").is_file():
            return {
                "status": "REVIEW",
                "listed": None,
                "verified": 0,
                "pending": 0,
                "review": 1,
                "documents": 0,
            }
        d, intent, m, _sealed = self._listing(k, progress)
        counts = {"VERIFIED": 0, "PENDING": 0, "REVIEW": 0}
        partial_archives = 0
        rejected_members = 0
        local_pending = 0
        retry_waiting = 0
        retry_ready = 0
        retry_reasons = {}
        listing_sha = digest(js(m))
        expired_links = 0
        expired_at = None
        expired_chain = hashlib.sha256()
        next_retry = None
        rate_limit_until = None
        docs = 0
        chain = hashlib.sha256()
        for i, status, e in self._entries(
            k, d, m, verify_blobs=verify_blobs, progress=progress
        ):
            if status == "LOCAL_PENDING":
                local_pending += 1
                counts["PENDING"] += 1
            elif status == "RETRY_PENDING":
                counts["PENDING"] += 1
                rs = retry_journal.state(
                    d, i, self._expected(d, i, listing_sha), record
                )
                retry_reasons[rs["reason"]] = retry_reasons.get(rs["reason"], 0) + 1
                if now >= rs["due"]:
                    retry_ready += 1
                else:
                    retry_waiting += 1
                    if rs["reason"] == Failure.DOWNLOAD_HTTP_RATE_LIMIT.name or rs.get(
                        "provider_pause"
                    ):
                        rate_limit_until = (
                            rs["due"]
                            if rate_limit_until is None
                            else max(rate_limit_until, rs["due"])
                        )
                    next_retry = (
                        rs["due"] if next_retry is None else min(next_retry, rs["due"])
                    )
            elif status == "EXPIRED":
                expired_links += 1
                rs = retry_journal.state(
                    d, i, self._expected(d, i, listing_sha), record
                )
                at = datetime.fromisoformat(rs["failed_at"])
                expired_at = at if expired_at is None else max(expired_at, at)
                expired_chain.update(js({"index": i, "failure_sha256": rs["previous"]}))
                counts["REVIEW"] += 1
            elif status == "PARTIAL":
                partial_archives += 1
                counts["REVIEW"] += 1
            else:
                counts[status] += 1
            if e is not None:
                rejected_members += e["rejected_members"]
                docs += e["xml_documents_inspected"]
                chain.update(js(e))
        complete = not counts["PENDING"] and not counts["REVIEW"]
        final = {
            "schema": 1,
            "intent_sha256": digest(intent),
            "listing_sha256": digest(js(m)),
            "listed_count": m["listed_count"],
            "archive_count": m["distinct_count"],
            "documents": docs,
            "receipt_chain_sha256": chain.hexdigest(),
        }
        committed = os.path.lexists(d / "complete-v2.json")
        if committed and (not complete or record(d / "complete-v2.json") != final):
            raise CollectionHold("queue_commit_binding")
        return {
            "status": "VERIFIED"
            if committed
            else "READY"
            if complete
            else "PENDING"
            if counts["PENDING"]
            else "REVIEW",
            "listed": m["listed_count"],
            "distinct": m["distinct_count"],
            "verified": counts["VERIFIED"],
            "pending": counts["PENDING"],
            "local_pending": local_pending,
            "retry_ready": retry_ready,
            "retry_reasons": retry_reasons,
            "retry_waiting": retry_waiting,
            "expired_links": expired_links,
            "expired_at_utc": expired_at.isoformat() if expired_at else None,
            "expired_chain_sha256": expired_chain.hexdigest(),
            "next_retry_utc": next_retry.isoformat() if next_retry else None,
            "rate_limit_until_utc": rate_limit_until.isoformat()
            if rate_limit_until
            else None,
            "partial_archives": partial_archives,
            "rejected_members": rejected_members,
            "review": counts["REVIEW"],
            "documents": docs,
            "receipt_chain_sha256": chain.hexdigest(),
        }

    def status(self, k, *, now=None, progress=lambda: None):
        with self.store.locked():
            return self._status(k, verify_blobs=True, now=now, progress=progress)

    def _first_timeout_claim(self, k, now):
        """One first timed-out GET from the sealed listing, never a relist.

        Requires the enclosing Store lock. Claim is derived from validated
        immutable history, not caller-supplied metadata or a URL.
        """
        d, raw_intent, listing, _ = self._listing(k)
        at = datetime.fromisoformat(json.loads(raw_intent)["attempt_utc"])
        if (
            at.utcoffset() != timedelta(0)
            or now.utcoffset() is None
            or not at <= now <= at + timedelta(hours=1)
        ):
            raise CollectionHold("timeout_resume_window")
        if listing["distinct_count"] > 16:
            raise CollectionHold("timeout_resume_scope")
        listing_sha = digest(js(listing))
        candidates = []
        for i, status, _ in self._entries(k, d, listing):
            if status in {"REVIEW", "EXPIRED", "PARTIAL", "LOCAL_PENDING"}:
                raise CollectionHold("timeout_resume_integrity")
            if status != "RETRY_PENDING":
                continue
            expected = self._expected(d, i, listing_sha)
            r = retry_journal.state(d, i, expected, record)
            if (
                r["number"] != 0
                or r["reason"] != Failure.DOWNLOAD_TIMEOUT.name
                or r["provider_pause"]
                or not at <= datetime.fromisoformat(r["failed_at"]) <= now
            ):
                raise CollectionHold("timeout_resume_not_first")
            candidates.append(
                (
                    i,
                    r["due"],
                    digest(
                        js(
                            {
                                "slice": ident(k),
                                "index": i,
                                "listing_sha256": listing_sha,
                                "previous_failure_sha256": r["previous"],
                            }
                        )
                    ),
                )
            )
        if len(candidates) != 1:
            raise CollectionHold("timeout_resume_ambiguous")
        return candidates[0]

    def first_timeout_claim(self, k, now):
        with self.store.locked():
            return self._first_timeout_claim(k, now)

    def batch(
        self,
        k,
        t,
        *,
        key_file,
        clock,
        batch_size,
        before_request=lambda: True,
        progress=lambda: None,
        first_timeout_sha256=None,
        archive_only=None,
        strict_first=False,
    ):
        """Limit only GETs this pass. A pause before intent is resumable.
        Uncertain GETs remain REVIEW; subsequent pending tasks are retained.
        """
        if type(batch_size) is not int or batch_size < 1:
            raise ValueError("batch_size")
        if strict_first and (
            archive_only is not None
            or first_timeout_sha256 is not None
            or batch_size > 2
        ):
            raise CollectionHold("group_first_scope")
        now = clock()
        if now.utcoffset() is None or k.day >= now.date():
            raise ValueError("scope_or_clock")
        with self.store.locked():
            retry_index = None
            if first_timeout_sha256 is not None:
                retry_index, due, pin = self._first_timeout_claim(k, now)
                if first_timeout_sha256 != pin or now < due or batch_size != 1:
                    raise CollectionHold("timeout_resume_claim")
            d = self._cell(k)
            if archive_only is not None and (
                first_timeout_sha256 is not None or not os.path.lexists(d)
            ):
                raise CollectionHold("archive_only_existing_listing_required")
            if os.path.lexists(d):
                current = self._status(k, now=now, progress=progress)
                if current["status"] in ("VERIFIED", "REVIEW") or current.get(
                    "rate_limit_until_utc"
                ):
                    return current
                d, intent, m, urls = self._urls(k, key_file, progress)
            else:
                if not before_request():
                    return self._status(k)
                d, intent, m, urls = self._capture(k, t, key_file, now, progress)
            if strict_first and (
                m["distinct_count"] > 16
                or any(
                    st not in ("VERIFIED", "PENDING")
                    for _, st, _ in self._entries(k, d, m, progress=progress)
                )
            ):
                raise CollectionHold("group_first_archive_or_review")
            attempted = 0
            listing_sha = digest(js(m))
            archive_indices = None
            if archive_only is not None:
                if (
                    type(archive_only) is not dict
                    or set(archive_only) != {"slice", "listing_sha256", "indices"}
                    or archive_only["slice"] != ident(k)
                    or archive_only["listing_sha256"] != listing_sha
                    or type(archive_only["indices"]) is not list
                    or not 1 <= len(archive_only["indices"]) <= 2
                    or any(
                        type(i) is not int or i <= 0 for i in archive_only["indices"]
                    )
                    or len(set(archive_only["indices"])) != len(archive_only["indices"])
                    or batch_size != len(archive_only["indices"])
                    or m["distinct_count"] > 16
                ):
                    raise CollectionHold("archive_only_scope")
                listing_at = datetime.fromisoformat(json.loads(intent)["attempt_utc"])
                if listing_at.utcoffset() != timedelta(
                    0
                ) or not listing_at <= now < listing_at + timedelta(hours=1):
                    raise CollectionHold("archive_only_scope")
                entries = list(self._entries(k, d, m, progress=progress))
                pending = [i for i, status, _ in entries if status == "PENDING"]
                if (
                    any(
                        status not in ("VERIFIED", "PENDING")
                        for _, status, _ in entries
                    )
                    or pending[:batch_size] != archive_only["indices"]
                ):
                    raise CollectionHold("archive_only_pending_changed")
                archive_indices = set(archive_only["indices"])
            for i, status, _e in self._entries(k, d, m, progress=progress):
                if archive_indices is not None:
                    if i not in archive_indices:
                        continue
                    if status != "PENDING":
                        raise CollectionHold("archive_only_pending_changed")
                    if clock() >= listing_at + timedelta(hours=1):
                        raise CollectionHold("archive_only_scope")
                if retry_index is not None and (
                    i != retry_index or status != "RETRY_PENDING"
                ):
                    continue
                if status not in ("PENDING", "LOCAL_PENDING", "RETRY_PENDING"):
                    continue
                retry = retry_journal.state(
                    d, i, self._expected(d, i, listing_sha), record
                )
                if status == "RETRY_PENDING" and clock() < retry["due"]:
                    continue
                if attempted >= batch_size or not before_request():
                    break
                ip, rp = self._paths(d, i)
                expected = self._expected(d, i, listing_sha)
                attempted += 1
                from src.modules.daily_tender_run.soap_discovery.soap_projection import (
                    ProjectionError,
                )
                from src.modules.daily_tender_run.soap_discovery.streaming import (
                    seal_blob,
                )

                part = d / f"archive-{i:08d}.part"
                transfer_path = d / f"archive-{i:08d}.transfer.json"
                if status in ("PENDING", "RETRY_PENDING"):
                    if status == "PENDING":
                        put(ip, js(expected))
                        failure_path = d / f"archive-{i:08d}.failure.json"
                        start = expected
                        number = 0
                    else:
                        attempt_dir, start = retry_journal.begin(d, i, expected, retry)
                        part = attempt_dir / "archive.part"
                        failure_path = attempt_dir / "failure.json"
                        number = start["attempt"]
                    try:
                        if hasattr(t, "download_to"):
                            h = t.download_to(urls[i - 1], part)
                        else:
                            b = t.download(urls[i - 1], MAX_ZIP)
                            if type(b) is not bytes or len(b) > MAX_ZIP:
                                raise CollectionHold("archive_cap")
                            h = digest(b)
                            put(part, b)
                    except FailureHold as exc:
                        if retry_journal.failure_record(
                            failure_path, start, exc, clock(), number
                        ):
                            if strict_first:
                                raise CollectionHold("group_first_error") from None
                            if (
                                archive_only is not None
                                or exc.code is Failure.DOWNLOAD_HTTP_RATE_LIMIT
                                or (exc.access_failure or {}).get(
                                    "retry_not_before_utc"
                                )
                                is not None
                            ):
                                break
                            continue
                        raise
                    if type(h) is not str or not SHA.fullmatch(h):
                        raise CollectionHold("archive_identity")
                    transfer = {**expected, "archive_sha256": h}
                    if number:
                        success = {**start, "archive_sha256": h}
                        put(attempt_dir / "success.json", js(success))
                        transfer["retry_sha256"] = digest(js(success))
                    put(transfer_path, js(transfer))
                else:
                    transfer = self._transfer(d, i, expected)
                    if retry is not None and retry["kind"] == "SUCCESS":
                        part = retry["part"]
                        if transfer is None:
                            transfer = {
                                **expected,
                                "archive_sha256": retry["hash"],
                                "retry_sha256": retry["proof"],
                            }
                            put(transfer_path, js(transfer))
                    h = transfer["archive_sha256"]
                source = part if os.path.lexists(part) else self.store.blobs / h
                try:
                    summary = scan_summary(source, h, k, progress)
                except ProjectionError:
                    put(
                        d / f"archive-{i:08d}.invalid.json",
                        js({**transfer, "reason": "ARCHIVE_INVALID"}),
                    )
                    raise
                if source == part:
                    seal_blob(part, self.store.blobs, h, progress)
                put(
                    rp,
                    js(
                        {
                            **expected,
                            "archive_sha256": h,
                            **summary,
                            **(
                                {"retry_sha256": transfer["retry_sha256"]}
                                if "retry_sha256" in transfer
                                else {}
                            ),
                        }
                    ),
                )
                if strict_first and summary["rejected_members"]:
                    raise CollectionHold("group_first_partial")
                if archive_only is not None and summary["rejected_members"]:
                    break
            result = self._status(k, now=clock(), progress=progress)
            if result["status"] == "READY":
                result = self._status(k, verify_blobs=True, progress=progress)
                put(
                    d / "complete-v2.json",
                    js(
                        {
                            "schema": 1,
                            "intent_sha256": digest(intent),
                            "listing_sha256": listing_sha,
                            "listed_count": m["listed_count"],
                            "archive_count": m["distinct_count"],
                            "documents": result["documents"],
                            "receipt_chain_sha256": result["receipt_chain_sha256"],
                        }
                    ),
                )
            return self._status(k, now=clock(), progress=progress)

    def iter_documents(self, k, *, allow_partial=False, on_reject=None):
        """Stream verified archives; partial use must be explicitly requested."""
        with self.store.locked():
            status = self._status(k, verify_blobs=True)
            if not allow_partial and status["status"] != "VERIFIED":
                raise CollectionHold("queue_not_complete")
            if not status["verified"] and not status.get("partial_archives", 0):
                return
            d, _intent, m, _sealed = self._listing(k)
            for _i, state, e in self._entries(k, d, m):
                if state not in ("VERIFIED", "PARTIAL"):
                    continue
                h = e["archive_sha256"]
                yield from iter_queue_documents(
                    self.store.blobs / h,
                    h,
                    k,
                    on_reject=on_reject or (lambda record: None),
                )
