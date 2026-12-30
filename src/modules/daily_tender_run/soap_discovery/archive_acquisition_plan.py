"""Finite metadata-only acquisition planning; deliberately no execution surface."""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import PurePosixPath

from src.modules.daily_tender_run.soap_discovery.archive_document_inventory import (
    HEX,
    HeldOriginal,
    Inventory,
    local_census,
)
from src.modules.tender_operator_agent_demo.eis_integration_binary import (
    MAX_FILE_BYTES,
    MAX_TOTAL_BYTES,
)

MAX_CASES = 8
MAX_BATCH_FILES = 4
# A future RI223 admission is one exact binary, with a conservative cap;
# its archive notice does not establish the true original byte length.
RI223_ORIGINAL_CAP = MAX_FILE_BYTES
RI223_PUBLIC_SUFFIXES = frozenset({".pdf", ".doc", ".xls", ".docx", ".xlsx", ".zip"})


@dataclass(frozen=True)
class ArchivedControl:
    inventory: Inventory
    held: tuple[HeldOriginal, ...]
    archive_sha256: str
    receipt_chain_sha256: str
    member: str


def _pin(value):
    return type(value) is str and HEX.fullmatch(value) is not None


def _processing(ext):
    return {
        ".doc": "LEGACY_OFFICE_TEXT",
        ".docx": "OFFICE_TEXT_AND_TABLES",
        ".xls": "LEGACY_SPREADSHEET",
        ".xlsx": "SPREADSHEET_CELLS",
        ".pdf": "PDF_TEXT_WITH_OCR_IF_NEEDED",
        ".zip": "BOUNDED_ZIP_MEMBER_REVIEW",
        ".rar": "SOURCE_BOUND_RI223_RAR_MEMBER_REVIEW",
        ".xml": "BOUNDED_XML_TEXT",
    }.get(ext, "UNSUPPORTED_FORMAT_REVIEW")


