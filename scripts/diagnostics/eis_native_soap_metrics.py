"""Offline projection of a frozen native SOAP archive queue cell."""

import re
from collections import Counter
from datetime import datetime, timedelta

from src.modules.daily_tender_run.soap_discovery import listing_index, retry_journal
from src.modules.daily_tender_run.soap_discovery.full_queue import FullQueue, record
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    ident,
    js,
)
from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest


def project(root, key, *, as_of, expected_listing_sha256):
    """Inspect a frozen pinned scratch cell; never fetch or resume.

    Archive and receipt counts are not physical HTTP or original-document counts.
    The supplied clock evaluates retry readiness, not historical state reconstruction.
    """
    if (
        type(key) is not SliceKey
        or type(as_of) is not datetime
        or as_of.utcoffset() != timedelta(0)
    ):
        raise ValueError("exact slice and UTC required")
    if type(expected_listing_sha256) is not str or not re.fullmatch(
        r"[0-9a-f]{64}", expected_listing_sha256
    ):
        raise ValueError("exact listing digest required")
    q = FullQueue(root)
    with q.store.locked():
        d, intent, m, sealed = q._listing(key)
        listing_sha = digest(js(m))
        if listing_sha != expected_listing_sha256:
            raise CollectionHold("listing_pin")
        status = q._status(key, verify_blobs=True, now=as_of)
        failures = Counter()
        typed = Counter()
        affected = retries = uncertain = retry_success = 0
        receipt_pins = []
        first = last = None
        for i, h in listing_index.hashes(sealed):
            expected = q._expected(d, i, listing_sha, h)
            seen = {}

            def capture(path, seen=seen):
                value = record(path)
                if path.name.endswith("failure.json"):
                    seen[path] = value
                return value

            state = retry_journal.state(d, i, expected, capture)
            if state is None:
                continue
            affected += 1
            retries += state["number"]
            uncertain += state["kind"] == "UNCERTAIN"
            retry_success += state["kind"] == "SUCCESS"
            for value in seen.values():
                at = datetime.fromisoformat(value["failed_at"])
                if at > as_of:
                    raise CollectionHold("observation_after_snapshot")
                first = at if first is None else min(first, at)
                last = at if last is None else max(last, at)
                failures[value["reason"]] += 1
                if "access_failure" in value:
                    typed[value["access_failure"]["reason"]] += 1
                receipt_pins.append(digest(js(value)))
        return {
            "schema": "eis_native_soap_archive_metrics_v1",
            "slice_sha256": digest(ident(key).encode()),
            "listing_sha256": listing_sha,
            "intent_sha256": digest(intent),
            "retry_evaluation_utc": as_of.isoformat(),
            "evidence_scope": "frozen_cell_not_historical_reconstruction",
            "status": status["status"],
            "archive_inventory": status["distinct"],
            "listed_entries": status["listed"],
            "verified_archives": status["verified"],
            "pending_archives": status["pending"],
            "review_archives": status["review"],
            "partial_archives": status["partial_archives"],
            "xml_documents_inspected": status["documents"],
            "rejected_members": status["rejected_members"],
            "archives_with_recorded_failure": affected,
            "recorded_retry_intents": retries,
            "uncertain_retry_intents": uncertain,
            "recorded_retry_successes": retry_success,
            "recorded_failure_reasons": dict(sorted(failures.items())),
            "typed_access_reasons": dict(sorted(typed.items())),
            "first_failure_utc": first.isoformat() if first else None,
            "last_failure_utc": last.isoformat() if last else None,
            "failure_receipt_set_sha256": digest(js(sorted(receipt_pins))),
            "retry_waiting": status["retry_waiting"],
            "retry_ready": status["retry_ready"],
            "next_retry_utc": status["next_retry_utc"],
            "provider_pause_until_utc": status["rate_limit_until_utc"],
            "archive_receipt_chain_sha256": status["receipt_chain_sha256"],
            "physical_http_requests": None,
            "verified_original_documents": None,
            "package_latency_seconds": None,
            "operational_baseline": None,
        }
