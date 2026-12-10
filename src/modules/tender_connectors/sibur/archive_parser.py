"""Source-specific archive contract, sharing the verified SIBUR HTML table primitives."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import stat
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit

from src.modules.tender_connectors.sibur.parser import (
    _ID,
    FIELDS,
    HEADERS,
    MAX_RESPONSE,
    PAGE_SIZE,
    RegistryPage,
    _Pagination,
    _Table,
)

ARCHIVE = "https://www.sibur.ru/ru/procurement/buy/archive/"
CATEGORIES = {
    "107": ("1", "Электрооборудование"),
    "108": ("1", "Системы и средства автоматизации, метрологии и КИП"),
    "999_08": ("5", "Проектные и изыскательские работы"),
    "999_10": ("5", "Строительные работы"),
    "109": ("1", "Технологическое оборудование"),
    "112": ("1", "Общезаводское оборудование"),
    "132": ("1", "ЗИП к динамическому оборудованию"),
    "999_11": ("5", "Техническое обслуживание и ремонт"),
    "999_19": ("5", "Сопроводительные услуги при поставке оборудования"),
}
MAX_PAGES = 10000


def _unique_json_members(pairs):
    value = {}
    for key, member in pairs:
        if key in value:
            raise ValueError("duplicate SIBUR source JSON member")
        value[key] = member
    return value


def archive_url(category, page):
    if category not in CATEGORIES or type(page) is not int or not 1 <= page <= MAX_PAGES:
        raise ValueError("unsupported archive category/page")
    return ARCHIVE + "?" + urlencode({"PAGEN_1": page, "count": PAGE_SIZE,
                                      "catMTR": CATEGORIES[category][0], "catNMK": category})


def archive_page(raw, category, page):
    url = archive_url(category, page)
    if len(raw) > MAX_RESPONSE:
        raise ValueError("oversize archive response")
    payload = json.loads(raw, object_pairs_hook=_unique_json_members)
    if not isinstance(payload, dict) or not all(isinstance(payload.get(k), str) for k in ("content", "pagination")):
        raise ValueError("unexpected archive response")
    table, pagination = _Table(), _Pagination()
    table.feed(payload["content"])
    table.close()
    pagination.feed(payload["pagination"])
    pagination.close()
    if table.tables != 1 or table.active or not table.rows or tuple(table.rows[0]) != HEADERS:
        raise ValueError("unexpected archive table")
    if pagination.current != [page] or not pagination.pages:
        raise ValueError("archive pagination mismatch")
    last = max(pagination.pages)
    if not page <= last <= MAX_PAGES:
        raise ValueError("invalid archive page range")
    digest = hashlib.sha256(raw).hexdigest()
    rows = []
    for ordinal, cells in enumerate(table.rows[1:], 1):
        if len(cells) != len(HEADERS) or not _ID.fullmatch(cells[0]) or not cells[1]:
            raise ValueError("invalid archive identity")
        if cells[11] != CATEGORIES[category][1]:
            raise ValueError("archive category filter mismatch")
        datetime.strptime(cells[4], "%d.%m.%Y")
        row = {field: cells[index] for index, field in FIELDS.items()}
        links, rejected = [], 0
        for href in table.document_links[ordinal]:
            target = urlsplit(urljoin(ARCHIVE, href))
            if (target.scheme == "https" and target.netloc == "www.sibur.ru"
                    and target.path.startswith("/upload/tmp/example/") and not target.query
                    and not target.fragment and "%" not in target.path and ".." not in target.path.split("/")):
                links.append(target.geturl())
            else:
                rejected += 1
        row.update(source="sibur_public", source_url=url, source_sha256=digest,
                   verification="PUBLIC_SNAPSHOT_ONLY", source_row=str(ordinal),
                   documentation_urls=list(dict.fromkeys(links)), unverified_document_links=rejected)
        rows.append(row)
    if not 1 <= len(rows) <= PAGE_SIZE:
        raise ValueError("unexpected archive page size")
    return RegistryPage(page, last, digest, tuple(rows))


def _read_original(path: Path, limit: int, error: str) -> bytes:
    def identity(st):
        return (st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns)

    try:
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= limit:
            raise ValueError(error)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb", buffering=0) as stream:
            if identity(os.fstat(stream.fileno())) != identity(before):
                raise ValueError(error)
            raw = bytearray()
            while len(raw) <= before.st_size:
                part = stream.read(min(65536, before.st_size + 1 - len(raw)))
                if not part:
                    break
                raw.extend(part)
            if (len(raw) != before.st_size
                    or identity(os.fstat(stream.fileno())) != identity(before)
                    or identity(path.lstat()) != identity(before)):
                raise ValueError(error)
        return bytes(raw)
    except OSError as exc:
        raise ValueError(error) from exc


def validate_archive_receipt(evidence, category, page):
    archive_url(category, page)
    if not isinstance(evidence, dict):
        raise TypeError("invalid archived source receipt")
    digest = evidence.get("sha256")
    if (set(evidence) != {"category", "page", "url", "file", "sha256", "observed_at", "rows", "last_page", "ids"}
            or not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None
            or evidence.get("category") != category or type(evidence.get("page")) is not int
            or evidence["page"] != page or evidence.get("url") != archive_url(category, page)
            or evidence.get("file") != f"p{page:05d}-{digest}.raw.json"
            or not isinstance(evidence.get("observed_at"), str) or not evidence["observed_at"]):
        raise ValueError("original archived page identity mismatch")
    return digest


def verify_archive_original(evidence, raw, category, page):
    digest = validate_archive_receipt(evidence, category, page)
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("original archive bytes hash mismatch")
    parsed = archive_page(raw, category, page)
    if (parsed.sha256 != digest or type(evidence.get("last_page")) is not int
            or evidence["last_page"] != parsed.last_page
            or type(evidence.get("rows")) is not int or evidence["rows"] != len(parsed.records)
            or evidence.get("ids") != [r["external_id"] for r in parsed.records]):
        raise ValueError("original archive receipt and parsed members disagree")
    return parsed


def read_archive_original(source_dir: Path, category: str, page: int) -> tuple[dict, bytes]:
    """Strictly replay a retained receipt and its byte-pinned original; no capture."""
    archive_url(category, page)
    if (not source_dir.is_dir() or source_dir.is_symlink()
            or source_dir.resolve() != source_dir):
        raise ValueError("unsafe original archive directory")
    receipt_path = source_dir / f"p{page:05d}.json"
    evidence = json.loads(
        _read_original(receipt_path, 8192, "unverified archived page receipt"),
        object_pairs_hook=_unique_json_members,
    )
    validate_archive_receipt(evidence, category, page)
    raw = _read_original(source_dir / evidence["file"], MAX_RESPONSE,
                         "original archive bytes missing or unsafe")
    return evidence, raw


def read_archived_page(source_dir: Path, category: str, page: int) -> tuple[dict, RegistryPage]:
    evidence, raw = read_archive_original(source_dir, category, page)
    return evidence, verify_archive_original(evidence, raw, category, page)



def replay_archived_page(source_dir: Path, category: str, page: int) -> RegistryPage:
    """Read-only original page replay, never capture or authorize writes."""
    return read_archived_page(source_dir, category, page)[1]

# Candidate-only local importer transport. Never persist raw originals in a
# projection receipt; live transport requires separate operational review.
MAX_IMPORT_RAW = 16 * 1024 * 1024
MAX_IMPORT_WIRE = 32 * 1024 * 1024


def project_archive(originals):
    if not isinstance(originals, list) or not 1 <= len(originals) <= 25:
        raise ValueError("bounded archive page batch required")
    observations = []
    evidence = []
    total = 0
    category = None
    previous = None
    for item in originals:
        if not isinstance(item, dict) or set(item) != {"receipt", "raw_b64"}:
            raise ValueError("invalid archive original envelope")
        receipt = item["receipt"]
        if not isinstance(receipt, dict):
            raise TypeError("invalid archive receipt")
        cat, page = receipt.get("category"), receipt.get("page")
        if not isinstance(cat, str):
            raise TypeError("invalid archive category")
        validate_archive_receipt(receipt, cat, page)
        if category is not None and (cat != category or page != previous + 1):
            raise ValueError("archive batch must be contiguous in one category")
        category, previous = cat, page
        encoded = item["raw_b64"]
        if not isinstance(encoded, str) or not 0 < len(encoded) <= 4*((MAX_RESPONSE+2)//3):
            raise ValueError("archive original encoded bounds")
        raw = base64.b64decode(encoded, validate=True)
        total += len(raw)
        if not 0 < len(raw) <= MAX_RESPONSE or total > MAX_IMPORT_RAW:
            raise ValueError("archive original batch bounds")
        parsed = verify_archive_original(receipt, raw, cat, page)
        evidence.append(receipt)
        observations.extend(parsed.records)
    return _group_archive_observations(observations, evidence)


def _group_archive_observations(observations, evidence):
    """Shared archive business selection after source verification."""
    groups = defaultdict(list)
    older = 0
    for row in observations:
        day = datetime.strptime(row["published_raw"], "%d.%m.%Y").date()
        if day.isoformat() < "2024-01-01":
            older += 1
        else:
            groups[row["external_id"]].append(row)
    accepted, review = [], []
    for key, obs in groups.items():
        if len({x["published_raw"] for x in obs}) != 1:
            review.append({"external_id": key, "observations": obs, "reason": "conflicting publication date"})
        else:
            accepted.append({"external_id": key, "observations": obs})
    return {"schema": "sibur_archive_pages_v1", "groups": accepted,
            "older_rows": older, "review": review, "pages": evidence}


def canonical_archive_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def verify_archive_projection(payload, originals):
    expected = project_archive(originals)
    if canonical_archive_json(payload) != canonical_archive_json(expected):
        raise ValueError("archive projection does not match original bytes")
    return expected


def read_archive_import_wire(stream):
    raw = stream.read(MAX_IMPORT_WIRE + 1)
    if not 0 < len(raw) <= MAX_IMPORT_WIRE:
        raise ValueError("archive import wire bounds")
    envelope = json.loads(raw, object_pairs_hook=_unique_json_members)
    if not isinstance(envelope, dict) or set(envelope) != {"projection", "originals"}:
        raise ValueError("archive import requires original evidence")
    return envelope