def archive_acquisition_plan(controls, *, seed_sha256, availability_sha256):
    """Build a non-executable, source-pinned plan from verified archival input.

    Current revision/eligibility and separate source admission must precede
    every possible acquisition. This helper takes no source transport, path,
    token, callback, governor override, or execution option.
    """
    if (
        type(controls) is not tuple or not 0 < len(controls) <= MAX_CASES
        or not _pin(seed_sha256) or not _pin(availability_sha256)
    ):
        raise ValueError("invalid control scope")
    cases, batches, seen_cases = [], [], set()
    url_counts = Counter(
        ref.url_sha256 for ctl in controls
        if type(ctl) is ArchivedControl and type(ctl.inventory) is Inventory
        for ref in ctl.inventory.refs or ()
    )
    for ctl in controls:
        if (
            type(ctl) is not ArchivedControl
            or type(ctl.inventory) is not Inventory
            or not _pin(ctl.archive_sha256)
            or not _pin(ctl.receipt_chain_sha256)
            or type(ctl.member) is not str or not ctl.member
            or len(ctl.member.encode()) > 512
            or PurePosixPath(ctl.member).name != ctl.member
            or chr(92) in ctl.member or not ctl.member.isprintable()
        ):
            raise ValueError("invalid control pin")
        inv = ctl.inventory
        identity = (inv.law, inv.registry)
        if (identity in seen_cases or not _pin(inv.notice_sha256)
                or inv.law not in ("44fz", "223fz")
                or type(inv.registry) is not str
                or not re.fullmatch(r"[0-9]{19}" if inv.law == "44fz" else r"[0-9]{11}", inv.registry)
                or type(inv.edition) is not int or inv.edition <= 0
                or len({ref.source_id.casefold() for ref in inv.refs or ()}) != len(inv.refs or ())
                or any(not _pin(ref.url_sha256) for ref in inv.refs or ())):
            raise ValueError("duplicate control or invalid notice pin")
        seen_cases.add(identity)
        census = local_census(inv, ctl.held, max_original_bytes=MAX_FILE_BYTES)
        held = {(item.url_sha256, item.name): item for item in ctl.held}
        case = {
            "law": inv.law, "registry": inv.registry, "archived_edition": inv.edition,
            "notice_sha256": inv.notice_sha256, "archive_sha256": ctl.archive_sha256,
            "receipt_chain_sha256": ctl.receipt_chain_sha256, "member": ctl.member,
            "census": census,
            "first_step": "REVALIDATE_CURRENT_OFFICIAL_REVISION_AND_ELIGIBILITY",
            "originals": [],
        }
        cases.append(case)
        if inv.refs is None:
            continue
        current_batch = []
        current_bytes = 0

        def flush(inv=inv):
            nonlocal current_batch, current_bytes
            if current_batch:
                batches.append({
                    "law": inv.law, "registry": inv.registry,
                    "archived_edition": inv.edition, "notice_sha256": inv.notice_sha256,
                    "attachment_ids": current_batch, "maximum_bytes": current_bytes,
                    "state": "BLOCKED_CURRENT_REVISION_AND_SEPARATE_ADMISSION",
                })
                current_batch, current_bytes = [], 0

        for ref in inv.refs:
            ext = PurePosixPath(ref.name).suffix.lower()
            item = held.get((ref.url_sha256, ref.name))
            row = {
                "source_id": ref.source_id, "filename": ref.name,
                "url_sha256": ref.url_sha256, "advertised_bytes": ref.advertised_size,
                "processing": _processing(ext), "maximum_bytes": None,
            }
            case["originals"].append(row)
            if item is not None:
                row.update(state="EXACT_ARCHIVED_LOCAL_REUSE_ONLY",
                           original_sha256=item.original_sha256, original_bytes=item.size_bytes)
            elif url_counts[ref.url_sha256] > 1:
                row["state"] = "DUPLICATE_URL_RECONCILE_SOURCE_BEFORE_ACQUISITION"
            elif inv.law == "44fz" and ref.review_reason is None:
                row.update(state="HOLD_CURRENT_REVISION_AND_ADMISSION",
                           route="MAC_MINI_DIRECT_44_EXACT_INVENTORY",
                           maximum_bytes=ref.advertised_size)
            elif inv.law == "223fz" and ext in RI223_PUBLIC_SUFFIXES:
                row.update(state="HOLD_RI223_SOURCE_PROVENANCE_AND_ADMISSION",
                           route="RI223_SOURCE_BOUND_ORIGINAL",
                           maximum_bytes=RI223_ORIGINAL_CAP)
            else:
                row["state"] = ("HOLD_RAR_ORIGINAL_TRANSPORT_REVIEW" if
                                inv.law == "223fz" and ext == ".rar" else
                                "HOLD_FORMAT_OR_SIZE_REVIEW")
            cap = row["maximum_bytes"]
            if cap is None:
                continue
            if type(cap) is not int or not 0 < cap <= MAX_FILE_BYTES:
                raise ValueError("invalid candidate size")
            limit = MAX_BATCH_FILES if inv.law == "44fz" else 1
            if len(current_batch) >= limit or current_bytes + cap > MAX_TOTAL_BYTES:
                flush()
            current_batch.append(ref.source_id)
            current_bytes += cap
        flush()
    result = {
        "schema": "ta.archive-document-acquisition-dry-run/1",
        "seed_sha256": seed_sha256, "availability_sha256": availability_sha256,
        "execution_enabled": False, "provider_calls": 0, "admitted_request_cap": 0,
        "current_live_verified": False,
        "cases": cases, "conditional_batches": batches,
        "stop_on": ["source_refusal", "redirect", "rate_limit", "ambiguous_identity",
                    "unconfirmed_revision", "changed_original", "incomplete_attempt"],
    }
    result["plan_sha256"] = hashlib.sha256(json.dumps(
        result, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
        allow_nan=False,
    ).encode()).hexdigest()
    return result
