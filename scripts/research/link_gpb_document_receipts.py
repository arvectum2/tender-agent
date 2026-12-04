"""Link independently captured GPB documents to their source list identities."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path


def prepare(root):
    from scripts.research.capture_gpb_priority_details import (
        list_observations,
        require_list_number,
        verified_detail,
    )
    from scripts.research.technical_document_evidence import read_verified_bytes

    captures = json.loads((root / "document-pilot-receipts.json").read_text())
    detail_rows = json.loads((root / "receipts.json").read_text())
    details = {r["external_id"]: r for r in detail_rows}
    if len(details) != len(detail_rows):
        raise ValueError("duplicate detail receipt identity")
    result = []
    observations = list_observations(root) if any(row["capture_status"]=="captured" for row in captures) else {}
    for row in captures:
        if row["capture_status"] != "captured":
            continue
        detail = details[row["external_id"]]
        _, links = verified_detail(root, detail, observations=observations)
        if not any(all(row[k] == v for k, v in link.items()) for link in links):
            raise ValueError("document not published on exact detail")
        f = root / "originals" / row["file"]
        if f.parent != root / "originals" or f.stem != row["sha256"]:
            raise ValueError("original path mismatch")
        raw = read_verified_bytes(f, row["sha256"])
        if type(row.get("bytes")) is not int or len(raw) != row["bytes"]:
            raise ValueError("original size mismatch")
        result.append({**row, "list_source_sha256": detail["source_sha256"],
                       "list_detail_url": detail["source_url"], "list_number_raw": require_list_number(detail, observations)})
    return result


def persisted_capture_receipt(row):
    """Project only admission-only fields out of immutable capture receipts."""
    return {k:v for k,v in row.items() if k!="list_number_raw"}


def reconcile_capture_metadata(actual, proposed):
    """Preserve previous immutable receipts; allow only new equivalent-source links."""
    if actual and "protocol_decision" in actual:
        proposed["protocol_decision"] = actual["protocol_decision"]
    if actual == proposed:
        return False
    if not actual or actual.get("source") != "etp_gpb":
        raise ValueError("existing document differs")
    if actual.get("capture_status") != proposed["capture_status"]:
        raise ValueError("existing capture status differs")
    if actual.get("dp_index") != proposed["dp_index"]:
        raise ValueError("existing DP receipt differs")
    def receipts(meta):
        rows = []
        if "capture_receipts" in meta:
            plural = meta["capture_receipts"]
            if not isinstance(plural, list):
                raise ValueError("invalid capture receipts")
            rows.extend(plural)
        if "capture_receipt" in meta:
            rows.append(meta["capture_receipt"])
        if not rows or any(not isinstance(row, dict) or not row for row in rows):
            raise ValueError("missing or invalid original capture receipt")
        return {json.dumps(row, sort_keys=True, ensure_ascii=False) for row in rows}

    old_keys = receipts(actual)
    # All proposed receipts must be canonical plural entries; a legacy
    # singleton must not mask removal from the replacement inventory.
    new_keys = receipts({"capture_receipts": proposed.get("capture_receipts")})
    if not old_keys <= new_keys or "capture_receipt" in proposed:
        raise ValueError("existing receipt removed or changed")
    if set(actual) - {"source", "capture_status", "capture_receipt", "capture_receipts", "dp_index", "protocol_decision"}:
        raise ValueError("unrecognized metadata")
    return True


def link(session, rows):
    from sqlalchemy import select, update
    from sqlalchemy.dialects.postgresql import insert

    from src.tender_research.models import ProcurementTender, ProcurementTenderDocument

    t, d = ProcurementTender.__table__, ProcurementTenderDocument.__table__
    inserted = 0
    groups = {}
    for row in rows:
        groups.setdefault((row["external_id"], row["sha256"]), []).append(row)
    for group in groups.values():
        group = sorted(group, key=lambda row: row["document_url"])
        row = group[0]
        if row["source"] != "etp_gpb" or row["capture_status"] != "captured":
            raise ValueError("unexpected source")
        if not re.fullmatch("[0-9a-f]{64}", row["sha256"]):
            raise ValueError("invalid source hash")
        tender = session.execute(select(t.c.id, t.c.raw_payload).where(
            t.c.source == "etp_gpb", t.c.external_id == row["external_id"])).one()
        obs = tender.raw_payload["observation"]
        for item in group:
            if (item["source"] != "etp_gpb" or item["capture_status"] != "captured"
                    or obs["source_sha256"] != item["list_source_sha256"]
                    or obs["detail_url"] != item["list_detail_url"]
                    or not isinstance(item.get("list_number_raw"),str)
                    or obs["number_raw"].removeprefix("№").strip() != item["list_number_raw"].removeprefix("№").strip()):
                raise ValueError("list provenance mismatch")
        meta = {"source": "etp_gpb", "capture_status": "verified_private_original",
                "capture_receipts": [persisted_capture_receipt(item) for item in group], "dp_index": None}
        now = datetime.now(UTC)
        result = session.execute(insert(d).values(
            id=str(uuid.uuid4()), tender_id=tender.id,
            source_document_id=hashlib.sha256(row["document_url"].encode()).hexdigest(),
            file_name=row["original_filename"], file_url=row["document_url"],
            size_bytes=row["bytes"], content_type=row["mime"], sha256=row["sha256"],
            download_status="pending", text_extraction_status="pending",
            raw_meta=meta, created_at=now, updated_at=now,
        ).on_conflict_do_nothing(index_elements=["tender_id", "sha256"]).returning(d.c.id))
        inserted += int(result.scalar_one_or_none() is not None)
        actual = session.execute(select(d.c.raw_meta).where(
            d.c.tender_id == tender.id, d.c.sha256 == row["sha256"])).scalar_one()
        if reconcile_capture_metadata(actual, meta):
            session.execute(update(d).where(
                d.c.tender_id == tender.id, d.c.sha256 == row["sha256"]).values(
                    raw_meta=meta, updated_at=now))
    return {"inserted": inserted, "verified_links": len(groups), "verified_url_receipts": len(rows)}


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--prepare":
        print(json.dumps(prepare(Path(sys.argv[2])), ensure_ascii=False))
        return
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session

    engine = create_engine(os.environ["AI_CORP_DATABASE_URL"])
    with Session(engine) as session, session.begin():
        if session.execute(text("select current_database()")).scalar_one() != "arvectum_local":
            raise ValueError("unexpected database")
        result = link(session, json.load(sys.stdin))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
