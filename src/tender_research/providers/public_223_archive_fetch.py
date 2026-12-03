"""Bound one explicit public archive network acquisition in a child process.

No archive bytes are persisted by this module. The exact URL is passed on
stdin, not on the command line. The trusted worker caps its response before
writing stdout; the parent enforces an elapsed-time deadline including slow
headers/DNS/body. No retry or redirect. No ordinary document ingestion.
"""
from __future__ import annotations

import json
import subprocess
import sys
from types import SimpleNamespace

from src.tender_research.document_store import _read_public_223_original
from src.tender_research.providers.public_223fz_search import is_official_223_file_url
from src.tender_research.providers.ri223_rar_members import MAX_ARCHIVE_BYTES

FETCH_TIMEOUT_SECONDS = 45
MAX_REQUEST_BYTES = 4096
SIGNATURE = b"7z\xbc\xaf\x27\x1c"


def _request(url: str, max_bytes: int) -> bytes:
    if (not isinstance(url, str) or len(url) > 2048 or not is_official_223_file_url(url)
            or type(max_bytes) is not int or not 0 < max_bytes <= MAX_ARCHIVE_BYTES):
        raise ValueError("Public archive fetch identity or budget rejected")
    data = json.dumps({"url": url, "max_bytes": max_bytes}, separators=(",", ":")).encode()
    if len(data) > MAX_REQUEST_BYTES:
        raise ValueError("Public archive request exceeds bound")
    return data


def fetch_review_archive(url: str, max_bytes: int) -> bytes:
    data = _request(url, max_bytes)
    try:
        result = subprocess.run(
            [sys.executable, "-m", "src.tender_research.providers.public_223_archive_fetch"],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=FETCH_TIMEOUT_SECONDS, check=False,
        )
    except subprocess.TimeoutExpired:
        raise ValueError("Public archive fetch deadline exhausted") from None
    except OSError:
        raise ValueError("Public archive fetch worker unavailable") from None
    raw = result.stdout
    if result.returncode != 0 or not 0 < len(raw) <= max_bytes or not raw.startswith(SIGNATURE):
        raise ValueError("Public archive fetch failed or returned invalid bytes")
    return raw


def main() -> int:
    try:
        request = sys.stdin.buffer.read(MAX_REQUEST_BYTES + 1)
        if not 0 < len(request) <= MAX_REQUEST_BYTES:
            return 2
        payload = json.loads(request)
        if not isinstance(payload, dict) or set(payload) != {"url", "max_bytes"}:
            return 2
        _request(payload["url"], payload["max_bytes"])
        raw = _read_public_223_original(SimpleNamespace(file_url=payload["url"], file_name="original.7z"),
                                        payload["max_bytes"], archive_review_only=True)
        if not 0 < len(raw) <= payload["max_bytes"] or not raw.startswith(SIGNATURE):
            return 2
        sys.stdout.buffer.write(raw)
        sys.stdout.buffer.flush()
        return 0
    except Exception:  # noqa: BLE001 -- fail closed, never expose opaque URL or response
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
