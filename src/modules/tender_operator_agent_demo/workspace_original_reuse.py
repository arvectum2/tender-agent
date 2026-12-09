"""Exact read-only lookup; historical observations never establish live currency."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from sqlalchemy import func

from src.modules.tender_operator_agent_demo.operator_workspace_service import (
    read_session,
)
from src.shared.config.settings import get_settings
from src.tender_research.archive_review_store import _verified_bytes
from src.tender_research.eis_access import attachment_reason, challenge_reason
from src.tender_research.models import (
    ProcurementRawArtifact,
    ProcurementTender,
    ProcurementTenderDocument,
)
from src.tender_research.providers.public_44fz_search import (
    _build_documents_url,
    _select_current_revision_document_links,
)
from src.tender_research.repository import TenderRepository
from src.tender_research.retained_public_page import MAX_PAGE_BYTES

_MAX_ORIGINAL = 30 * 1024 * 1024
_HASH = re.compile(r"[0-9a-f]{64}\Z")
_ID = re.compile(r"[A-Za-z0-9_.:-]{1,256}\Z")


def _digest(value):
    return isinstance(value, str) and _HASH.fullmatch(value) is not None


def _official(url, registry=None):
    if not isinstance(url, str):
        return False
    try:
        u = urlsplit(url)
        return (
            u.scheme == "https"
            and u.hostname == "zakupki.gov.ru"
            and u.port in (None, 443)
            and u.username is None
            and u.password is None
            and not u.fragment
            and (registry is None or parse_qs(u.query).get("regNumber") == [registry])
        )
    except ValueError:
        return False


def _edition(doc, registry):
    # Only the established recovery producer's fully bound top-level fields.
    m = doc.raw_meta
    if not isinstance(m, dict) or m.get("source") != "external_public_44fz_detail":
        return None
    revision = m.get("revision")
    timestamp = m.get("revision_publication_timestamp")
    url = m.get("revision_source_url")
    if (
        type(revision) is not int
        or revision <= 0
        or not isinstance(timestamp, str)
        or not timestamp.strip()
        or not _official(url, registry)
        or not _digest(m.get("documents_html_sha256"))
    ):
        return None
    return hashlib.sha256(
        json.dumps(
            [revision, timestamp, url], ensure_ascii=False, separators=(",", ":")
        ).encode()
    ).hexdigest()


def _read_pinned(row, root, limit):
    path = Path(row.local_path or "")
    if (
        not path.is_absolute()
        or not path.is_relative_to(root)
        or path.resolve() != path
        or not _digest(row.sha256)
        or type(row.size_bytes) is not int
        or not 0 < row.size_bytes <= limit
    ):
        raise ValueError("unverified local evidence")
    data = _verified_bytes(path, row.sha256, limit)
    if len(data) != row.size_bytes:
        raise ValueError("length mismatch")
    return data


def _historical_membership(session, tender, doc, root):
    m = doc.raw_meta
    if tender.law_type != "44fz" or _edition(doc, tender.registry_number) is None:
        return False
    identity, kind = TenderRepository(session)._compute_identity_hash(
        tender.id,
        {
            "source_document_id": doc.source_document_id,
            "file_url": doc.file_url,
            "file_name": doc.file_name,
            "size_bytes": doc.size_bytes,
            "content_type": doc.content_type,
            "raw_meta": m,
        },
    )
    if (
        kind != "source_document_id+revision"
        or identity != doc.document_identity_hash
        or doc.document_identity_source != kind
    ):
        return False
    card = m.get("card_url")
    if not _official(card, tender.registry_number):
        return False
    page = _build_documents_url(card, tender.registry_number)
    if not _official(page, tender.registry_number):
        return False
    artifact = (
        session.query(ProcurementRawArtifact)
        .filter_by(
            tender_id=tender.id,
            sha256=m["documents_html_sha256"],
            source="external_public_44fz",
            artifact_type="public_detail_documents",
        )
        .one_or_none()
    )
    if artifact is None or not isinstance(artifact.raw_meta, dict):
        return False
    if (
        artifact.raw_meta.get("registry_number") != tender.registry_number
        or artifact.raw_meta.get("card_url") != card
    ):
        return False
    html = _read_pinned(artifact, root, MAX_PAGE_BYTES).decode("utf-8")
    if challenge_reason(html) is not None:
        return False
    links, revisions, selection = _select_current_revision_document_links(html, page)
    if (
        selection.get("status") != "active_revision_selected"
        or selection.get("requires_review") is not False
    ):
        return False
    matching = [
        r
        for r in revisions
        if r.active is True
        and (r.revision, r.publication_timestamp, r.source_url)
        == (
            m["revision"],
            m["revision_publication_timestamp"],
            m["revision_source_url"],
        )
    ]
    if (
        len(matching) != 1
        or links != matching[0].document_links
        or not _official(doc.file_url)
    ):
        return False
    same_id = [
        l
        for l in links
        if isinstance(l.raw, dict)
        and isinstance(l.raw.get("uid"), str)
        and l.raw["uid"].casefold() == doc.source_document_id.casefold()
    ]
    return (
        len(same_id) == 1
        and same_id[0].raw["uid"] == doc.source_document_id
        and same_id[0].url == doc.file_url
        and same_id[0].file_name == doc.file_name
    )


def lookup_originals(
    *,
    source,
    law,
    registry_number,
    document_id=None,
    edition_sha256=None,
    expected_sha256=None,
    deliver=False,
    limit=25,
    offset=0,
):
    if (
        source != "eis"
        or law not in ("44fz", "223fz")
        or not isinstance(registry_number, str)
        or re.fullmatch(
            r"[0-9]{19}" if law == "44fz" else r"[0-9]{11}", registry_number
        )
        is None
        or (
            document_id is not None
            and (not isinstance(document_id, str) or _ID.fullmatch(document_id) is None)
        )
        or (
            edition_sha256 is not None
            and (document_id is None or not _digest(edition_sha256))
        )
        or (
            expected_sha256 is not None
            and (document_id is None or not _digest(expected_sha256))
        )
        or type(deliver) is not bool
        or (
            deliver
            and (
                document_id is None or edition_sha256 is None or expected_sha256 is None
            )
        )
        or type(limit) is not int
        or not 1 <= limit <= 50
        or type(offset) is not int
        or offset < 0
    ):
        raise ValueError("invalid local lookup scope")
    result = {
        "status": "MISSING_LOCAL",
        "current_edition_confirmed": False,
        "absence_proven": False,
        "reuse_for_requested_edition": False,
        "source": source,
        "law": law,
        "registry_number": registry_number,
    }
    with read_session() as session:
        tenders = (
            session.query(ProcurementTender)
            .filter_by(source=source, law_type=law, registry_number=registry_number)
            .limit(2)
            .all()
        )
        if len(tenders) != 1:
            if tenders:
                result["status"] = "AMBIGUOUS_IDENTITY"
            return result
        tender = tenders[0]
        query = session.query(ProcurementTenderDocument).filter_by(tender_id=tender.id)
        if document_id is None:
            rows = (
                query.order_by(ProcurementTenderDocument.id)
                .offset(offset)
                .limit(limit + 1)
                .all()
            )
            return {
                **result,
                "status": "LOCAL_INVENTORY",
                "limit": limit,
                "offset": offset,
                "has_more": len(rows) > limit,
                "items": [
                    {
                        "document_id": d.source_document_id
                        if isinstance(d.source_document_id, str)
                        and _ID.fullmatch(d.source_document_id)
                        else None,
                        "row_id": d.id,
                        "name": d.file_name,
                        "edition_sha256": _edition(d, registry_number)
                        if law == "44fz"
                        else None,
                        "status": "EDITION_UNCONFIRMED",
                    }
                    for d in rows[:limit]
                ],
            }
        rows = query.filter(
            func.lower(ProcurementTenderDocument.source_document_id)
            == document_id.lower()
        ).all()
        if not rows:
            return result
        if edition_sha256 is not None:
            # An unbound duplicate may be the same edition. Do not guess.
            if len(rows) > 1 and any(
                _edition(d, registry_number) is None for d in rows
            ):
                return {**result, "status": "AMBIGUOUS_IDENTITY"}
            rows = [
                d
                for d in rows
                if law == "44fz" and _edition(d, registry_number) == edition_sha256
            ]
            if not rows:
                return {**result, "status": "EDITION_UNCONFIRMED"}
        if len(rows) != 1 or rows[0].source_document_id != document_id:
            return {**result, "status": "AMBIGUOUS_IDENTITY"}
        doc = rows[0]
        result.update(
            document_id=document_id,
            row_id=doc.id,
            edition_sha256=_edition(doc, registry_number) if law == "44fz" else None,
            bytes_verified=False,
        )
        if not doc.local_path or doc.download_status != "downloaded":
            return result
        if expected_sha256 is not None and doc.sha256 != expected_sha256:
            return {**result, "status": "INTEGRITY_REVIEW"}
        try:
            root = Path(get_settings().arvectum_data_dir).resolve()
            body = _read_pinned(doc, root, _MAX_ORIGINAL)
            if (
                attachment_reason(body, doc.content_type or "", file_name=doc.file_name)
                is not None
            ):
                return {**result, "status": "INTEGRITY_REVIEW"}
            result["bytes_verified"] = True
            if not _historical_membership(session, tender, doc, root):
                return {**result, "status": "EDITION_UNCONFIRMED"}
        except (OSError, ValueError, RuntimeError):
            return {**result, "status": "INTEGRITY_REVIEW"}
        return {
            **result,
            "status": "VERIFIED_HISTORICAL_ORIGINAL",
            "sha256": doc.sha256,
            "size_bytes": doc.size_bytes,
            "reuse_for_requested_edition": edition_sha256 is not None,
            **({"_snapshot": body} if deliver else {}),
        }
