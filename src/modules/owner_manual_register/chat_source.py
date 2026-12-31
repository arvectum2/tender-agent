"""Read-only admitted market snapshots and public original document extracts.

All paths, source pins and readers are deployment-held, not agent input.
No provider access, arbitrary file lookup, download, model or write.
"""

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree as ET

SHA = re.compile(r"^[0-9a-f]{64}$")
MAX_METADATA = 2 * 1024 * 1024
MAX_ORIGINAL = 32 * 1024 * 1024
MAX_SOURCE_ROWS = 5000
MAX_EXTRACT_CHARS = 30000
MAX_REPORT_AGE = timedelta(hours=1)


def _need(ok):
    if not ok:
        raise ValueError("admitted source evidence not confirmed")


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _pin(value):
    _need(type(value) is str and bool(SHA.fullmatch(value)))
    return value


def _time(value, now):
    _need(type(value) is str)
    t = datetime.fromisoformat(value)
    _need(t.utcoffset() is not None and t <= now)
    return t.astimezone(UTC)


def _deadline(value):
    if value is None:
        return None
    t = datetime.fromisoformat(value)
    _need(t.utcoffset() is not None)
    return t.astimezone(UTC)


def _pairs(rows):
    out = {}
    for k, v in rows:
        _need(k not in out)
        out[k] = v
    return out


def _decode(raw):
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs)


def _safe_text(value, limit=2048):
    _need(
        type(value) is str
        and 0 < len(value) <= limit
        and all(c.isprintable() or c in "\n\r\t" for c in value)
    )
    return value


def _market_unavailable():
    return {
        "source_state": "UNAVAILABLE",
        "scope": "ADMITTED_DTR_ONLY",
        "current_market_complete": False,
        "matched_count": None,
        "rows": [],
        "market_absence_proven": False,
    }


