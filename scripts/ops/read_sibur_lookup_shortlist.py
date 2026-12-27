"""Optional private SIBUR lookup metadata from original public registry pages.

The observed procedure-number href is the generic SRM portal, not a card.
Never fetch a link, infer a deep link or expose procurement contact fields.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import UTC, datetime
from pathlib import Path

from scripts.ops.read_sibur_source_status import (
    _blob,
    _dir,
    _evaluate,
    _project_items,
    _sha,
)
from scripts.research.commercial_watch import MAX_PAGE_BYTES
from src.modules.tender_connectors.sibur.parser import _Table, page_url, parse_page

SCHEMA = "tender.sibur-private-shortlist/3"
PORTAL = "https://srm.sibur.ru/"
NUMBER = re.compile(r"[0-9]{7}/[0-9]{1,32}")


class NumberAnchors(_Table):
    """Track only visible procedure-number anchors in the existing table shape."""

    def __init__(self):
        super().__init__()
        self.number_anchors = []
        self._current = []
        self._anchor = None

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if not self.active:
            return
        if tag == "tr":
            self._current = []
        if (
            tag == "a"
            and self.row is not None
            and len(self.row) == 0
            and self.cell is not None
        ):
            if self._anchor is not None:
                raise ValueError("nested procedure-number anchor")
            values = [v for k, v in attrs if k == "href"]
            self._anchor = (values[0] if len(values) == 1 else None, [])

    def handle_data(self, data):
        super().handle_data(data)
        if self._anchor is not None:
            self._anchor[1].append(data)

    def handle_endtag(self, tag):
        if self.active:
            if tag == "a" and self._anchor is not None:
                href, parts = self._anchor
                self._current.append((href, " ".join("".join(parts).split())))
                self._anchor = None
            if tag in {"td", "th", "tr", "table"} and self._anchor is not None:
                raise ValueError("unterminated procedure-number anchor")
            if tag == "tr" and self.row is not None:
                self.number_anchors.append(tuple(self._current))
        super().handle_endtag(tag)


def _number_portal(raw, expected_page, candidate):
    page = parse_page(raw, expected_page)
    if page.sha256 != candidate["source_sha256"]:
        raise ValueError("candidate source page mismatch")
    matching = [r for r in page.records if r["external_id"] == candidate["external_id"]]
    if len(matching) != 1:
        raise ValueError("candidate source identity mismatch")
    row = matching[0]
    number = row["external_id"]
    if (
        not isinstance(number, str)
        or NUMBER.fullmatch(number) is None
        or row["title"] != candidate["title"]
        or row["source_url"] != candidate["first_party_source_url"]
    ):
        raise ValueError("published procedure number mismatch")
    parser = NumberAnchors()
    parser.feed(json.loads(raw)["content"])
    parser.close()
    if len(parser.number_anchors) != len(page.records) + 1:
        raise ValueError("procedure-number row denominator mismatch")
    anchors = parser.number_anchors[int(row["source_row"])]
    # A different link is not silently offered as an official direct card.
    portal = PORTAL if anchors == ((PORTAL, number),) else None
    return number, portal


def read_lookup_shortlist(
    watch_root: Path, sibur_root: Path, older_watch: Path, *, now=None
):
    now = datetime.now(UTC) if now is None else now
    if now.utcoffset() is None:
        raise ValueError("clock")
    now = now.astimezone(UTC)
    scope, candidates = _evaluate(watch_root, sibur_root, older_watch, now=now)
    base = {
        "schema": SCHEMA,
        "state": "UNAVAILABLE",
        "scope": scope,
        "link_kind": "OFFICIAL_REGISTRY_PAGE",
        "context_kind": "ORGANIZER_AS_PUBLISHED_NOT_BUYER",
        "lookup_kind": "PUBLISHED_PROCEDURE_NUMBER_AND_OPTIONAL_GENERIC_PORTAL",
        "items": None,
    }
    if scope["state"] == "STALE":
        return base | {"state": "STALE"}
    if scope["state"] != "VERIFIED_PUBLIC_SNAPSHOT" or candidates is None:
        return base
    try:
        items = _project_items(scope, candidates, with_context=True)
        order = lambda c: (
            -c["priority_score"],
            c["deadline_utc"] or "9999-12-31T00:00:00+00:00",
            c["external_id"],
        )
        selected = sorted(candidates, key=order)[:14]
        urls = {page_url(n): n for n in range(1, scope["pages_verified"] + 1)}
        snapshot = sibur_root / f"daily-commercial-{scope['run_id']}"
        _dir(snapshot)
        receipt_raw = _blob(snapshot / "receipts.json")
        if _sha(receipt_raw) != scope["source_receipt_sha256"]:
            raise ValueError("source receipt changed")
        raws = {}
        for item, candidate in zip(items, selected, strict=True):
            pg = urls[item["url"]]
            if pg not in raws:
                raws[pg] = _blob(snapshot / f"page-{pg:03d}.json", MAX_PAGE_BYTES)
            number, portal = _number_portal(raws[pg], pg, candidate)
            item.update(
                procedure_number_as_published=number,
                portal_shortcut_url=portal,
                portal_shortcut_kind="OFFICIAL_SRM_PORTAL_NOT_DIRECT_CARD"
                if portal
                else "UNAVAILABLE",
            )
        again, recandidates = _evaluate(watch_root, sibur_root, older_watch, now=now)
        if again != scope or recandidates != candidates:
            raise ValueError("source changed during lookup enrichment")
        return base | {"state": "VERIFIED_PUBLIC_SHORTLIST", "items": items}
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
    p.add_argument("--root", required=True, type=Path)
    p.add_argument("--sibur-root", required=True, type=Path)
    p.add_argument("--older-watch", required=True, type=Path)
    a = p.parse_args(argv)
    result = read_lookup_shortlist(a.root, a.sibur_root, a.older_watch)
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return 2 if result["state"] == "UNAVAILABLE" else 0


if __name__ == "__main__":
    raise SystemExit(main())
