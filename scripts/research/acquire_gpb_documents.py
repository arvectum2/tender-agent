"""Capture bounded public GPB attachments without opening archives or executing files."""
from __future__ import annotations

import argparse
import hashlib
import http.client
import io
import json
import os
import ssl
import time
import zipfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import (
    HTTPRedirectHandler,
    HTTPSHandler,
    ProxyHandler,
    Request,
    build_opener,
)

from src.modules.tender_connectors.etp_gpb.documents import parse_document_entries

MAX_BYTES = 25 * 1024 * 1024
OFFICE = {".docx": "word/document.xml", ".xlsx": "xl/workbook.xml"}
SUPPORTED = {".pdf", ".docx", ".xlsx", ".png", ".jpg", ".doc", ".xls", ".rar", ".zip", ".7z"}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class CaptureRejected(ValueError):
    """Stable reason code, never raw response or URL."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason_code = reason


def capture_failure(row, exc):
    if isinstance(exc, CaptureRejected):
        reason = exc.reason_code
    elif isinstance(exc, HTTPError):
        reason = "http_status"
    elif isinstance(exc, http.client.RemoteDisconnected):
        reason = "remote_disconnected"
    elif isinstance(exc, (TimeoutError, URLError)):
        reason = "transport_timeout_or_url_error"
    elif isinstance(exc, OSError):
        reason = "os_error_unclassified"
    else:
        reason = "validation_unclassified"
    code = getattr(exc, "code", None)
    return {**row, "capture_status": "review", "error": type(exc).__name__,
            "http_status": code if type(code) is int else None, "failure_reason": reason}


def valid_bytes(raw, ext):
    if not raw or len(raw) > MAX_BYTES:
        return False
    if ext == ".pdf":
        return raw.startswith(b"%PDF-") and b"%%EOF" in raw[-4096:]
    if ext in OFFICE:
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                infos = z.infolist()
                return (len(infos) < 3000 and sum(i.file_size for i in infos) < 100_000_000
                        and OFFICE[ext] in z.namelist() and not any(i.flag_bits & 1 for i in infos))
        except zipfile.BadZipFile:
            return False
    signatures = {
        ".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",),
        ".doc": (bytes.fromhex("d0cf11e0a1b11ae1"),), ".xls": (bytes.fromhex("d0cf11e0a1b11ae1"),),
        ".rar": (b"Rar!\x1a\x07",), ".zip": (b"PK\x03\x04", b"PK\x05\x06"),
        ".7z": (b"7z\xbc\xaf\x27\x1c",),
    }
    return ext in signatures and raw.startswith(signatures[ext])


def references(root):
    rows = []
    for receipt in json.loads((root / "receipts.json").read_text()):
        if receipt.get("status") != 200 or not receipt.get("number_present"):
            continue
        file = root / (receipt["external_id"].replace(":", "-") + ".html")
        raw = file.read_bytes()
        if hashlib.sha256(raw).hexdigest() != receipt["sha256"]:
            raise ValueError("detail hash mismatch")
        links, _ = parse_document_entries(raw, detail_url=receipt["final_url"],
                                         external_id=receipt["external_id"])
        rows.extend(links)
    return rows


def capture(root, row):
    ext = Path(row["original_filename"]).suffix.lower()
    url = row["document_url"]
    op = build_opener(ProxyHandler({}), NoRedirect(), HTTPSHandler(context=ssl.create_default_context()))
    with op.open(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=15) as res:
        raw = res.read(MAX_BYTES + 1)
        if res.status != 200 or res.geturl() != url:
            raise CaptureRejected("unexpected_source_response")
        mime = res.headers.get("Content-Type", "")
    if not raw:
        raise CaptureRejected("empty_response")
    if len(raw) > MAX_BYTES:
        raise CaptureRejected("response_size_limit")
    if mime.lower().split(";", 1)[0].strip() in {"text/html", "application/xhtml+xml"}:
        raise CaptureRejected("html_response")
    if not valid_bytes(raw, ext):
        raise CaptureRejected("invalid_signature_or_format")
    sha = hashlib.sha256(raw).hexdigest()
    name = sha + ext
    file = root / "originals" / name
    if not file.exists():
        with file.open("xb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
    if file.is_symlink() or hashlib.sha256(file.read_bytes()).hexdigest() != sha:
        raise CaptureRejected("saved_original_hash_mismatch")
    return {**row, "capture_status": "captured", "sha256": sha, "bytes": len(raw),
            "file": name, "mime": mime}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", required=True, type=Path)
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--include-archives", action="store_true")
    p.add_argument("--protocols-only", action="store_true")
    a = p.parse_args()
    if not 1 <= a.limit <= 30:
        raise ValueError("invalid batch")
    os.umask(0o077)
    root = a.root
    (root / "originals").mkdir(mode=0o700, exist_ok=True)
    manifest = root / "document-pilot-receipts.json"
    old = json.loads(manifest.read_text()) if manifest.exists() else []
    seen = {(r["external_id"], r["document_url"]) for r in old}
    refs = references(root)
    allowed = SUPPORTED if a.include_archives else SUPPORTED - {".zip", ".rar", ".7z"}
    tasks = [r for r in refs if (r["external_id"], r["document_url"]) not in seen
             and Path(r["original_filename"]).suffix.lower() in allowed
             and (not a.protocols_only or r.get("document_role") == "published_protocol")][:a.limit]
    for row in tasks:
        try:
            rc = capture(root, row)
        except (OSError, ValueError) as exc:
            rc = capture_failure(row, exc)
        old.append(rc)
        tmp = manifest.with_suffix(".partial")
        with tmp.open("w") as f:
            json.dump(old, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(manifest)
        print(row["external_id"], Path(row["original_filename"]).suffix, rc["capture_status"], rc.get("error", ""), flush=True)
        time.sleep(0.4)
    print("attempted", len(tasks), "receipts", len(old), "captured", sum(r["capture_status"] == "captured" for r in old), flush=True)


if __name__ == "__main__":
    main()