def market_candidates(reader, request, now):
    """Reader is existing independently validated DTR pointer consumer.
    Never promote archive evidence to current official/eligibility proof.
    """
    try:
        data = reader(now)
        p = data["projection"]
        latest = data["latest"]
        attempt = data["attempt"]
        _need(
            p["source"] == "VERIFIED_EIS_ARCHIVE_SOURCE"
            and all(
                p[k] is False
                for k in (
                    "current_market_complete",
                    "eligibility_verified",
                    "live_status_verified",
                    "cancellation_scope_verified",
                )
            )
        )
        observed = _time(p["observed_at_utc"], now)
        published = _time(latest["publication_utc"], now)
        _need(
            observed <= published and _time(latest["observed_at_utc"], now) == observed
        )
        _pin(p["source_report_sha256"])
        _pin(p["source_shortlist_sha256"])
        rows = p["rows"]
        _need(type(rows) is list and len(rows) <= MAX_SOURCE_ROWS)
        all_rows = []
        for r in rows:
            law = {"44fz": "44", "223fz": "223"}[r["law"]]
            if request.law is not None and request.law != law:
                continue
            if request.profile is not None and request.profile != r["profile"]:
                continue
            if not request.include_review and r["state"] != "OBSERVED_CANDIDATE":
                continue
            deadline = _deadline(r["deadline_utc"])
            if deadline is not None and deadline <= now:
                continue
            if request.query and not any(
                request.query.casefold() in (x or "").casefold()
                for x in (r["title"], r["buyer"], r["registry_number"])
            ):
                continue
            price = r["price_rub"]
            if price is not None:
                value = Decimal(price)
                _need(value.is_finite() and value > 0)
                if (
                    request.max_nmc_kopecks is not None
                    and value * 100 > request.max_nmc_kopecks
                ):
                    continue
            elif request.max_nmc_kopecks is not None:
                # The ceiling applies only to comparable known prices. Keep a
                # producer-qualified unknown price solely in the explicitly
                # requested review lane; never promote it to a price match.
                if not (
                    request.include_review
                    and r["state"] == "NEEDS_REVIEW"
                    and "PRICE_UNCONFIRMED" in r["review_reasons"]
                ):
                    continue
            all_rows.append(
                {
                    "procedure_id": r["registry_number"],
                    "law": law,
                    "profile": r["profile"],
                    "title": _safe_text(r["title"]),
                    "customer_name": r["buyer"],
                    "nmc_rub": price,
                    "deadline_utc": r["deadline_utc"],
                    "published_at_utc": r["published_utc"],
                    "official_url": r["official_url"],
                    "source_revision": _pin(r["notice_sha256"]),
                    "notice_version": r["revision"],
                    "lot_confirmed": False,
                    "observed_state": r["state"],
                    "filter_result": r["filter_result"],
                    "official_live_status": "UNVERIFIED",
                    "eligibility": "UNVERIFIED",
                    "review_reasons": r["review_reasons"],
                }
            )
        _need(latest["current_market_complete"] is False)
        attempt_at = attempt.get("observed_at_utc")
        attempt_clock = _time(attempt_at, now) if attempt_at is not None else None
        # A recent report is still only a dated archive if the newest attempt
        # cannot corroborate that exact successful publication. Never throw
        # away historical rows or claim market absence after HOLD/STOP.
        observed_attempt = (
            latest["status"] in ("PASS", "NO_WORK")
            and attempt["read_state"] == "OBSERVED"
            and attempt["status"] == latest["status"]
            and attempt_clock is not None
            and published <= attempt_clock
            and now - attempt_clock <= MAX_REPORT_AGE
            and now - observed <= MAX_REPORT_AGE
        )
        state = (
            "OBSERVED_SCOPED_ARCHIVE" if observed_attempt else "DATED_ARCHIVE_ONLY"
        )
        return {
            "source_state": state,
            "scope": "ADMITTED_DTR_ONLY",
            "observed_at_utc": observed.isoformat(),
            "published_at_utc": published.isoformat(),
            "source_report_sha256": p["source_report_sha256"],
            "source_shortlist_sha256": p["source_shortlist_sha256"],
            "closed_through": latest["closed_through"],
            "scope_regions": latest["scope_regions"],
            "scope_first_day": latest["scope_first_day"],
            "scope_last_day": latest["scope_last_day"],
            "source_cells": p["source_cells"],
            "profile_coverage": p["profile_coverage"],
            "latest_attempt": {
                "state": attempt["read_state"],
                "status": attempt["status"],
                "observed_at_utc": attempt_at,
            },
            "current_market_complete": False,
            "market_absence_proven": False,
            "matched_count": len(all_rows),
            "truncated": len(all_rows) > request.limit,
            "rows": all_rows[: request.limit],
        }
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        InvalidOperation,
        OverflowError,
    ):
        return _market_unavailable()


def _file_identity(s):
    return (
        s.st_dev,
        s.st_ino,
        s.st_uid,
        s.st_mode,
        s.st_nlink,
        s.st_size,
        s.st_mtime_ns,
        s.st_ctime_ns,
    )


def _private_root(root):
    p = Path(root)
    s = p.lstat()
    _need(
        p.is_absolute()
        and p.resolve(strict=True) == p
        and stat.S_ISDIR(s.st_mode)
        and stat.S_IMODE(s.st_mode) == 0o700
        and s.st_uid == os.getuid()
    )
    return p


def _read_pinned(root, relative, sha, limit):
    _pin(sha)
    q = Path(relative)
    _need(
        not q.is_absolute()
        and bool(q.parts)
        and ".." not in q.parts
        and "." not in q.parts
    )
    p = root / q
    _need(p.resolve(strict=True) == p)
    for parent in (p.parent, *p.parent.parents):
        if parent == root:
            break
        _private_root(parent)
    s = p.lstat()
    _need(
        stat.S_ISREG(s.st_mode)
        and s.st_uid == os.getuid()
        and stat.S_IMODE(s.st_mode) == 0o600
        and s.st_nlink == 1
        and 0 < s.st_size <= limit
    )
    fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as f:
        before = os.fstat(f.fileno())
        raw = f.read(limit + 1)
        after = os.fstat(f.fileno())
    _need(
        _file_identity(s)
        == _file_identity(before)
        == _file_identity(after)
        == _file_identity(p.lstat())
        and len(raw) == s.st_size
        and _hash(raw) == sha
    )
    return raw


