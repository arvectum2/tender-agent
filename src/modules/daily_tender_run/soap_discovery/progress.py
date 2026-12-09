"""Per-archive progress over R1 store. No persisted bearer URLs.

A listing is bound to the exact ordered URL digests for a single generation.
A changed/expired listing or uncertain download requires review; no blind replay.
Cooperative single-host boundary only. No live scheduler.
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timedelta

from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    directory,
    ident,
    js,
    load,
    put,
    read,
)
from src.modules.daily_tender_run.soap_discovery.soap_catalog import (
    MAX_ARCHIVES,
    MAX_BATCH_BYTES,
    MAX_RECEIPT_BYTES,
    Evidence,
    scan_slice,
    verify,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import (
    MAX_ZIP,
    digest,
)


def same_record(path, value):
    if load(path) != value:
        raise CollectionHold("record_mismatch")


def listing_identity(urls):
    if (
        type(urls) is not tuple
        or not 1 <= len(urls) <= MAX_ARCHIVES
        or any(type(u) is not str or not u or len(u) > 8192 for u in urls)
    ):
        raise CollectionHold("listing_invalid")
    hashes = [digest(u.encode()) for u in urls]
    if len(set(hashes)) != len(hashes):
        raise CollectionHold("listing_duplicate")
    return hashes


def acquire_slice(
    store,
    key,
    transport,
    *,
    clock,
    max_age,
    byte_budget=MAX_BATCH_BYTES,
    archive_budget=MAX_ARCHIVES,
    resume_authorized=False,
):
    """One slice; verify and persist each ZIP before requesting the next.

    On restart, re-list only with explicit matching generation admission via
    caller. Already verified archives are reused; ambiguous in-flight GETs held.
    """
    if os.path.lexists(store.root / "queue-format"):
        raise CollectionHold("queue_format")
    now = clock()
    if (
        now.utcoffset() is None
        or key.day >= now.date()
        or not timedelta(0) < max_age <= timedelta(days=366)
    ):
        raise ValueError("scope_or_clock")
    if (
        type(byte_budget) is not int
        or type(archive_budget) is not int
        or not 0 < byte_budget <= MAX_BATCH_BYTES
        or not 0 < archive_budget <= MAX_ARCHIVES
    ):
        raise ValueError("budget")
    with store.locked():
        d = store.cells / ident(key)
        if (d / "commit.json").exists():
            e = store.existing(key, now, max_age)
            if (
                e is None
                or len(e.archives) > archive_budget
                or sum(map(len, e.archives)) > byte_budget
            ):
                raise CollectionHold("batch_budget")
            return e
        if d.exists() or d.is_symlink():
            directory(d)
            # Listing re-acquisition is itself a network request. Do not retry an
            # unresolved listing or an unresolved GET, even after process exit.
            intent = read(d / "intent.json", MAX_RECEIPT_BYTES)
            if not (d / "listing.json").is_file():
                raise CollectionHold("listing_unknown")
            listing = load(d / "listing.json")
            if listing.get("intent_sha256") != digest(intent):
                raise CollectionHold("listing_binding")
            hashes = listing.get("url_hashes")
            if not isinstance(hashes, list) or not 1 <= len(hashes) <= archive_budget:
                raise CollectionHold("listing_budget")
            if len(set(hashes)) != len(hashes) or any(
                type(h) is not str or not re.fullmatch(r"[a-f0-9]{64}", h)
                for h in hashes
            ):
                raise CollectionHold("listing_identity")
            count = len(hashes)
            # Validate every durable prefix before allowing any network traffic.
            metadata = load(d / "intent.json")
            started = datetime.fromisoformat(metadata["attempt_utc"])
            if (
                metadata.get("slice") != ident(key)
                or started.utcoffset() is None
                or not timedelta(0) <= now - started <= max_age
            ):
                raise CollectionHold("attempt_age_or_scope")
            remaining = byte_budget
            missing = False
            for i in range(1, count + 1):
                ip, rp = d / f"archive-{i:03d}.intent", d / f"archive-{i:03d}.json"
                if os.path.lexists(rp):
                    if missing:
                        raise CollectionHold("nonprefix_progress")
                    expected = {
                        "index": i,
                        "url_sha256": hashes[i - 1],
                        "listing_sha256": digest(js(listing)),
                    }
                    same_record(ip, expected)
                    entry = load(rp)
                    h = entry.get("archive_sha256")
                    if type(h) is not str or not re.fullmatch(r"[a-f0-9]{64}", h):
                        raise CollectionHold("archive_identity")
                    b = read(store.blobs / h, min(MAX_ZIP, remaining))
                    n = scan_slice(b, h, key)
                    if entry != {
                        **expected,
                        "archive_sha256": h,
                        "xml_documents_inspected": len(n),
                    }:
                        raise CollectionHold("archive_binding")
                    remaining -= len(b)
                else:
                    if os.path.lexists(ip):
                        raise CollectionHold("download_unknown")
                    missing = True
            if missing:
                if resume_authorized is not True:
                    raise CollectionHold("resume_review_required")
                put(d / "relist.intent", js({"listing_sha256": digest(js(listing))}))
                urls = transport.resume_list(key, tuple(hashes))
                if listing_identity(urls) != hashes:
                    raise CollectionHold("listing_changed")
                put(d / "relist.json", js({"listing_sha256": digest(js(listing))}))
            else:
                # No URL needed to finish a fully saved prefix.
                urls = (None,) * count
        else:
            d, intent = store.begin(key, now)
            status, urls = transport.list(key)
            if status != "completed":
                raise CollectionHold("provider_incomplete")
            hashes = listing_identity(urls)
            if len(hashes) > archive_budget:
                raise CollectionHold("listing_budget")
            listing = {"intent_sha256": digest(intent), "url_hashes": hashes}
            put(d / "listing.json", js(listing))
        meta = load(d / "intent.json")
        at = meta["attempt_utc"]
        started = datetime.fromisoformat(at)
        if (
            meta.get("slice") != ident(key)
            or started.utcoffset() is None
            or not timedelta(0) <= now - started <= max_age
        ):
            raise CollectionHold("attempt_age_or_scope")
        rows = []
        archives = []
        seen = set()
        remaining = byte_budget
        for i, url in enumerate(urls, 1):
            p = d / f"archive-{i:03d}.json"
            ip = d / f"archive-{i:03d}.intent"
            expected = {
                "index": i,
                "url_sha256": hashes[i - 1],
                "listing_sha256": digest(js(listing)),
            }
            if os.path.lexists(p):
                same_record(ip, expected)
                entry = load(p)
                h = entry.get("archive_sha256")
                if (
                    not isinstance(h, str)
                    or len(h) != 64
                    or any(c not in "0123456789abcdef" for c in h)
                ):
                    raise CollectionHold("archive_identity")
                b = read(store.blobs / h, min(MAX_ZIP, remaining))
                n = scan_slice(b, h, key)
                if entry != {
                    **expected,
                    "archive_sha256": h,
                    "xml_documents_inspected": len(n),
                }:
                    raise CollectionHold("archive_binding")
            else:
                if url is None:
                    raise CollectionHold("missing_url")
                if remaining <= 0:
                    raise CollectionHold("byte_budget")
                put(ip, js(expected))
                b = transport.download(url, min(MAX_ZIP, remaining))
                if type(b) is not bytes or len(b) > min(MAX_ZIP, remaining):
                    raise CollectionHold("byte_budget")
                h = digest(b)
                n = scan_slice(b, h, key)
                store.blob(b)
                put(
                    p,
                    js(
                        {
                            **expected,
                            "archive_sha256": h,
                            "xml_documents_inspected": len(n),
                        }
                    ),
                )
            if h in seen:
                raise CollectionHold("duplicate_archive")
            seen.add(h)
            remaining -= len(b)
            archives.append(b)
            rows.append(
                {"index": i, "archive_sha256": h, "xml_documents_inspected": len(n)}
            )
        r = js(
            {
                "schema_version": "mi-eis-soap-receipt/0.1",
                "subsystem": key.subsystem,
                "region": key.region,
                "exact_date": key.day.isoformat(),
                "document_type": key.document_type,
                "attempt_utc": at,
                "status": "complete_with_archive_scan",
                "archive_scan_complete": True,
                "soap_status": "completed",
                "archive_count": len(rows),
                "archives": rows,
            }
        )
        e = Evidence(r, digest(r), tuple(archives))
        if verify(key, e, clock(), max_age).status != "VERIFIED_SLICE":
            raise CollectionHold("verification_failed")
        if (d / "receipt.json").exists():
            if read(d / "receipt.json", MAX_RECEIPT_BYTES) != r:
                raise CollectionHold("receipt_mismatch")
            put(
                d / "commit.json",
                js(
                    {
                        "intent_sha256": digest(intent),
                        "receipt_sha256": e.receipt_sha256,
                        "archives": [x["archive_sha256"] for x in rows],
                    }
                ),
            )
        else:
            store.commit(d, intent, e)
        return e
