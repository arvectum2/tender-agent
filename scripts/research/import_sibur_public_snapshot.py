"""Read-only SIBUR original registry replay; DB application requires separate authority."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from scripts.research.verify_sibur_public_snapshot import replay_verified_originals
from src.modules.tender_connectors.sibur.archive_parser import (
    archive_url,
    canonical_archive_json,
    verify_archive_projection,
)
from src.tender_research.models import ProcurementTender

SOURCE = "sibur_public"
PLATFORM = "SIBUR public procurement registry"


def source_scope(url, archive):
    if not isinstance(url, str):
        return False
    if not archive:
        return url.startswith("https://www.sibur.ru/ru/procurement/buy/?")
    try:
        query = parse_qs(urlsplit(url).query, strict_parsing=True)
        category, = query["catNMK"]
        page, = query["PAGEN_1"]
        if not re.fullmatch(r"[1-9][0-9]{0,4}", page):
            return False
        return url == archive_url(category, int(page))
    except (KeyError, ValueError):
        return False


def build_rows(groups, *, archive=False, archive_payload=None, originals=None):
    if type(archive) is not bool:
        raise ValueError("invalid archive scope")
    if archive:
        verified = verify_archive_projection(archive_payload, originals)
        if canonical_archive_json(groups) != canonical_archive_json(verified["groups"]):
            raise ValueError("archive groups do not match original projection")
        groups = verified["groups"]
    elif archive_payload is not None or originals is not None:
        raise ValueError("unexpected archive evidence")
    return _build_verified_rows(groups, archive=archive)


def _build_verified_rows(groups, *, archive=False):
    """Shared domain projection; caller must verify source observations first."""
    rows = []
    seen = set()
    allowed = {
        "external_id", "title", "subject", "method", "published_raw", "deadline_raw",
        "organizer", "status_raw", "category", "documentation_label", "source",
        "source_url", "source_sha256", "verification", "source_row",
        "documentation_urls", "unverified_document_links",
    }
    for group in groups:
        identity = group["external_id"]
        observations = group["observations"]
        if not observations or identity in seen:
            raise ValueError("empty or duplicate group")
        seen.add(identity)
        for row in observations:
            if (row["external_id"] != identity or row["source"] != SOURCE
                    or row["verification"] != "PUBLIC_SNAPSHOT_ONLY"
                    or not source_scope(row["source_url"], archive)
                    or not isinstance(row["source_sha256"], str)
                    or re.fullmatch(r"[0-9a-f]{64}", row["source_sha256"]) is None
                    or set(row) != allowed):
                raise ValueError("source or shape mismatch")
        def agreed(key, observations=observations):
            values = {r[key] for r in observations}
            return next(iter(values)) if len(values) == 1 else None
        published = agreed("published_raw")
        date = datetime.strptime(published, "%d.%m.%Y").replace(tzinfo=UTC) if published else None
        payload = {
            "verification": "PUBLIC_SNAPSHOT_ONLY", "observations": observations,
            "publication_date_precision": "date_only_utc_midnight_storage_convention",
            "deadline_timezone_verified": False,
            "platform_scope": "public registry; authenticated SAP SRM not verified",
        }
        if archive:
            payload["platform_scope"] = "public archive observation; award and signed contract not verified"
        digest = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                           separators=(",", ":")).encode()).hexdigest()
        now = datetime.now(UTC)
        rows.append({"id": str(uuid.uuid4()), "source": SOURCE, "external_id": identity,
                         "purchase_number": identity, "title": agreed("title") or observations[0]["title"],
                         "description": agreed("subject"), "platform_name": PLATFORM,
                         "platform_url": observations[0]["source_url"],
                         "publication_date": date, "application_deadline": None,
                         "status": agreed("status_raw"), "raw_payload": payload, "content_hash": digest,
                         "first_seen_at": now, "last_seen_at": now, "created_at": now, "updated_at": now})
    return rows


def import_rows(session, rows):
    table = ProcurementTender.__table__
    before = dict(session.execute(select(table.c.source, func.count()).group_by(table.c.source)).all())
    inserted = 0
    for row in rows:
        result = session.execute(insert(table).values(**row).on_conflict_do_nothing(
            index_elements=["source", "external_id"]).returning(table.c.id))
        inserted += int(result.scalar_one_or_none() is not None)
    actual = dict(session.execute(select(table.c.external_id, table.c.content_hash).where(
        table.c.source == SOURCE, table.c.external_id.in_([r["external_id"] for r in rows]))).all())
    if len(actual) != len(rows) or any(actual[r["external_id"]] != r["content_hash"] for r in rows):
        raise ValueError("snapshot conflicts with an existing record; no overwrite allowed")
    after = dict(session.execute(select(table.c.source, func.count()).group_by(table.c.source)).all())
    if {k:v for k,v in before.items() if k != SOURCE} != {k:v for k,v in after.items() if k != SOURCE}:
        raise ValueError("other source count changed")
    return {"inserted": inserted, "verified": len(actual), "by_source": after}


def main() -> None:
    """Read-only original-page audit. Explicit separately reviewed application is not a CLI action."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-dir", type=Path, required=True)
    args = parser.parse_args()
    rows = build_rows(replay_verified_originals(args.snapshot_dir))
    print(json.dumps({
        "mode": "read_only_verified_originals",
        "source": SOURCE,
        "rows": len(rows),
        "observations": sum(len(x["raw_payload"]["observations"]) for x in rows),
        "database_mutated": False,
        "originals_fetch_performed": False,
        "authorized_to_write": False,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