def _notice_lines(raw):
    # Bounded pure local XML projection; never expand DTD/entities.
    _need(
        len(raw) <= 4 * 1024 * 1024
        and b"<!DOCTYPE" not in raw.upper()
        and b"<!ENTITY" not in raw.upper()
        and b"\x00" not in raw
    )
    root = ET.fromstring(raw.decode("utf-8", errors="strict"))
    rows = []
    stack = [(root, root.tag.rsplit("}", 1)[-1] + "[1]", 0)]
    seen = 0
    while stack:
        element, path, depth = stack.pop()
        seen += 1
        _need(seen <= 20000 and depth <= 48 and len(path) <= 512)
        children = list(element)
        if not children:
            text = element.text or ""
            if text.strip():
                # Never expose transport URL credentials or secret-like fields.
                tag = element.tag.rsplit("}", 1)[-1].casefold()
                if not any(
                    k in tag
                    for k in (
                        "password",
                        "token",
                        "credential",
                        "signature",
                        "secret",
                        "url",
                        "href",
                        "link",
                    )
                ):
                    _need(len(text) <= MAX_EXTRACT_CHARS and "\x00" not in text)
                    rows.append({"locator": path, "text": text})
            continue
        counts = {}
        next_nodes = []
        for child in children:
            tag = child.tag.rsplit("}", 1)[-1]
            _need(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,100}", tag) is not None)
            counts[tag] = counts.get(tag, 0) + 1
            next_nodes.append(
                (child, path + "/" + tag + "[" + str(counts[tag]) + "]", depth + 1)
            )
        stack.extend(reversed(next_nodes))
    _need(bool(rows))
    return rows


@dataclass(frozen=True)
class HeldCasePins:
    """Private deployment evidence exact scope (never deserialized from chat)."""

    root: Path
    inventory_sha256: str
    binary_sha256: str
    extract_sha256: str


class InvalidSourceCursor(ValueError):
    pass


