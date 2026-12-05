"""Capture bounded primary detail snapshots for previously verified GPB candidates."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import ssl
import time
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import (
    HTTPRedirectHandler,
    HTTPSHandler,
    ProxyHandler,
    Request,
    build_opener,
)

from scripts.research.capture_gpb_geh_pages import BLOCKING_HTTP_STATUSES
from src.modules.tender_connectors.etp_gpb.documents import parse_document_entries


class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        u = urlsplit(newurl)
        if u.scheme != "https" or u.netloc not in {"etpgpb.ru", "new.etpgpb.ru"} or not u.path.startswith("/procedures/"):
            raise ValueError("outside verified detail scope")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Visible(HTMLParser):
    def __init__(self):
        super().__init__()
        self.skip = []
        self.tokens = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.skip.append(tag)

    def handle_endtag(self, tag):
        if self.skip and self.skip[-1] == tag:
            self.skip.pop()

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.tokens.append(" ".join(data.split()))


def inspect(raw, row, final):
    links, unavailable = parse_document_entries(raw, detail_url=final, external_id=row["external_id"])
    p = Visible()
    p.feed(raw.decode("utf8"))
    def normalized(value):
        return value.removeprefix("№").strip()

    number = normalized(row["number_raw"])
    identities = []
    for label in ("Номер извещения", "Номер процедуры"):
        occurrences = [i for i, token in enumerate(p.tokens) if token == label]
        if len(occurrences) > 1:
            raise ValueError("ambiguous source number")
        if occurrences:
            i = occurrences[0]
            if i + 1 >= len(p.tokens):
                raise ValueError("missing source number")
            identities.append(normalized(p.tokens[i + 1]))
    if not number or number == "-" or not identities or set(identities) != {number}:
        raise ValueError("source number not confirmed")
    fields = {}
    for label in ("Номер извещения", "Номер процедуры", "Начальная цена", "Валюта процедуры",
                  "Дата публикации", "Способ закупки", "Текущий статус", "Подача заявок до"):
        if label in p.tokens:
            i = p.tokens.index(label)
            if i + 1 < len(p.tokens):
                fields[label] = p.tokens[i + 1]
    return fields, links, unavailable


def list_observations(root):
    """Read independent list evidence, never derive expected identity from detail."""
    from scripts.research.technical_document_evidence import read_verified_bytes

    if root.name in {"active-priority-details", "historical-priority-details"}:
        path = root.parent / "geh-verified-db-input-history400.json"
        if not path.is_file() or path.is_symlink():
            raise ValueError("independent list number evidence missing; review required")
        entries = json.loads(path.read_text())["accepted"]
    elif root.name == "details" and root.parent.name == "detail-lane":
        # Historical archive queues were independently built against committed
        # import inputs and DB hashes. Keep all pinned queue generations so old
        # detail receipts can still be reconciled to their original list.
        directory = root.parent / "autonomous-runner"
        entries = []
        for path in sorted(directory.glob("queue-*.json")):
            if not re.fullmatch(r"queue-[0-9a-f]{64}", path.stem):
                raise ValueError("invalid archive list evidence identity")
            queue = json.loads(read_verified_bytes(path, path.stem[6:]))
            if queue.get("schema") != "geh_archive_priority_v1":
                raise ValueError("invalid archive list evidence schema")
            entries.extend(r["entry"] for r in queue["candidates"])
    else:
        raise ValueError("independent list number evidence unavailable; review required")
    result = {}
    for entry in entries:
        row = entry["observation"]
        ident = (row["external_id"], row["source_sha256"], row["detail_url"])
        number = row["number_raw"]
        if ident in result and result[ident] != number:
            raise ValueError("conflicting independent list number evidence")
        result[ident] = number
    return result


def require_list_number(receipt, observations):
    key = (receipt["external_id"], receipt["source_sha256"], receipt["source_url"])
    number = observations.get(key)
    if not isinstance(number, str) or not number.removeprefix("№").strip() or number.strip()=="-":
        raise ValueError("independent list number requires review")
    return number


def verified_detail(root, receipt, *, observations=None):
    """Replay stored detail evidence; historical boolean alone is not proof."""
    from scripts.research.technical_document_evidence import read_verified_bytes

    ident=receipt.get("external_id", "")
    if (not isinstance(ident,str) or not re.fullmatch(r"(?:etp|price_request):[0-9]+",ident)
            or type(receipt.get("status")) is not int or receipt["status"]!=200
            or receipt.get("number_present") is not True):
        raise ValueError("detail receipt identity mismatch")
    fields=receipt.get("fields")
    if not isinstance(fields,dict):
        raise TypeError("historical detail number requires review")
    numbers=[fields[k] for k in ("Номер извещения","Номер процедуры") if k in fields]
    if not numbers or any(not isinstance(n,str) or not n.removeprefix("№").strip() for n in numbers):
        raise ValueError("historical detail number requires review")
    if len({n.removeprefix("№").strip() for n in numbers})!=1:
        raise ValueError("historical detail number conflict")
    expected=require_list_number(receipt,list_observations(root) if observations is None else observations)
    raw=read_verified_bytes(root/(ident.replace(":","-")+".html"),receipt["sha256"])
    observed,links,_=inspect(raw,{"external_id":ident,"number_raw":expected},receipt["final_url"])
    if any(observed.get(k)!=fields.get(k) for k in ("Номер извещения","Номер процедуры")):
        raise ValueError("historical detail number evidence mismatch")
    return raw,links


def capture(root, row):
    url = row["detail_url"]
    u = urlsplit(url)
    if u.scheme != "https" or u.netloc != "etpgpb.ru":
        raise ValueError("unexpected source")
    op = build_opener(ProxyHandler({}), SafeRedirect(), HTTPSHandler(context=ssl.create_default_context()))
    with op.open(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=12) as response:
        raw = response.read(4_000_001)
        final = response.geturl()
        if response.status != 200 or len(raw) > 4_000_000:
            raise ValueError("unexpected response")
    fields, links, unavailable = inspect(raw, row, final)
    file = root / (row["external_id"].replace(":", "-") + ".html")
    if file.exists():
        if file.is_symlink() or file.read_bytes() != raw:
            raise ValueError("orphan snapshot differs from current source; review required")
    else:
        with file.open("xb") as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
    time.sleep(0.5)
    return {"external_id": row["external_id"], "source_url": url, "final_url": final,
            "source_sha256": row["source_sha256"], "status": 200,
            "sha256": hashlib.sha256(raw).hexdigest(), "number_present": True, "fields": fields,
            "document_labels": [v["original_filename"] for v in links],
            "published_document_links": links, "unavailable_document_labels": unavailable, "observed_at": datetime.now(UTC).isoformat()}


def select_candidates(rows, priority, seen, limit):
    """Preserve sale observations but do not queue them as procurement demand."""
    pending = [e["observation"] for e in rows
               if e["observation"]["external_id"] in priority - seen]
    sales = [r for r in pending if r["external_id"].startswith("sale:")]
    demand = [r for r in pending if not r["external_id"].startswith("sale:")]
    return demand[:limit], sales


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--stage", choices=["accepting", "completed"], required=True)
    p.add_argument("--limit", type=int, default=20)
    args = p.parse_args()
    if not 1 <= args.limit <= 30:
        raise ValueError("invalid bounded batch")
    os.umask(0o077)
    root = args.root
    output = root / ("active-priority-details" if args.stage == "accepting" else "historical-priority-details")
    output.mkdir(mode=0o700, exist_ok=True)
    manifest = output / "receipts.json"
    existing = json.loads(manifest.read_text()) if manifest.exists() else []
    seen = {r["external_id"] for r in existing if r.get("status") == 200}
    priority = {r["external_id"] for r in json.loads((root / "geh-metadata-priority-history400.json").read_text()) if r["stage"] == args.stage}
    rows = json.loads((root / "geh-verified-db-input-history400.json").read_text())["accepted"]
    review_file = output / "detail-review.json"
    reviews = json.loads(review_file.read_text()) if review_file.exists() else {}
    excluded = {k for k, v in reviews.items() if v["attempts"] >= 3}
    selected, sales = select_candidates(rows, priority, seen | excluded, args.limit)
    if sales:
        print("excluded_sale_observations", len(sales), flush=True)

    for row in selected:
        try:
            receipt = capture(output, row)
        except (OSError, ValueError) as exc:
            receipt = {"external_id": row["external_id"], "error": type(exc).__name__,
                       "reason": str(exc)[:200], "http_status": getattr(exc, "code", None)}
        if receipt.get("status") != 200:
            key = receipt["external_id"]
            reviews[key] = {**receipt, "attempts": reviews.get(key, {}).get("attempts", 0) + 1}
            tmp_review = review_file.with_suffix(".partial")
            with tmp_review.open("w") as out:
                json.dump(reviews, out, ensure_ascii=False, indent=2)
                out.flush()
                os.fsync(out.fileno())
            tmp_review.replace(review_file)
            print("review", reviews[key], flush=True)
            if receipt.get("http_status") in BLOCKING_HTTP_STATUSES:
                raise RuntimeError("source detail access restricted; stop batch")
            continue
        existing.append(receipt)
        tmp = manifest.with_suffix(".partial")
        with tmp.open("w") as out:
            json.dump(existing, out, ensure_ascii=False, indent=2)
            out.flush()
            os.fsync(out.fileno())
        tmp.replace(manifest)
        print(receipt["external_id"], receipt["fields"].get("Текущий статус"), len(receipt["published_document_links"]), flush=True)
    print("attempted", len(selected), "total captured", len(existing), flush=True)


if __name__ == "__main__":
    main()
