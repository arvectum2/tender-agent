"""Prepare bounded new archive bridge entries; never write PostgreSQL or activate them."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from scripts.research.prepare_sibur_archive_index import FORMATS, QUERY, SHA, prepare
from scripts.research.reconciled_sibur_index import load

LIMIT = 160
QUEUE = re.compile(r"^    (commercial-outcome-queue-v(\d+)\.json): ([a-f0-9]{64})$", re.M)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def approved_queue(checkpoint, directory):
    matches = QUEUE.findall(checkpoint.read_text())
    if not matches:
        raise ValueError("no checkpoint-pinned priority queue")
    name, _, sha = max(matches, key=lambda x: int(x[1]))
    path = directory / name
    if path.is_symlink() or digest(path) != sha:
        raise ValueError("priority queue digest mismatch")
    return path, sha


def candidates(source, priorities, db_rows, excluded, limit=LIMIT):
    if not 1 <= limit <= LIMIT:
        raise ValueError("refresh bound")
    known = {}
    for r in db_rows:
        key = (r["external_id"], r["sha256"])
        if key in known:
            raise ValueError("duplicate DB identity")
        known[key] = r["raw_meta"] or {}
    by = {}
    for path in sorted(source.glob("*.json")):
        if not SHA.fullmatch(path.stem):
            continue
        r = json.loads(path.read_text())
        sha = r.get("sha256")
        if r.get("status") != "captured" or sha in excluded:
            continue
        if not isinstance(sha, str) or not SHA.fullmatch(sha):
            raise ValueError("invalid capture identity")
        if Path(r["file"]).suffix not in FORMATS:
            continue
        if hashlib.sha256(r["url"].encode()).hexdigest() != path.stem:
            raise ValueError("invalid receipt URL identity")
        for ref in r["references"]:
            i = ref["external_id"]
            meta = known.get((i, sha), {})
            item = {k: r[k] for k in ("url", "bytes", "mime", "file")} | {"reference": ref}
            if item not in meta.get("capture_receipts", []):
                continue
            if meta.get("dp_index") is not None:
                raise ValueError("unreconciled DP identity outside receipts")
            a = by.setdefault(sha, {"sha256": sha, "file": r["file"], "size_bytes": r["bytes"], "refs": {}, "ids": set()})
            if a["file"] != r["file"] or a["size_bytes"] != r["bytes"]:
                raise ValueError("capture identity mismatch")
            key = (i, r["url"], ref["source_sha256"], ref["source_row"])
            a["refs"][key] = {"external_id": i, "source_url": r["url"], "list_sha256": ref["source_sha256"], "source_row": ref["source_row"]}
            if i in priorities:
                a["ids"].add(i)
    eligible = [a for a in by.values() if a["ids"]]
    def rank(a):
        ids = a["ids"]
        return (not any(priorities[i].get("p0") and priorities[i].get("budget_estimate_verified") is not True for i in ids),
                not any(priorities[i].get("project_ids") for i in ids), a["size_bytes"], a["sha256"])
    rows = []
    for a in sorted(eligible, key=rank)[:limit]:
        ids = a["ids"]
        rows.append({"sha256": a["sha256"], "file": a["file"], "size_bytes": a["size_bytes"],
                     "source_refs": list(a["refs"].values()), "tags": ["priority_archive_refresh"],
                     "p0_scope": any(priorities[i].get("p0") for i in ids),
                     "project_ids": sorted({j for i in ids for j in priorities[i].get("project_ids", [])})})
    return {"rows": rows, "candidate_count": len(eligible)}


def merge(old, increment, indexed, metadata):
    if old["schema"] != "sibur_archive_index_bridge_v1":
        raise ValueError("wrong bridge schema")
    existing = {x["sha256"] for x in old["ready"]}
    new = {x["sha256"] for x in increment["ready"]}
    if len(existing) != len(old["ready"]) or len(new) != len(increment["ready"]) or existing & new or indexed & new:
        raise ValueError("duplicate refresh identities")
    result = dict(old)
    result["ready"] = old["ready"] + increment["ready"]
    result["review"] = old["review"] + increment["review"]
    result["refresh"] = metadata
    result["counts"] = {"ready": len(result["ready"]), "review": len(result["review"]),
        "ready_p0": sum(x["p0_scope"] for x in result["ready"]),
        "committed_links": sum(len(x["committed_captures"]) for x in result["ready"]),
        "review_reasons": dict(Counter(x["reason"] for x in result["review"]))}
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--digest", required=True)
    p.add_argument("--limit", type=int, default=LIMIT)
    args = p.parse_args()
    os.umask(0o077)
    root = args.root
    directory = root / "sibur-sales-map-20261115"
    checkpoint = Path(__file__).resolve().parents[2] / ".agent/checkpoints/TA-SIBUR-SIONIKA-SALES-MAP-20261115.yaml"
    source = root / "sibur-archive-discovery/categories/documents"
    bridge = directory / "archive-index-bridge-v1.json"
    if digest(bridge) != args.digest:
        raise ValueError("bridge digest mismatch")
    old = json.loads(bridge.read_text())
    priority_path, priority_sha = approved_queue(checkpoint, directory)
    priorities = {x["external_id"]: x for x in json.loads(priority_path.read_text())["rows"]}
    docs = root / "documents"
    idx = {json.loads(x.read_text())["source_sha256"] for x in docs.glob("persistent-pilot-*.json")} | set(load(docs))
    db = json.loads(subprocess.check_output(["docker", "exec", "arvectum-local-e2e-api-1", "python", "-c", QUERY], timeout=60))
    selected = candidates(source, priorities, db, idx | {x["sha256"] for x in old["ready"]} | {x["sha256"] for x in old["review"] if x["reason"]=="structure_review"}, args.limit)
    new = prepare(selected, source, db, idx)
    result = {"new_ready": len(new["ready"]), "candidate_count": selected["candidate_count"], "new_review": len(new["review"]), "prior_digest": args.digest, "indexed_count": len(idx), "priority_digest": priority_sha}
    if new["ready"] or any(x["reason"]=="structure_review" for x in new["review"]):
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        result["priority_file"] = priority_path.name
        merged = merge(old, new, idx, result.copy())
        path = directory / ("archive-index-bridge-auto-" + stamp + ".json")
        with path.open("x") as f:
            json.dump(merged, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        result.update(file=path.name, digest=digest(path), total_ready=len(merged["ready"]))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
