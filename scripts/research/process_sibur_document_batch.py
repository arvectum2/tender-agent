"""Bounded, resumable Data Platform processing of verified SIBUR OOXML."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import mimetypes
import os
import re
import subprocess
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

from scripts.research.acquire_sibur_documents import source_refs
from scripts.research.reconciled_sibur_index import load as load_reconciled

COLLECTION = "tender-agent:sibur-public-research"
LEGACY_PREVIEW_CAP = 200000
INGEST_TEXT_CAP = 2000000
# Guarded serial index batches: at most 120 source chunks, 5 documents.
# With an 8s/chunk allowance plus request overhead this remains inside
# the runner's 2,050s subprocess limit and the 45-minute prewrite lease.
ADAPTIVE_INDEX_MAX_CHUNKS = 120
ADAPTIVE_INDEX_MAX_FILES = 5
ADAPTIVE_INDEX_MAX_TIMEOUT = 1050
ADAPTIVE_INDEX_BATCH_TIMEOUT_BUDGET = 1750
WORKER = """
import hashlib,json,os,sys
from arvectum_data_client import DataPlatformClient
raw=sys.stdin.buffer.read()
mode,name,mime,sha,request_timeout=sys.argv[1:]
if hashlib.sha256(raw).hexdigest()!=sha:
    raise ValueError("SHA mismatch")
with DataPlatformClient(
    base_url=os.environ["AI_CORP_RAG_DATA_PLATFORM_BASE_URL"],
    api_key=os.environ["AI_CORP_RAG_DATA_PLATFORM_API_KEY"],
    timeout_seconds=int(request_timeout),
) as client:
    collection="tender-agent:sibur-public-research"
    uri="content-sha256://"+sha
    args=dict(collection_id=collection,canonical_uri=uri,title=name,
              filename=name,content=raw,content_type=mime)
    if mode=="extract":
        response=client.process_document(**args,max_chars=2000000)
    elif mode=="index":
        owner=client.request_json("GET","/v1/collections/"+collection)
        if owner["owner"]!="tender-agent" or owner["access_policy"]!={"allowed_consumers":["tender-agent"]}:
            raise ValueError("collection policy mismatch")
        response=client.ingest_document_bytes(**args)
    else:
        raise ValueError("unknown mode")
    if response["canonical_uri"]!=uri or response["collection_id"]!=collection:
        raise ValueError("DP provenance mismatch")
    receipt={"source_sha256":sha,"result":response}
    if mode=="extract": receipt["extraction_max_chars"]=2000000
    print(json.dumps(receipt,ensure_ascii=False))
