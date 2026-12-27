"""Read only latest GEH public list and recorded terminal ingest evidence.

No fetch, database access, submissions or eligibility assertion. Price requests
are counted separately as market research, never direct tender opportunities.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from scripts.ops.read_geh_capture_coverage import (
    _latest,
    _pairs,
    _private_dir,
    _read,
    _stamp,
    read_coverage,
)
from scripts.research.commercial_watch import MAX_INPUT_BYTES, _geh
from src.modules.tender_connectors.etp_gpb.parser import NATIVE

SCHEMA = "tender.geh-private-shortlist/1"
LIMIT = 14


def _text(value, *, required=False):
    if (
        type(value) is str
        and value.strip()
        and value.isprintable()
        and len(value.encode("utf8")) <= 2048
    ):
        return value
    if required:
        raise ValueError("invalid published title")
    return None


def _project(candidates, summary, coverage, *, now):
    if type(summary.get("matching_unexpired")) is not int or summary[
        "matching_unexpired"
    ] != len(candidates):
        raise ValueError("candidate count binding")
    start = _stamp(coverage["from_utc"], now)
    end = _stamp(coverage["through_utc"], now)
    tenders, research = [], 0
    seen = set()
    for c in candidates:
        identity = c["external_id"]
        url = c["first_party_source_url"]
        if (
            type(identity) is not str
            or identity in seen
            or type(url) is not str
            or not url.isprintable()
            or len(url) > 4096
        ):
            raise ValueError("candidate identity")
        seen.add(identity)
        u = urlsplit(url)
        m = NATIVE.fullmatch(u.path)
        if (
            u.scheme != "https"
            or u.netloc != "etpgpb.ru"
            or url != f"https://etpgpb.ru{u.path}"
            or any(ch.isspace() for ch in url)
            or u.query
            or u.fragment
            or not m
            or identity != ":".join(m.groups())
            or m.group(1) not in {"etp", "price_request"}
        ):
            raise ValueError("noncanonical source card link")
        obs = _stamp(c["observed_at_utc"], now)
        deadline = datetime.fromisoformat(c["deadline_utc"])
        if (
            not start <= obs <= end
            or deadline.utcoffset() != UTC.utcoffset(deadline)
            or deadline <= now
            or c["deadline_utc"] != deadline.isoformat()
        ):
            raise ValueError("candidate clocks")
        if m.group(1) == "price_request":
            if c["evidence_status"] != "MARKET_RESEARCH_ONLY":
                raise ValueError("market research binding")
            research += 1
            continue
        if (
            c["evidence_status"] != "PUBLIC_LIST_CARD_RECHECK"
            or type(c["priority_score"]) is not int
            or not 0 <= c["priority_score"] <= 100
            or c["novelty"] not in {"new_verified_ingest", "previous_observation"}
        ):
            raise ValueError("candidate state")
        row = {
            "title": _text(c["title"], required=True),
            "url": url,
            "deadline_utc": deadline.isoformat(),
            "source_time_utc": obs.isoformat(),
            "buyer_as_published": _text(c.get("buyer_as_published")),
            "organizer_as_published": _text(c.get("organizer_as_published")),
            "price_as_published": _text(c.get("price_as_published")),
            "live_status": "UNVERIFIED",
            "eligibility": "UNVERIFIED",
        }
        tenders.append((c, row))
    order = lambda pair: (
        -pair[0]["priority_score"],
        pair[0]["deadline_utc"],
        pair[0]["external_id"],
    )
    selected = sorted(tenders, key=order)[:LIMIT]
    for fresh in sorted(
        (x for x in tenders if x[0]["novelty"] == "new_verified_ingest"), key=order
    )[:LIMIT]:
        if fresh in selected:
            continue
        replace = next(
            (
                i
                for i in range(len(selected) - 1, -1, -1)
                if selected[i][0]["novelty"] != "new_verified_ingest"
            ),
            None,
        )
        if replace is not None:
            selected[replace] = fresh
    return [row for _, row in sorted(selected, key=order)], len(tenders), research


def read_shortlist(root: Path, *, now=None):
    now = datetime.now(UTC) if now is None else now
    if now.utcoffset() is None:
        raise ValueError("clock required")
    now = now.astimezone(UTC)
    coverage = read_coverage(root, now=now)
    base = {
        "schema": SCHEMA,
        "state": "UNAVAILABLE",
        "scope": coverage,
        "items": None,
        "tender_candidates": None,
        "market_research_count": None,
        "recorded_terminal_ingest_proof_verified": False,
        "market_complete": False,
        "live_status_verified": False,
        "eligibility_verified": False,
        "link_kind": "OFFICIAL_PROCEDURE_CARD",
    }
    if coverage["capture_state"] == "STALE":
        return base | {"state": "STALE"}
    if coverage["capture_state"] != "VERIFIED_SOURCE_ONLY":
        return base
    if (
        coverage["recorded_cycle_status"] != "completed"
        or coverage["recorded_ingest_status"] != "completed"
        or coverage["recorded_ingest_stage"] not in {"verified", "no_new"}
    ):
        return base | {"state": "INGEST_NOT_CONFIRMED"}
    try:
        snap = root / coverage["snapshot_id"]
        _private_dir(snap / "guarded-ingest")
        pins = {}

        def pin(rel):
            raw = _read(snap / rel, MAX_INPUT_BYTES)
            pins[rel] = hashlib.sha256(raw).hexdigest()
            return json.loads(raw, object_pairs_hook=_pairs)

        state = pin("guarded-ingest/state.json")
        cycle = pin("cycle-status.json")
        if cycle.get("stage") != "verified":
            raise ValueError("cycle terminal stage")
        if state.get("stage") == "verified":
            pin("guarded-ingest/new-only.json")
        else:
            new = snap / "guarded-ingest/new-only.json"
            if new.exists() or new.is_symlink():
                raise ValueError("unexpected zero-new file")
        for k in ("new", "inserted", "valid", "before", "replay_inserted", "review"):
            if type(state.get(k)) is not int or state[k] < 0:
                raise ValueError("ingest counter")
        after = state.get("after", state["before"])
        if (
            type(after) is not int
            or after < 0
            or type(cycle.get("inserted")) is not int
            or type(cycle.get("database_before")) is not int
            or type(cycle.get("database_after")) is not int
            or cycle["inserted"] != state["inserted"]
            or cycle["database_before"] != state["before"]
            or cycle["database_after"] != after
            or cycle.get("old_rows_unchanged") is not True
            or state.get("review") != coverage["review_rows"]
            or state.get("valid") != coverage["accepted_plan_rows"]
        ):
            raise ValueError("cycle admission receipt mismatch")
        candidates, summary = _geh(snap, now)
        items, count, research = _project(candidates, summary, coverage, now=now)
        for rel, digest in pins.items():
            if hashlib.sha256(_read(snap / rel, MAX_INPUT_BYTES)).hexdigest() != digest:
                raise ValueError("ingest evidence changed")
        if "guarded-ingest/new-only.json" not in pins and (
            (snap / "guarded-ingest/new-only.json").exists()
            or (snap / "guarded-ingest/new-only.json").is_symlink()
        ):
            raise ValueError("ingest evidence changed")
        if _latest(root) != snap or read_coverage(root, now=now) != coverage:
            raise ValueError("public capture changed")
        return base | {
            "state": "VERIFIED_PUBLIC_SHORTLIST",
            "items": items,
            "tender_candidates": count,
            "market_research_count": research,
            "recorded_terminal_ingest_proof_verified": True,
            "ingest_state_sha256": pins["guarded-ingest/state.json"],
        }
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        RecursionError,
        OverflowError,
    ):
        return base


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    a = p.parse_args(argv)
    out = read_shortlist(a.root)
    print(json.dumps(out, sort_keys=True, separators=(",", ":"), ensure_ascii=False))
    return 2 if out["state"] == "UNAVAILABLE" else 0


if __name__ == "__main__":
    raise SystemExit(main())
