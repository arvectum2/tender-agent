"""Disk-backed revision grouping and complete screening, no aggregate row cap."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from decimal import Decimal
from itertools import groupby
from pathlib import Path
from tempfile import TemporaryDirectory

from src.modules.daily_tender_run.profiles import load_daily_tender_profile
from src.modules.daily_tender_run.screening import _screen_card
from src.modules.daily_tender_run.soap_discovery.active_shortlist import (
    ARVECTUM_PRICE_CEILINGS_RUB,
    owner_candidate,
)
from src.modules.daily_tender_run.soap_discovery.profile_projection import (
    screen_snapshot,
)
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    directory,
    ident,
    js,
    put,
    syncdir,
)
from src.modules.daily_tender_run.soap_discovery.soap_catalog import Snapshot
from src.modules.daily_tender_run.soap_discovery.soap_projection import (
    Notice,
    ProjectionError,
    latest_observed,
)


def unpack(raw):
    d = json.loads(raw)
    for k in ("published_utc", "deadline_utc"):
        if d[k] is not None:
            d[k] = datetime.fromisoformat(d[k])
    if d["price_rub"] is not None:
        d["price_rub"] = Decimal(d["price_rub"])
    return Notice(**d)


def dtr_profile_coverage(profiles, by_law, conflicts, rejections, counts, *, now):
    """Sealed readback of configured cells; never treat an absent law as empty."""
    result = {}
    for profile in profiles:
        law = profile.law
        cells = by_law.get(law, ())
        verified = sum(cell["status"] == "VERIFIED" for cell in cells)
        revision_holds = conflicts.get(law, 0)
        rejected = rejections.get(law, 0)
        observed = (
            bool(cells)
            and verified == len(cells)
            and not revision_holds
            and not rejected
        )
        result[profile.profile_id] = {
            "law": law,
            "state": (
                "OBSERVED_SCOPE_ONLY"
                if observed
                else "INCOMPLETE_SCOPE"
                if cells
                else "UNOBSERVED"
            ),
            "planned_cells": len(cells),
            "verified_cells": verified,
            "revision_holds": revision_holds,
            "rejected_members": rejected,
            "scope_sha256": hashlib.sha256(js(list(cells))).hexdigest(),
            "counts": counts[profile.profile_id] if observed else None,
            "current_market_complete": False,
            "cancellation_scope_verified": False,
        }
    return {
        "schema": "tender.dtr-soap-profile-coverage/1",
        "observed_at_utc": now.astimezone(UTC).isoformat(),
        "current_market_complete": False,
        "profiles": result,
    }


@contextmanager
def private_writer(path):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as f:
        yield f
        f.flush()
        os.fsync(f.fileno())


def export_screened(queue, keys, profile_ids, *, now, output):
    """Export every selected registry to every matching profile, not top N.

    Verified archives in partial cells are also consumed. Incomplete coverage remains
    visible; a complete export of observed cells is not a market/legal claim.
    Output directory is exclusive and completion manifest is written last.
    """
    if (
        now.utcoffset() is None
        or not keys
        or len(set(keys)) != len(keys)
        or not profile_ids
        or len(set(profile_ids)) != len(profile_ids)
    ):
        raise ValueError("screen_scope")
    profiles = tuple(load_daily_tender_profile(p) for p in profile_ids)
    out = Path(output)
    if not out.is_absolute() or out.resolve() != out or out.is_relative_to(queue.root):
        raise CollectionHold("screen_output_location")
    directory(out.parent)
    out.mkdir(mode=0o700)
    directory(out)
    counts = {p.profile_id: {"screened": 0, "in": 0, "out": 0} for p in profiles}
    shortlisted = {p.profile_id: {"observed": 0, "needs_review": 0} for p in profiles}
    cells = []
    by_law = defaultdict(list)
    revision_holds_by_law = defaultdict(int)
    rejected_by_law = defaultdict(int)
    documents = 0
    selected = 0
    conflicts = 0
    rejected_members = 0
    chain = hashlib.sha256()
    shortlist_chain = hashlib.sha256()
    with TemporaryDirectory(dir=out) as tmp:
        db = sqlite3.connect(Path(tmp) / "index.sqlite3")
        try:
            db.execute(
                "CREATE TABLE notices(law TEXT NOT NULL, registry TEXT NOT NULL, payload TEXT NOT NULL)"
            )
            db.execute("CREATE TABLE member_reviews(payload TEXT NOT NULL)")
            for k in keys:
                s = queue.status(k)
                from src.modules.daily_tender_run.soap_discovery.queue_runner import (
                    closed_day,
                )

                future = k.day > closed_day(now)
                if future:
                    s["status"] = "NOT_DUE" if s["status"] == "MISSING" else "REVIEW"
                slice_id = ident(k)
                cells.append({"slice": slice_id, **s})
                by_law[k.law].append({"slice": slice_id, "status": s["status"]})
                if future:
                    continue

                def reject_member(e, slice_id=slice_id):
                    nonlocal rejected_members
                    db.execute(
                        "INSERT INTO member_reviews VALUES (?)",
                        (json.dumps({"slice": slice_id, **e}, ensure_ascii=False),),
                    )
                    rejected_members += 1

                before = rejected_members
                for n in queue.iter_documents(
                    k, allow_partial=True, on_reject=reject_member
                ):
                    if not isinstance(n, Notice) or n.law != k.law:
                        raise CollectionHold("unsupported_screen_event")
                    db.execute(
                        "INSERT INTO notices VALUES (?,?,?)",
                        (
                            n.law,
                            n.registry,
                            json.dumps(asdict(n), ensure_ascii=False, default=str),
                        ),
                    )
                    documents += 1
                rejected_this_cell = rejected_members - before
                if rejected_this_cell != s.get("rejected_members", 0):
                    raise CollectionHold("member_review_binding")
                rejected_by_law[k.law] += rejected_this_cell
                db.commit()
            db.execute("CREATE INDEX group_index ON notices(law,registry)")
            db.commit()
            coverage = (
                all(c["status"] == "VERIFIED" for c in cells) and not rejected_members
            )
            with (
                private_writer(out / "screened.jsonl") as f,
                private_writer(out / "active-shortlist.jsonl") as active,
            ):

                def emit(obj):
                    b = js(obj)
                    f.write(b)
                    chain.update(b)

                for (payload,) in db.execute(
                    "SELECT payload FROM member_reviews ORDER BY rowid"
                ):
                    emit(
                        {
                            "kind": "member_review",
                            "coverage_complete": False,
                            **json.loads(payload),
                        }
                    )
                cur = db.execute(
                    "SELECT law,registry,payload FROM notices ORDER BY law,registry"
                )
                for (law, registry), group in groupby(
                    cur, key=lambda row: (row[0], row[1])
                ):
                    try:
                        rows = latest_observed(tuple(unpack(row[2]) for row in group))
                    except ProjectionError:
                        conflicts += 1
                        revision_holds_by_law[law] += 1
                        emit(
                            {
                                "kind": "revision_review",
                                "law": law,
                                "registry": registry,
                                "reason": "revision_conflict_or_chronology",
                                "coverage_complete": coverage,
                            }
                        )
                        continue
                    selected += len(rows)
                    for p in profiles:
                        if p.law != law:
                            continue
                        result = screen_snapshot(
                            Snapshot((), rows, ()), p, _screen_card, now=now
                        )
                        for r in result.rows:
                            candidate = owner_candidate(
                                rows[0], r, profile_id=p.profile_id, now=now
                            )
                            if candidate is not None:
                                b = js(candidate)
                                active.write(b)
                                shortlist_chain.update(b)
                                bucket = (
                                    "observed"
                                    if candidate["state"] == "OBSERVED_CANDIDATE"
                                    else "needs_review"
                                )
                                shortlisted[p.profile_id][bucket] += 1
                            counts[p.profile_id]["screened"] += 1
                            counts[p.profile_id][r.screening.lower()] += 1
                            emit(
                                {
                                    "kind": "screened",
                                    "profile": p.profile_id,
                                    "coverage_complete": coverage,
                                    **asdict(r),
                                }
                            )
        finally:
            db.close()
    report = {
        "status": "OBSERVED_SCOPE_SCREENED"
        if coverage and not conflicts
        else "PARTIAL_OR_REVIEW",
        "current_market_complete": False,
        "cancellation_scope_verified": False,
        "cells": cells,
        "documents": documents,
        "selected": selected,
        "revision_holds": conflicts,
        "rejected_members": rejected_members,
        "profiles": counts,
        "profile_coverage": dtr_profile_coverage(
            profiles, by_law, revision_holds_by_law, rejected_by_law, counts, now=now
        ),
        "screened_sha256": chain.hexdigest(),
        "active_shortlist": {
            "schema": "tender.dtr-soap-active-shortlist/1",
            "sha256": shortlist_chain.hexdigest(),
            "observed_at_utc": now.astimezone(UTC).isoformat(),
            "current_market_complete": False,
            "eligibility_verified": False,
            "live_status_verified": False,
            "cancellation_scope_verified": False,
            "retention": "SOURCE_HISTORICAL_CELLS_IN_SCOPE_UNTIL_DEADLINE",
            "observed_counts": shortlisted,
            "max_price_rub_by_profile": {
                profile.profile_id: (
                    str(ARVECTUM_PRICE_CEILINGS_RUB[profile.profile_id])
                    if profile.profile_id in ARVECTUM_PRICE_CEILINGS_RUB
                    else None
                )
                for profile in profiles
            },
        },
    }
    put(out / "REPORT.json", js(report))
    syncdir(out.parent)
    return report
