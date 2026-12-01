"""Explicit isolated 7z review inventory; no DB, indexing or revision authority."""
from __future__ import annotations

import hashlib
import json
import re
import tempfile
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

from src.tender_research.document_store import _read_public_223_original
from src.tender_research.providers.public_44fz_search import PublicTenderDetail
from src.tender_research.providers.public_223fz_search import (
    bound_223_page_identity,
    is_official_223_file_url,
    parse_223fz_detail,
    source_bound_223_documents_url,
)
from src.tender_research.providers.ri223_rar_members import (
    MAX_ARCHIVE_BYTES,
    Ri223RarMember,
    inspect_public_223_7z_members,
)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical(data: dict) -> bytes:
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def _member_record(member: Ri223RarMember) -> dict:
    if member.filename != PurePosixPath(member.path).name or not member.content:
        raise ValueError("Invalid archive member identity")
    return {"path_sha256": _sha(member.path.encode()), "sha256": _sha(member.content),
            "size_bytes": len(member.content), "extension": Path(member.filename).suffix.lower()}


def capture_review_inventory(
    detail: PublicTenderDetail, file_url: str, *, expected_archive_sha256: str,
    max_bytes: int = 8 * 1024**2,
) -> tuple[dict, tuple[Ri223RarMember, ...]]:
    """Bind pinned archive to a single observed notice page and exact member bytes."""
    number = detail.registry_number or ""
    page = detail.card_url or ""
    html = detail.common_info_html or ""
    if (detail.law_type != "223fz" or detail.network_status != "success"
            or not page or source_bound_223_documents_url(page, number) != page
            or detail.source_url != page or not html
            or not bound_223_page_identity(html, page, number)[0]
            or detail.raw.get("requires_review") is not True
            or detail.raw.get("revision_status") == "ambiguous"):
        raise ValueError("Unbound or ambiguous public 223-FZ source")
    if (not isinstance(expected_archive_sha256, str)
            or not re.fullmatch(r"[0-9a-f]{64}", expected_archive_sha256)
            or type(max_bytes) is not int or not 0 < max_bytes <= MAX_ARCHIVE_BYTES):
        raise ValueError("Invalid pinned archive digest or size budget")
    parsed = parse_223fz_detail(html, page, number)
    links = [x for x in detail.document_links if x.url == file_url]
    observed = [x for x in parsed.document_links if x.url == file_url]
    if (not is_official_223_file_url(file_url) or len(links) != 1 or len(observed) != 1
            or parsed.raw.get("revision_status") == "ambiguous"
            or links[0].file_name != observed[0].file_name
            or Path(links[0].file_name or "").suffix.lower() != ".7z"
            or links[0].raw.get("revision_review_required") is not True):
        raise ValueError("Archive link not bound to observed source page")
    raw = _read_public_223_original(
        SimpleNamespace(file_url=file_url, file_name=links[0].file_name),
        max_bytes, archive_review_only=True,
    )
    if len(raw) > max_bytes or _sha(raw) != expected_archive_sha256:
        raise ValueError("Pinned archive bytes changed; new review required")
    with tempfile.TemporaryDirectory(prefix="ta-public-223-review-") as root:
        path = Path(root) / "original.7z"
        path.write_bytes(raw)
        members = inspect_public_223_7z_members(path)
        if _sha(path.read_bytes()) != expected_archive_sha256:
            raise ValueError("Archive changed during review")
    entries = sorted((_member_record(member) for member in members), key=lambda x: x["path_sha256"])
    if not entries or len({x["path_sha256"] for x in entries}) != len(entries):
        raise ValueError("Invalid member inventory")
    receipt = {
        "schema": "arvectum.public-223-archive-review/1",
        "registry_number": number,
        "source_page_url_sha256": _sha(page.encode()),
        "source_page_html_sha256": _sha(html.encode()),
        "source_file_url_sha256": _sha(file_url.encode()),
        "archive_sha256": expected_archive_sha256,
        "archive_bytes": len(raw),
        "member_count": len(entries),
        "member_bytes": sum(x["size_bytes"] for x in entries),
        "members": entries,
        "revision_review_required": True,
        "active_revision_verified": False,
        "index_authorized": False,
    }
    return {**receipt, "manifest_sha256": _sha(_canonical(receipt))}, members


