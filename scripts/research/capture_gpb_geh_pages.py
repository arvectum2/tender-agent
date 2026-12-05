"""Resume bounded first-party GEH group list discovery from saved page receipts."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import ssl
import stat
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import (
    HTTPRedirectHandler,
    HTTPSHandler,
    ProxyHandler,
    Request,
    build_opener,
)

from scripts.research.import_gpb_geh_snapshots import stage_for
from src.modules.tender_connectors.etp_gpb.parser import parse_list

BLOCKING_HTTP_STATUSES = frozenset({401, 402, 403, 429, 503})
MAX_BYTES = 4_000_000
PAGINATOR = re.compile(r'<ul class="paginationSwitcher[^"]*"[^>]*>(.*?)</ul>', re.DOTALL)
CURRENT = re.compile(r'<li class="active paginationSwitcher__item"[^>]*>\s*<span[^>]*>\s*(\d+)\s*</span>')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def page_markers(raw):
    html = raw.decode("utf-8")
    blocks = PAGINATOR.findall(html)
    if len(blocks) != 1:
        raise ValueError("ambiguous or missing pagination block")
    currents = CURRENT.findall(blocks[0])
    if len(currents) != 1:
        raise ValueError("ambiguous or missing current pagination marker")
    current = int(currents[0])
    numbers = [int(v) for v in re.findall(r">\s*(\d+)\s*</span>", blocks[0])]
    if not numbers or current not in numbers or not 1 <= current <= max(numbers) <= 1000:
        raise ValueError("invalid paginator bounds")
    return current, max(numbers)


def page_url(base, page):
    u = urlsplit(base)
    stage_for(base)
    params = dict(parse_qsl(u.query))
    if params.get("per") != "20" or not 1 <= page <= 1000:
        raise ValueError("invalid page or batch size")
    params["page"] = str(page)
    return urlunsplit((u.scheme, u.netloc, u.path, urlencode(params), ""))


def capture(root, base, page, prefix):
    url = page_url(base, page)
    opener = build_opener(ProxyHandler({}), NoRedirect(),
                         HTTPSHandler(context=ssl.create_default_context()))
    with opener.open(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=15) as res:
        raw = res.read(MAX_BYTES + 1)
        if res.status != 200 or res.geturl() != url:
            raise ValueError("unexpected HTTP result")
    if len(raw) > MAX_BYTES:
        raise ValueError("oversize source")
    current, last = page_markers(raw)
    if current != page:
        raise ValueError("unexpected source page")
    rows = parse_list(raw, url)
    name = f"{prefix}_p{page}"
    target = root / (name + ".html")
    try:
        with target.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError:
        # A crash after fsync but before receipt publication can leave an
        # original. Reconcile only with a fresh, fully validated exact response.
        # Never replace an orphan or follow a symlink.
        fd = os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            before = os.fstat(stream.fileno())
            if (not stat.S_ISREG(before.st_mode) or before.st_size != len(raw)
                    or stream.read(MAX_BYTES + 1) != raw):
                raise ValueError("orphan page conflicts with validated response")
            after = os.fstat(stream.fileno())
            current_path = target.stat(follow_symlinks=False)
            identity = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
            if identity(before) != identity(after) or identity(after) != identity(current_path):
                raise ValueError("orphan page identity changed")
            os.fsync(stream.fileno())
    time.sleep(0.5)
    return {"name": name, "url": url, "status": 200,
            "sha256": hashlib.sha256(raw).hexdigest(), "rows": len(rows),
            "ids": [r["external_id"] for r in rows],
            "advertised_last_page": last, "current_page": current,
            "observed_at": datetime.now(UTC).isoformat()}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--stage", choices=["accepting", "completed"], required=True)
    p.add_argument("--start", required=True, type=int)
    p.add_argument("--end", required=True, type=int)
    a = p.parse_args()
    os.umask(0o077)
    if not 1 <= a.end - a.start + 1 <= 20:
        raise ValueError("invalid bounded range")
    manifest = a.output / "gpb-geh-section-receipts.json"
    existing = json.loads(manifest.read_text())
    base = next(r for r in existing if stage_for(r["url"]) == a.stage)
    if hashlib.sha256((a.output / (base["name"] + ".html")).read_bytes()).hexdigest() != base["sha256"]:
        raise ValueError("base receipt mismatch")
    _, last = page_markers((a.output / (base["name"] + ".html")).read_bytes())
    prefix = "geh_active" if a.stage == "accepting" else "geh_hist"
    tasks = [n for n in range(a.start, min(a.end, last) + 1)
             if f"{prefix}_p{n}" not in {r["name"] for r in existing}]
    # Serial requests ensure that a blocking response cannot be followed by
    # queued or concurrently scheduled requests in the same batch.
    attempted = 0
    for n in tasks:
        attempted += 1
        try:
            r = capture(a.output, base["url"], n, prefix)
        except (OSError, ValueError) as exc:
            review = {"page": n, "error": type(exc).__name__,
                      "http_status": getattr(exc, "code", None)}
            with (a.output / "gpb-geh-capture-review.jsonl").open("a") as stream:
                json.dump(review, stream, ensure_ascii=False)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            print("review", review, flush=True)
            if isinstance(exc, HTTPError) and exc.code in BLOCKING_HTTP_STATUSES:
                raise
            continue
        existing.append(r)
        temp = manifest.with_suffix(".partial")
        with temp.open("w") as stream:
            json.dump(existing, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(manifest)
        print(r["name"], r["rows"], r["advertised_last_page"], flush=True)
    print("attempted", attempted, flush=True)


if __name__ == "__main__":
    main()