"""


def originals(snapshot, directory, formats=frozenset({".docx", ".xlsx"})):
    refs = source_refs(snapshot)
    result = {}
    for file in sorted(directory.glob("*.json")):
        if len(file.stem) != 64:
            continue
        row = json.loads(file.read_text())
        if row["status"] != "captured":
            continue
        if row["references"] != refs[row["url"]]:
            raise ValueError("source receipt mismatch")
        sha = row["sha256"]
        f = directory / row["file"]
        if f.is_symlink() or f.name != sha + f.suffix or f.parent != directory:
            raise ValueError("unexpected original path")
        if f.suffix.lower() not in formats:
            continue
        if sha in result and result[sha]["file"] != row["file"]:
            raise ValueError("original identity collision")
        if sha in result:
            result[sha]["references"].extend(row["references"])
        else:
            result[sha] = row
    return result


class UnsupportedOriginalStructure(ValueError):
    """Hash-valid source outside safe processing envelope."""


def verified_bytes(file, sha):
    if file.stat().st_size > 25 * 1024 * 1024:
        raise ValueError("oversized original")
    raw = file.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError("original hash mismatch")
    if file.suffix == ".pdf":
        if not raw.startswith(b"%PDF-") or b"%%EOF" not in raw[-4096:]:
            raise ValueError("PDF signature or EOF mismatch")
        return raw
    if file.suffix == ".doc":
        # The deployed extractor uses fixed legacy text converters, never
        # Word/Office. Keep the genuine OLE original and enforce identity.
        if not raw.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
            raise UnsupportedOriginalStructure("legacy Word signature mismatch")
        return raw
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as exc:
        raise UnsupportedOriginalStructure("invalid OOXML archive") from exc
    with archive as z:
        infos = z.infolist()
        names = {i.filename for i in infos}
        required = {".docx": "word/document.xml", ".xlsx": "xl/workbook.xml", ".xlsm": "xl/workbook.xml",
                    ".pptx": "ppt/presentation.xml"}.get(file.suffix)
        if required is None:
            raise ValueError("unsupported processing extension")
        if (len(infos) >= 3000 or sum(i.file_size for i in infos) >= 100_000_000
                or required not in names or any(i.flag_bits & 1 for i in infos)):
            raise UnsupportedOriginalStructure("OOXML validation failed")
    return raw


def load_extraction_receipts(directory, *, queue_indexed=None, queue_candidates=None):
    """Full audit by default; queue mode reads only relevant unindexed sources.

    The caller supplies the independently verified index identities. Only
    strict SHA-named files are skipped without opening. Historical aliases
    are always decoded; relevant duplicates and full receipts retain the
    full validation path. Original/index evidence is never modified.
    """
    if queue_candidates is not None and queue_indexed is None:
        raise ValueError("queue filtering requires index identities")
    def wanted(h):
        return (queue_indexed is None or (h not in queue_indexed and
                (queue_candidates is None or h in queue_candidates)))
    receipts = {}
    canonical = set()
    def content_identity(v):
        result = v["result"]
        # Historical sample aliases may differ only in their local display name.
        # Every other field (including full text, chunk IDs and coordinates) must match.
        return {**v, "result": {
            **{k: val for k, val in result.items() if k not in {"title", "metadata"}},
            "metadata": {k: val for k, val in result.get("metadata", {}).items() if k != "file_name"},
        }}
    for f in sorted(directory.glob("*.dp-result.json")):
        match = re.fullmatch(r"([0-9a-f]{64})\.(?:docx|xlsx|pptx|pdf|doc|xlsm)\.dp-result\.json", f.name)
        if match and not wanted(match[1]):
            continue
        v = json.loads(f.read_text())
        sha = v["source_sha256"]
        if match and match[1] != sha:
            raise ValueError("canonical extraction receipt identity mismatch")
        if not wanted(sha):
            continue
        is_canonical = f.name.startswith(sha + ".")
        if sha in receipts:
            if content_identity(receipts[sha]) != content_identity(v):
                raise ValueError("duplicate extraction receipt mismatch")
            if sha in canonical or not is_canonical:
                continue
        receipts[sha] = v
        if is_canonical:
            canonical.add(sha)
    for f in sorted(directory.glob("full-preflight-*.json")):
        match = re.fullmatch(r"full-preflight-([0-9a-f]{64})\.json", f.name)
        if match and not wanted(match[1]):
            continue
        v = json.loads(f.read_text())
        sha = v["source_sha256"]
        if f.name != "full-preflight-" + sha + ".json":
            raise ValueError("full preflight identity mismatch")
        if not wanted(sha):
            continue
        if (f.name != "full-preflight-" + sha + ".json"
                or sha not in receipts or v.get("extraction_max_chars") != INGEST_TEXT_CAP
                or v["result"].get("canonical_uri") != "content-sha256://" + sha):
            raise ValueError("invalid full preflight receipt")
        receipts[sha] = v
    return receipts


def capped_preview(receipt):
    cap = receipt.get("extraction_max_chars", LEGACY_PREVIEW_CAP)
    if cap not in {LEGACY_PREVIEW_CAP, INGEST_TEXT_CAP}:
        raise ValueError("unexpected extraction cap")
    return len(receipt["result"].get("text", "")) >= cap


def known_indexed_sources(directory, verified_index=None):
    # Full runner/index audit remains independent; callers with a validated
    # local index can reuse those exact identities rather than reread receipts.
    indexed = (set(verified_index) if verified_index is not None else
               {json.loads(f.read_text())["source_sha256"]
                for f in directory.glob("persistent-pilot-*.json")})
    # A timed-out ingest may have committed server-side. A separate verified
    # read-only export receipt suppresses blind retries without claiming that
    # per-document embedding completion has been proven.
    recovered = directory / "dp-recovered-server-resource.json"
    if recovered.exists():
        receipt = json.loads(recovered.read_text())
        if (receipt.get("collection_id") != COLLECTION
                or receipt.get("verification") != "RESOURCE_DOCUMENT_CHUNKS_VERIFIED_EMBEDDINGS_NOT_PER_CHUNK_VERIFIED"
                or not receipt.get("export_sha256")):
            raise ValueError("invalid recovered-resource receipt")
        original_export = directory / "dp-export-reconciliation-20261114.json"
        if hashlib.sha256(original_export.read_bytes()).hexdigest() != receipt["export_sha256"]:
            raise ValueError("recovered export receipt mismatch")
        indexed.add(receipt["source_sha256"])
    if verified_index is None:
        indexed.update(load_reconciled(directory))
    return indexed


def select_batch(directory, rows, priority, mode, limit, max_chunks, total_chunk_budget=None, heavy_fallback_max=None, extraction_receipts=None, indexed_sources=None):
    indexed = known_indexed_sources(directory) if indexed_sources is None else indexed_sources
    receipts = load_extraction_receipts(directory) if extraction_receipts is None else extraction_receipts
    extracted = {sha: v["result"] for sha, v in receipts.items()}
    if heavy_fallback_max is not None and (
        mode != "index" or type(heavy_fallback_max) is not int
        or total_chunk_budget is None or not max_chunks < heavy_fallback_max <= total_chunk_budget
    ):
        raise ValueError("invalid heavy fallback budget")
    result = []
    heavy = []
    for sha, row in rows.items():
        if mode == "extract":
            if sha in indexed:
                continue
            if sha in receipts and not (
                receipts[sha].get("extraction_max_chars", LEGACY_PREVIEW_CAP) == LEGACY_PREVIEW_CAP
                and capped_preview(receipts[sha])
            ):
                continue
        else:
            prev = extracted.get(sha)
            if (sha in indexed or not prev or prev["extraction_status"] != "extracted"
                    or capped_preview(receipts[sha]) or not prev["chunks"]):
                continue
            if len(prev["chunks"]) > max_chunks:
                if heavy_fallback_max is not None and len(prev["chunks"]) <= heavy_fallback_max:
                    heavy.append(row)
                continue
        result.append(row)
    if not result and heavy:
        row = min(heavy, key=lambda r: (
            not any(v["external_id"] in priority for v in r["references"]),
            len(extracted[r["sha256"]]["chunks"]), r["sha256"],
        ))
        return [{**row, "heavy_singleton_chunks":len(extracted[row["sha256"]]["chunks"])}]
    ordered = sorted(result, key=lambda r: (
        not any(v["external_id"] in priority for v in r["references"]),
        len(extracted[r["sha256"]]["chunks"]) if mode == "index" else r["bytes"],
        r["sha256"],
    ))[:limit]
    if mode != "index" or total_chunk_budget is None:
        return ordered
    if type(total_chunk_budget) is not int or total_chunk_budget < max_chunks:
        raise ValueError("invalid total chunk budget")
    selected = []
    remaining = total_chunk_budget
    for row in ordered:
        count = len(extracted[row["sha256"]]["chunks"])
        if count > remaining:
            break  # preserve strict priority order; next cycle starts here
        selected.append(row)
        remaining -= count
    return selected


def adaptive_index_timeout(chunks):
    if type(chunks) is not int or not 1 <= chunks <= ADAPTIVE_INDEX_MAX_CHUNKS:
        raise ValueError("invalid adaptive index chunk count")
    return max(180, 90 + 8 * chunks)


def bounded_adaptive_index_batch(directory, batch, extraction_receipts=None):
    """Attach verified extraction sizes and keep cumulative timeout bounded."""
    receipts = load_extraction_receipts(directory) if extraction_receipts is None else extraction_receipts
    selected = []
    budget = ADAPTIVE_INDEX_BATCH_TIMEOUT_BUDGET
    chunks_left = ADAPTIVE_INDEX_MAX_CHUNKS
    for row in batch:
        h = row["sha256"]
        r = receipts.get(h)
        if (not r or r.get("source_sha256") != h or
                r["result"].get("collection_id") != COLLECTION or
                r["result"].get("canonical_uri") != "content-sha256://" + h or
                r["result"].get("extraction_status") != "extracted" or capped_preview(r)):
            raise ValueError("verified adaptive preflight required")
        chunks = len(r["result"]["chunks"])
        timeout = adaptive_index_timeout(chunks)
        if len(selected) >= ADAPTIVE_INDEX_MAX_FILES or chunks > chunks_left or timeout + 10 > budget:
            break
        selected.append({**row, "adaptive_timeout_seconds": timeout, "expected_chunks": chunks})
        chunks_left -= chunks
        budget -= timeout + 10
    if batch and not selected:
        raise ValueError("adaptive index batch could not fit")
    return selected


def operate(directory, row, mode):
    sha = row["sha256"]
    f = directory / row["file"]
    out = directory / (f.name + ".dp-result.json" if mode == "extract"
                       else "persistent-pilot-" + sha[:12] + ".json")
    if mode == "extract" and out.exists():
        prior = json.loads(out.read_text())
        if (prior.get("source_sha256") != sha
                or prior.get("extraction_max_chars", LEGACY_PREVIEW_CAP) != LEGACY_PREVIEW_CAP
                or not capped_preview(prior)):
            raise ValueError("unexpected repeat extraction")
        out = directory / ("full-preflight-" + sha + ".json")
    try:
        raw = verified_bytes(f, sha)
        request_timeout = int(os.environ.get("TA_BATCH_REQUEST_TIMEOUT", "25"))
        if not 25 <= request_timeout <= 180:
            raise ValueError("invalid base request timeout")
        if "adaptive_timeout_seconds" in row:
            if mode != "index":
                raise ValueError("adaptive timeout requires index mode")
            expected = row["expected_chunks"]
            request_timeout = row["adaptive_timeout_seconds"]
            if request_timeout != adaptive_index_timeout(expected) or request_timeout > ADAPTIVE_INDEX_MAX_TIMEOUT:
                raise ValueError("invalid adaptive request timeout")
            print("adaptive_index_timeout", sha[:12], expected, request_timeout, flush=True)
        proc = subprocess.run(
            ["docker", "exec", "-i", "arvectum-local-e2e-api-1", "python", "-c", WORKER,
             mode, f.name, mimetypes.guess_type(f.name)[0] or "application/octet-stream", sha, str(request_timeout)],
            input=raw, capture_output=True, timeout=request_timeout + 10, check=True,
        )
        data = json.loads(proc.stdout)
        r = data["result"]
        if data["source_sha256"] != sha or r["collection_id"] != COLLECTION:
            raise ValueError("wrong DP receipt")
        if mode == "extract" and data.get("extraction_max_chars") != INGEST_TEXT_CAP:
            raise ValueError("wrong extraction cap")
        if mode == "index" and (r["extraction_status"] != "extracted" or not r["embeddings"]):
            raise ValueError("incomplete index receipt")
        if "expected_chunks" in row and (r.get("chunks") != row["expected_chunks"] or
                                         r.get("embeddings") != row["expected_chunks"]):
            raise ValueError("adaptive preflight/index chunk count mismatch")
        temporary = out.with_suffix(".partial")
        with temporary.open("xb") as stream:
            stream.write(proc.stdout)
            stream.flush()
            os.fsync(stream.fileno())
        if out.exists():
            raise ValueError("receipt already exists")
        temporary.replace(out)
        return sha[:12], r["extraction_status"], len(r["chunks"]) if mode == "extract" else r["chunks"]
    except (OSError, ValueError, zipfile.BadZipFile, subprocess.SubprocessError) as exc:
        return sha[:12], "review", type(exc).__name__


def require_prewrite(gate, now=None):
    now = now or datetime.now(UTC)
    stamp = datetime.fromisoformat(gate["verified_at_utc"])
    if (stamp.tzinfo is None or not timedelta(0) <= now - stamp <= timedelta(minutes=45)
            or gate.get("status") != "pass"
            or gate.get("postgresql_mutated_by_preflight") is not False
            or gate.get("postgresql", {}).get("database") != "arvectum_data"
            or not gate.get("backup", {}).get("sha256")):
        raise ValueError("fresh canonical prewrite gate required")


def run_extraction_batch(directory, batch):
    """Bound concurrency; cease new requests after a transport failure."""
    width = 1 if any(Path(row["file"]).suffix == ".pdf" for row in batch) else 2
    with ThreadPoolExecutor(max_workers=width) as pool:
        for start in range(0, len(batch), width):
            wave = batch[start:start + width]
            results = list(pool.map(lambda row: operate(directory, row, "extract"), wave))
            for result in results:
                print(*result, flush=True)
            if any(r[1] == "review" and r[2] in {
                "CalledProcessError", "TimeoutExpired"
            } for r in results):
                print("transport failure: stop batch and reconcile", flush=True)
                raise SystemExit(2)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--snapshot", required=True, type=Path)
    p.add_argument("--directory", required=True, type=Path)
    p.add_argument("--priority-queue", required=True, type=Path)
    p.add_argument("--mode", choices=["extract", "index"], required=True)
    p.add_argument("--limit", type=int, default=12)
    p.add_argument("--max-chunks", type=int, default=5)
    p.add_argument("--formats", nargs="+", choices=["docx", "xlsx", "pdf", "pptx"],
                   default=["docx", "xlsx"])
    p.add_argument("--prewrite-receipt", type=Path)
    p.add_argument("--request-timeout", type=int, default=25)
    a = p.parse_args()
    os.umask(0o077)
    if not 1 <= a.limit <= 30 or not 1 <= a.max_chunks <= 100 or not 25 <= a.request_timeout <= 180:
        raise ValueError("invalid batch")
    os.environ["TA_BATCH_REQUEST_TIMEOUT"] = str(a.request_timeout)
    if a.mode == "index":
        gate = json.loads(a.prewrite_receipt.read_text()) if a.prewrite_receipt else {}
        require_prewrite(gate)
    priority = {r["external_id"] for r in json.loads(a.priority_queue.read_text()) if r["priority"]}
    rows = originals(a.snapshot, a.directory, frozenset("." + f for f in a.formats))
    batch = select_batch(a.directory, rows, priority, a.mode, a.limit, a.max_chunks)
    if a.mode == "extract":
        run_extraction_batch(a.directory, batch)
    else:
        for row in batch:
            result = operate(a.directory, row, a.mode)
            print(*result, flush=True)
            if result[1] == "review":
                raise SystemExit(2)
    print("planned", len(batch), flush=True)


if __name__ == "__main__":
    main()