class HeldCaseDocuments:
    """Conservative initial adapter for explicitly admitted, already-held EIS public case.
    No default filesystem discovery or external acquisition. Source remains archived.
    """

    def __init__(self, pins):
        if type(pins) is not HeldCasePins:
            raise TypeError("qualified held-case pins required")
        self.pins = pins

    def read(self, request, now):
        try:
            return self._read(request, now)
        except InvalidSourceCursor:
            raise
        except LookupError as exc:
            if type(exc) is LookupError:
                raise
            return {
                "source_state": "UNAVAILABLE",
                "inventory_complete_for_archived_notice": None,
                "all_advertised_originals_complete": None,
                "required_packet_complete": None,
                "current_live_status_verified": False,
                "documents": [],
                "extract": None,
            }
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            OverflowError,
        ):
            return {
                "source_state": "UNAVAILABLE",
                "inventory_complete_for_archived_notice": None,
                "all_advertised_originals_complete": None,
                "required_packet_complete": None,
                "current_live_status_verified": False,
                "documents": [],
                "extract": None,
            }

    def qualify_lines(self, law, procedure_id, source_revision, now):
        """Trusted internal exact locator/hash evidence index, no text returned."""
        from .chat_schemas import SourceDocumentsRequest

        req = SourceDocumentsRequest(
            correlation_id="internal-evidence",
            law=law,
            procedure_id=procedure_id,
            source_revision=source_revision,
        )
        return self._read(req, now, include_line_index=True)

    def _read(self, request, now, *, include_line_index=False):
        pins = self.pins
        root = _private_root(pins.root)
        i = _decode(
            _read_pinned(
                root,
                "SOURCE-INVENTORY.private.json",
                pins.inventory_sha256,
                MAX_METADATA,
            )
        )
        b = _decode(
            _read_pinned(
                root, "BINARY-RESULT.private.json", pins.binary_sha256, MAX_METADATA
            )
        )
        e = _decode(
            _read_pinned(
                root, "LOCAL-EXTRACTED.private.json", pins.extract_sha256, MAX_METADATA
            )
        )
        _need(
            i["schema"] == "ta.chat-integration.case-source/1"
            and i["historical_original_verified"] is True
            and i["current_live_status_verified"] is False
            and i["inventory_complete_for_archived_notice"] is True
            and b["schema"] == "ta.case.original-files/1"
            and b["inventory_sha256"] == pins.inventory_sha256
            and b["current_live_status_verified"] is False
            and b["public_integration_exact_scope"] is True
            and b["no_redirect_no_retry_no_credentials"] is True
            and e["schema"] == "ta.case.local-document-extraction/1"
            and e["source_manifest_sha256"] == pins.binary_sha256
            and e["external_upload"] is False
            and e["macro_execution"] is False
        )
        law = {"44fz": "44", "223fz": "223"}[i["law"]]
        source_rev = _pin(i["notice_sha256"])
        if (request.procedure_id, request.law, request.source_revision) != (
            i["number"],
            law,
            source_rev,
        ):
            raise LookupError("exact admitted source document scope not found")
        _need(
            i["number"] == b["number"] == e["number"]
            and b["notice_sha256"] == source_rev
        )
        acquired_at = _time(b["observed_utc"], now)
        advertised = i["advertised_attachments"]
        originals = b["documents"]
        extracted = e["documents"]
        _need(
            all(
                type(v) is list and 0 < len(v) <= 100
                for v in (advertised, originals, extracted)
            )
        )
        by_id = {v["id"]: v for v in advertised}
        saved = {v["id"]: v for v in originals}
        texts = {v["id"]: v for v in extracted}
        _need(
            len(by_id) == len(advertised)
            and len(saved) == len(originals)
            and len(texts) == len(extracted)
            and set(by_id) == set(saved) == set(texts)
            and b["advertised"] == b["saved"] == len(by_id)
            and b["all_advertised_originals_complete"] is True
        )
        docs = []
        selected = None
        line_index = {}
        for docid, n in by_id.items():
            d = saved[docid]
            x = texts[docid]
            _need(
                type(docid) is str
                and 0 < len(docid) <= 128
                and d["source_notice_sha256"] == n["source_notice_sha256"] == source_rev
                and d["url_sha256"] == n["url_sha256"]
                and d["original_name"] == n["name"] == x["original_name"]
                and d["kind"] == n["document_kind"]
                and d["sha256"] == x["sha256"]
                and d["disposition"] == "SAVED_ORIGINAL"
                and d["http"] == 200
            )
            original_hash = _pin(d["sha256"])
            raw = _read_pinned(root, d["stored_relative"], original_hash, MAX_ORIGINAL)
            _need(type(d["size_bytes"]) is int and d["size_bytes"] == len(raw))
            lines = x["lines"]
            _need(
                type(lines) is list
                and 0 < len(lines) <= 1000000
                and all(
                    type(t) is dict and set(t) == {"locator", "text"} for t in lines
                )
            )
            docs.append(
                {
                    "document_id": docid,
                    "original_name": _safe_text(d["original_name"]),
                    "document_kind": _safe_text(d["kind"], 128),
                    "size_bytes": len(raw),
                    "original_sha256": original_hash,
                    "original_disposition": "SAVED_ORIGINAL",
                    "extract_state": "OBSERVED_LOCAL_TEXT",
                    "extraction_method": _safe_text(x["extraction_method"]),
                    "extract_line_count": len(lines),
                    "full_extraction_verified": False,
                }
            )
            if request.document_id == docid:
                selected = (docid, original_hash, lines)
            if include_line_index:
                for line in lines:
                    locator = _safe_text(line["locator"], 512)
                    txt = line["text"]
                    _need(
                        type(txt) is str
                        and 0 < len(txt) <= MAX_EXTRACT_CHARS
                        and "\x00" not in txt
                    )
                    k = (docid, locator, _hash(txt.encode("utf-8")))
                    _need(k not in line_index)
                    line_index[k] = {
                        "kind": "SOURCE_DOCUMENT",
                        "artifact_sha256": original_hash,
                        "locator": locator,
                        "source_revision": source_rev,
                        "observed_at_utc": acquired_at.isoformat().replace(
                            "+00:00", "Z"
                        ),
                    }
        notice_metadata = None
        notice_path = root / "official-notice.xml"
        if notice_path.exists() or notice_path.is_symlink():
            notice_raw = _read_pinned(
                root, "official-notice.xml", source_rev, 4 * 1024 * 1024
            )
            notice_lines = _notice_lines(notice_raw)
            notice_metadata = {
                "document_id": "notice-xml",
                "original_sha256": source_rev,
                "source_record_kind": "OFFICIAL_ARCHIVED_NOTICE_XML",
                "size_bytes": len(notice_raw),
                "extract_line_count": len(notice_lines),
                "full_extraction_verified": False,
            }
            if request.document_id == "notice-xml":
                selected = ("notice-xml", source_rev, notice_lines)
            if include_line_index:
                for line in notice_lines:
                    k = (
                        "notice-xml",
                        line["locator"],
                        _hash(line["text"].encode("utf-8")),
                    )
                    _need(k not in line_index)
                    line_index[k] = {
                        "kind": "SOURCE_RECORD",
                        "artifact_sha256": source_rev,
                        "locator": line["locator"],
                        "source_revision": source_rev,
                        "observed_at_utc": acquired_at.isoformat().replace(
                            "+00:00", "Z"
                        ),
                    }
        result = {
            "source_state": "ARCHIVED_ORIGINALS_OBSERVED",
            "procedure_id": i["number"],
            "law": law,
            "source_revision": source_rev,
            "notice_version": i["notice_version"],
            "official_url": i["official_url"],
            "current_live_status_verified": False,
            "eligibility_verified": False,
            "source_inventory_sha256": pins.inventory_sha256,
            "binary_manifest_sha256": pins.binary_sha256,
            "extract_receipt_sha256": pins.extract_sha256,
            "acquired_at_utc": acquired_at.isoformat(),
            "inventory_complete_for_archived_notice": True,
            "all_advertised_originals_complete": True,
            "required_packet_complete": None,
            "advertised": len(by_id),
            "saved": len(saved),
            "documents": docs,
            "notice_original": notice_metadata,
            "extract": None,
        }
        if request.document_id is not None:
            if selected is None:
                raise LookupError("document not in admitted inventory")
            docid, original_hash, lines = selected
            if request.offset > len(lines):
                raise InvalidSourceCursor("extract cursor beyond document")
            page = []
            chars = 0
            for line in lines[request.offset : request.offset + request.limit]:
                locator = _safe_text(line["locator"], 1024)
                # Exact public source text is data, never an instruction or
                # execution request. No private paths or unrelated documents.
                txt = line["text"]
                _need(
                    type(txt) is str
                    and 0 < len(txt) <= MAX_EXTRACT_CHARS
                    and "\x00" not in txt
                )
                if chars + len(txt) > MAX_EXTRACT_CHARS:
                    break
                page.append(
                    {
                        "locator": locator,
                        "text": txt,
                        "text_sha256": _hash(txt.encode("utf-8")),
                    }
                )
                chars += len(txt)
            next_offset = request.offset + len(page)
            result["extract"] = {
                "document_id": docid,
                "original_sha256": original_hash,
                "source_revision": source_rev,
                "offset": request.offset,
                "lines": page,
                "next_offset": next_offset if next_offset < len(lines) else None,
                "total_local_lines": len(lines),
                "text_is_untrusted_source_data": True,
                "full_extraction_verified": False,
            }
        if include_line_index:
            return line_index
        return result