def verify_review_inventory(receipt: dict, members: tuple[Ri223RarMember, ...], *, expected_manifest_sha256: str) -> None:
    """Reject changed receipt or altered/missing/extra member bytes. No trust upgrade."""
    body = {k: v for k, v in receipt.items() if k != "manifest_sha256"}
    records = sorted((_member_record(member) for member in members), key=lambda x: x["path_sha256"])
    if (receipt.get("manifest_sha256") != expected_manifest_sha256
            or _sha(_canonical(body)) != expected_manifest_sha256
            or body.get("schema") != "arvectum.public-223-archive-review/1"
            or body.get("revision_review_required") is not True
            or body.get("active_revision_verified") is not False
            or body.get("index_authorized") is not False
            or body.get("members") != records or body.get("member_count") != len(records)
            or body.get("member_bytes") != sum(x["size_bytes"] for x in records)
            or not records or len({x["path_sha256"] for x in records}) != len(records)):
        raise ValueError("Review manifest or member inventory mismatch")


def build_review_registration_plan(
    receipt: dict, members: tuple[Ri223RarMember, ...], *, expected_manifest_sha256: str,
) -> tuple[dict, ...]:
    """Derive stable review record identities; no storage or analysis authorization."""
    verify_review_inventory(receipt, members, expected_manifest_sha256=expected_manifest_sha256)
    return review_rows_from_manifest(receipt, expected_manifest_sha256=expected_manifest_sha256)


def review_rows_from_manifest(receipt: dict, *, expected_manifest_sha256: str) -> tuple[dict, ...]:
    """Derive stored review rows; does NOT reverify any original/member bytes."""
    from src.tender_research.providers.ri223_rar_members import (
        ALLOWED_MEMBER_EXTENSIONS,
        MAX_ENTRIES,
        MAX_MEMBER_BYTES,
        MAX_TOTAL_BYTES,
    )

    keys = {"schema", "registry_number", "source_page_url_sha256", "source_page_html_sha256",
            "source_file_url_sha256", "archive_sha256", "archive_bytes", "member_count",
            "member_bytes", "members", "revision_review_required", "active_revision_verified",
            "index_authorized", "manifest_sha256"}
    body = {k: v for k, v in receipt.items() if k != "manifest_sha256"}
    entries = receipt.get("members")
    if (set(receipt) != keys or receipt.get("manifest_sha256") != expected_manifest_sha256
            or _sha(_canonical(body)) != expected_manifest_sha256
            or receipt.get("schema") != "arvectum.public-223-archive-review/1"
            or receipt.get("revision_review_required") is not True
            or receipt.get("active_revision_verified") is not False
            or receipt.get("index_authorized") is not False
            or not isinstance(entries, list) or not 0 < len(entries) <= MAX_ENTRIES
            or type(receipt.get("archive_bytes")) is not int or not 0 < receipt["archive_bytes"] <= MAX_ARCHIVE_BYTES):
        raise ValueError("Stored review manifest invalid")
    for entry in entries:
        if (not isinstance(entry, dict) or set(entry) != {"path_sha256", "sha256", "size_bytes", "extension"}
                or any(not isinstance(entry[k], str) or not re.fullmatch(r"[a-f0-9]{64}", entry[k]) for k in ("path_sha256", "sha256"))
                or type(entry["size_bytes"]) is not int or not 0 < entry["size_bytes"] <= MAX_MEMBER_BYTES
                or not isinstance(entry["extension"], str) or entry["extension"] not in ALLOWED_MEMBER_EXTENSIONS):
            raise ValueError("Stored member record invalid")
    paths = [x["path_sha256"] for x in entries]
    total = sum(x["size_bytes"] for x in entries)
    if (paths != sorted(set(paths)) or type(receipt["member_count"]) is not int or receipt["member_count"] != len(entries)
            or type(receipt["member_bytes"]) is not int or receipt["member_bytes"] != total or total > MAX_TOTAL_BYTES):
        raise ValueError("Stored member totals invalid")
    parent = {
        "registry_number": receipt["registry_number"],
        "source_page_url_sha256": receipt["source_page_url_sha256"],
        "source_file_url_sha256": receipt["source_file_url_sha256"],
        "archive_sha256": receipt["archive_sha256"],
    }
    parent_id = _sha(_canonical(parent))
    rows = []
    for item in receipt["members"]:
        identity = {"parent_review_id": parent_id, "path_sha256": item["path_sha256"]}
        rows.append({
            **parent, **item, **identity,
            "review_member_id": _sha(_canonical(identity)),
            "manifest_sha256": expected_manifest_sha256,
            "status": "NEEDS_REVIEW",
            "revision_review_required": True,
            "active_revision_verified": False,
            "index_authorized": False,
        })
    return tuple(rows)
