"""Read explicit SIBUR capture/archival members through the shared DP SDK.

No acquisition, SQL, automatic latest selection or publication. Source bytes are
verified upstream by DP; this consumer verifies the exported evidence chain.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections import defaultdict
from datetime import datetime
from urllib.parse import urlsplit

from scripts.research.import_sibur_public_snapshot import _build_verified_rows
from src.modules.tender_connectors.sibur.archive_parser import (
    CATEGORIES,
    _group_archive_observations,
    archive_url,
)
from src.modules.tender_connectors.sibur.parser import FIELDS, page_url
from src.shared.data_platform import DataPlatformClient


def _require(ok):
    if not ok:
        raise ValueError("inconsistent SIBUR evidence")


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _pins(client, cid):
    manifest = client.structured_export_manifest(cid)
    return manifest, {p["resource_id"]: p for p in manifest["resources"]}


def _fetch(client, cid, manifest, pins, ids):
    _require(len(ids) == len(set(ids)) and all(i in pins for i in ids))
    wanted = set(ids)
    chosen = [p for p in manifest["resources"] if p["resource_id"] in wanted]
    result = {}
    for i in range(0, len(chosen), 10):
        for row in client.structured_export_batch(cid, chosen[i:i + 10]):
            result[row["resource_id"]] = row
    _require(set(result) == wanted)
    return [result[i] for i in ids]


def _resource(r, kind):
    _require(r["source_type"] == kind and r["status"] == "ready" and r["documents"] == [])
    _require(isinstance(r["metadata"], dict))


def _valid_observation(row):
    _require(isinstance(row, dict) and isinstance(row.get("external_id"), str)
        and re.fullmatch(r"\d{7}/\d+", row["external_id"]) and isinstance(row.get("title"), str) and bool(row["title"]))
    _require(set(row) == set(FIELDS.values()) | {"source", "source_url", "source_sha256", "verification", "source_row", "documentation_urls", "unverified_document_links"})
    _require(all(isinstance(row[k], str) for k in set(row) - {"documentation_urls", "unverified_document_links"}))
    _require(row["source"] == "sibur_public" and row["verification"] == "PUBLIC_SNAPSHOT_ONLY")
    links = row.get("documentation_urls")
    _require(isinstance(links, list) and all(isinstance(x, str) for x in links) and len(links) == len(set(links)))
    for link in links:
        u = urlsplit(link)
        _require(u.scheme == "https" and u.netloc == "www.sibur.ru" and u.path.startswith("/upload/tmp/example/")
            and not u.query and not u.fragment and "%" not in u.path and ".." not in u.path.split("/"))
    _require(type(row.get("unverified_document_links")) is int and row["unverified_document_links"] >= 0)


def _page(r, *, collection_id, page, last, category=None, source_sha=None):
    archive = category is not None
    _resource(r, "sibur_public_archive" if archive else "sibur_public_snapshot")
    m = r["metadata"]
    sha = r["content_hash"]
    _require(isinstance(sha, str) and re.fullmatch("[0-9a-f]{64}", sha))
    _require(source_sha is None or source_sha == sha)
    _require(m["source_sha256"] == sha and type(m["page"]) is int and m["page"] == page
        and type(m["last_page"]) is int and m["last_page"] == last and page <= last)
    _require(m["verification"] == "PUBLIC_SNAPSHOT_ONLY" and m["projection"] == ("sibur_archive_v1" if archive else "sibur_snapshot_v1"))
    url = archive_url(category, page) if archive else page_url(page)
    _require(m["source_url"] == url)
    if archive:
        _require(m["category"] == category and isinstance(m["observed_at"], str))
        _require(datetime.fromisoformat(m["observed_at"]).utcoffset() is not None)
    else:
        _require(m["observed_at"] is None)
    uri = ("urn:arvectum:sibur:archive:" + _digest([category, page, sha, m["observed_at"]]) if archive
        else f"urn:arvectum:sibur_public:page:{page}:sha256:{sha}")
    _require(r["canonical_uri"] == uri and r["resource_id"] == _digest([collection_id, r["source_type"], uri]))
    records = sorted(r["records"], key=lambda x: x["metadata"]["ordinal"])
    proofs = {p["record_id"]: p for p in r["provenance"]}
    _require(1 <= len(records) <= 12 and len(records) == len(proofs) == len(r["provenance"]))
    rows, refs = [], []
    for i, rec in enumerate(records):
        data, meta, rid = rec["data"], rec["metadata"], rec["record_id"]
        _valid_observation(data)
        proof = proofs[rid]
        provider = "sibur_public_archive" if archive else "sibur_public"
        asset = provider + ":" + (_digest([category, page, sha, m["observed_at"]]) if archive else sha)
        adapter_id = "rec_" + _digest({"parent_asset_id": asset, "provider": provider, "source_ref": f"page:{page}/row:{i+1}"})[:24]
        _require(meta["adapter_record_id"] == adapter_id and rid == _digest([collection_id, adapter_id]))
        _require(proof["provenance_id"] == str(uuid.uuid5(uuid.NAMESPACE_URL, rid + "|source_registry_row")))
        _require(rec["record_type"] == "source_observation" and type(rec["revision"]) is int and rec["revision"] == 1)
        _require(rec["document_id"] is None and proof["document_id"] is None and proof["chunk_id"] is None)
        _require(type(meta["ordinal"]) is int and meta["ordinal"] == i and data["source_row"] == str(i + 1))
        _require(meta["source_sha256"] == sha == data["source_sha256"] and data["source_url"] == url)
        _require(proof["source_ref"] == meta["source_ref"] == f"page:{page}/row:{i+1}" and proof["metadata"] == m)
        if archive:
            _require(meta["category"] == category and meta["observed_at"] == m["observed_at"] and data["category"] == CATEGORIES[category][1])
        rows.append(data)
        refs.append({"record_id": rid, "provenance_id": proof["provenance_id"], "resource_id": r["resource_id"]})
    _require(len({r["record_id"] for r in refs}) == len(refs))
    return rows, refs


def read_current(client: DataPlatformClient, collection_id: str, capture_id: str):
    manifest, pins = _pins(client, collection_id)
    cap, = _fetch(client, collection_id, manifest, pins, [capture_id])
    _resource(cap, "sibur_public_capture")
    rec, = cap["records"]
    proof, = cap["provenance"]
    value = rec["data"]
    _require(rec["record_type"] == "source_capture_manifest" and proof["record_id"] == rec["record_id"]
        and proof["source_ref"] == cap["canonical_uri"] and proof["metadata"] == cap["metadata"] == rec["metadata"])
    _require(set(value) == {"schema", "verification", "pages"} and value["schema"] == "sibur_capture_membership_v1"
        and value["verification"] == "PUBLIC_SNAPSHOT_ONLY" and _digest(value) == cap["content_hash"])
    _require(cap["canonical_uri"] == "urn:arvectum:sibur_public:capture:sha256:" + cap["content_hash"])
    _require(cap["resource_id"] == _digest([collection_id, "sibur_public_capture", cap["canonical_uri"]]))
    _require(rec["record_id"] == _digest([collection_id, cap["resource_id"], "source_capture_manifest"]))
    _require(type(rec["revision"]) is int and rec["revision"] == 1 and rec["document_id"] is None
        and proof["document_id"] is None and proof["chunk_id"] is None)
    _require(proof["provenance_id"] == str(uuid.uuid5(uuid.NAMESPACE_URL, rec["record_id"] + "|capture_membership")))
    _require(cap["metadata"] == {"projection": "sibur_capture_membership_v1", "verification": "PUBLIC_SNAPSHOT_ONLY"})
    pages = value["pages"]
    _require(isinstance(pages, list) and 1 <= len(pages) <= 40)
    ids = []
    for n, p in enumerate(pages, 1):
        _require(set(p) == {"page", "resource_id", "source_sha256"} and type(p["page"]) is int and p["page"] == n
            and isinstance(p["source_sha256"], str) and re.fullmatch("[0-9a-f]{64}", p["source_sha256"]))
        ids.append(p["resource_id"])
    groups, refs = defaultdict(list), []
    for r, p in zip(_fetch(client, collection_id, manifest, pins, ids), pages, strict=True):
        rows, evidence = _page(r, collection_id=collection_id, page=p["page"], last=len(pages), source_sha=p["source_sha256"])
        for row in rows:
            groups[row["external_id"]].append(row)
        refs.extend(evidence)
    _require(len({r["record_id"] for r in refs}) == len(refs))
    rows = _build_verified_rows([{"external_id": k, "observations": v} for k, v in groups.items()])
    return {"generation": manifest["generation"], "capture_id": capture_id, "rows": rows, "evidence": refs}


def read_archive(client: DataPlatformClient, collection_id: str, category: str, resource_ids: list[str]):
    _require(category in CATEGORIES and isinstance(resource_ids, list) and 1 <= len(resource_ids) <= 25)
    manifest, pins = _pins(client, collection_id)
    resources = _fetch(client, collection_id, manifest, pins, resource_ids)
    all_rows, refs = [], []
    first, last = resources[0]["metadata"]["page"], resources[0]["metadata"]["last_page"]
    _require(type(first) is int and type(last) is int and 1 <= first <= last <= 10000)
    for n, r in enumerate(resources, first):
        rows, evidence = _page(r, collection_id=collection_id, page=n, last=last, category=category)
        all_rows.extend(rows)
        refs.extend(evidence)
    _require(len({r["record_id"] for r in refs}) == len(refs))
    projection = _group_archive_observations(all_rows, resource_ids)
    return {"generation": manifest["generation"], "rows": _build_verified_rows(projection["groups"], archive=True),
        "review": projection["review"], "older_rows": projection["older_rows"], "evidence": refs, "resource_ids": resource_ids.copy()}
