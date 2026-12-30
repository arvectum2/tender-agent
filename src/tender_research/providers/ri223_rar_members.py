"""Fail-closed RAR5/RAR4 member streaming for source-bound public RI223 attachments.

External libarchive bsdtar performs decompression in a subprocess; archive contents
are never extracted into their own filesystem paths or executed. The individual
accepted document bytes are bounded before persistence / Data Platform processing.
"""
from __future__ import annotations

import os
import re
import select
import shutil
import subprocess
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

ALLOWED_MEMBER_EXTENSIONS = frozenset({".pdf", ".doc", ".docx", ".xlsx", ".xls", ".txt", ".csv", ".xml"})
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_MEMBER_BYTES = 24 * 1024 * 1024
MAX_TOTAL_BYTES = 120 * 1024 * 1024
MAX_ENTRIES = 128
MAX_EXPANSION_RATIO = 200
LIST_TIMEOUT_SECONDS = 20
MEMBER_TIMEOUT_SECONDS = 25
INSPECTION_TIMEOUT_SECONDS = 90


class Ri223RarError(ValueError):
    """RAR cannot be safely and fully projected to ordinary documents."""


@dataclass(frozen=True)
class Ri223RarMember:
    path: str
    filename: str
    content: bytes


def is_ri223_rar_document(document) -> bool:
    meta = getattr(document, "raw_meta", None)
    evidence = meta.get("evidence") if isinstance(meta, dict) else None
    return (
        str(getattr(document, "file_name", "")).lower().endswith(".rar")
        and isinstance(meta, dict) and meta.get("source_regime") == "223fz"
        and isinstance(evidence, dict)
        and evidence.get("regime") == "223fz"
        and evidence.get("source") == "RI223_getDocsIP"
        and bool(re.fullmatch(r"[a-f0-9]{64}", str(evidence.get("archive_sha256", ""))))
        and bool(re.fullmatch(r"[a-f0-9]{64}", str(evidence.get("xml_sha256", ""))))
    )


def _safe_member_path(value: str) -> PurePosixPath:
    if not value or value.startswith("-") or len(value) > 1024 or any(ord(c) < 32 for c in value) or any(c in value for c in ":*?[]\ufffd"):
        raise Ri223RarError("RAR contains invalid member name")
    if "\\" in value or "//" in value or "/./" in value or value.startswith("./") or re.match(r"^[A-Za-z]:", value):
        raise Ri223RarError("RAR contains unsafe Windows member path")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
        raise Ri223RarError("RAR member path escapes archive root")
    if len(path.parts) > 8:
        raise Ri223RarError("RAR nesting exceeds depth limit")
    return path


def _bounded_stdout(args: list[str], limit: int, timeout: float) -> bytes:
    """Cap stdout during reads, not after subprocess termination."""
    if timeout <= 0:
        raise Ri223RarError("Archive inspection deadline exhausted")
    deadline = time.monotonic() + timeout
    try:
        proc = subprocess.Popen(
            args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, close_fds=True,
            env={**os.environ, "LC_ALL": "C.UTF-8"},
        )
    except OSError as exc:
        raise Ri223RarError("Archive streaming backend unavailable") from exc
    assert proc.stdout is not None
    data = bytearray()
    try:
        while True:
            wait = deadline - time.monotonic()
            if wait <= 0 or not select.select([proc.stdout], [], [], wait)[0]:
                raise Ri223RarError("Archive streaming timed out")
            chunk = os.read(proc.stdout.fileno(), min(65536, limit - len(data) + 1))
            if not chunk:
                break
            data.extend(chunk)
            if len(data) > limit:
                raise Ri223RarError("Archive stdout exceeds safety limit")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise Ri223RarError("Archive inspection deadline exhausted")
        if proc.wait(timeout=remaining) != 0:
            raise Ri223RarError("Archive streaming failed")
        return bytes(data)
    except (OSError, subprocess.SubprocessError) as exc:
        raise Ri223RarError("Archive streaming failed or timed out") from exc
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        proc.stdout.close()


def _remaining(deadline: float, cap: float) -> float:
    remaining = min(cap, deadline - time.monotonic())
    if remaining <= 0:
        raise Ri223RarError("Archive inspection deadline exhausted")
    return remaining


def _run_listing(args: list[str], deadline: float) -> list[str]:
    try:
        return _bounded_stdout(args, 256000, _remaining(deadline, LIST_TIMEOUT_SECONDS)).decode("utf-8").splitlines()
    except UnicodeError as exc:
        raise Ri223RarError("Archive listing encoding invalid") from exc


def _stream_member(archive: Path, name: str, expected_bytes: int, deadline: float) -> bytes:
    data = _bounded_stdout(["bsdtar", "-xOf", str(archive), "--", name],
                           min(MAX_MEMBER_BYTES, expected_bytes), _remaining(deadline, MEMBER_TIMEOUT_SECONDS))
    if len(data) != expected_bytes:
        raise Ri223RarError("Archive member size mismatch")
    return data


def extract_ri223_rar_members(archive: Path) -> tuple[Ri223RarMember, ...]:
    """Read supported regular members or refuse the entire archive.

    Requires libarchive's bsdtar executable. There is intentionally no fallback
    to blind shell extraction, sandbox mutation or optimistic partial success.
    """
    return _extract_bounded_members(archive, archive_type="rar")


def inspect_public_223_7z_members(archive: Path) -> tuple[Ri223RarMember, ...]:
    """Review-only member bytes; does not attest notice revision or register children."""
    return _extract_bounded_members(archive, archive_type="7z")


def _extract_bounded_members(archive: Path, *, archive_type: str) -> tuple[Ri223RarMember, ...]:
    deadline = time.monotonic() + INSPECTION_TIMEOUT_SECONDS
    archive = Path(archive)
    if archive.is_symlink():
        raise Ri223RarError("Archive symlink rejected")
    archive = archive.resolve()
    if not archive.is_file() or archive.stat().st_size > MAX_ARCHIVE_BYTES:
        raise Ri223RarError("RAR missing or exceeds compressed size budget")
    with archive.open("rb") as reader:
        signature = reader.read(8)
    signatures = (b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00") if archive_type == "rar" else (b"7z\xbc\xaf\x27\x1c",)
    if not signature.startswith(signatures):
        raise Ri223RarError("Invalid archive signature")
    if not shutil.which("bsdtar"):
        raise Ri223RarError("libarchive bsdtar unavailable; manual review required")
    names = _run_listing(["bsdtar", "-tf", str(archive)], deadline)
    verbose = _run_listing(["bsdtar", "-tvf", str(archive)], deadline)
    if len(names) != len(verbose) or len(names) > MAX_ENTRIES or not names:
        raise Ri223RarError("RAR member count or listing mismatch")

    accepted: list[tuple[str, int]] = []
    seen: set[str] = set()
    expanded_total = 0
    for path_string, metadata in zip(names, verbose, strict=True):
        parsed = _safe_member_path(path_string.rstrip("/"))
        key = unicodedata.normalize("NFC", str(parsed)).casefold()
        if key in seen:
            raise Ri223RarError("Duplicate archive member path")
        seen.add(key)
        mode = metadata[:1]
        # Be conservative about verbose link markers even if the backend
        # reports a regular-file mode. Verify both listings refer to the
        # same literal path before reading any member.
        if " link to " in metadata or " -> " in metadata:
            raise Ri223RarError("RAR special files/links are forbidden")
        tokens = metadata.split(maxsplit=8)
        if len(tokens) != 9 or not tokens[4].isdigit():
            raise Ri223RarError("Cannot validate declared RAR member size")
        listed_name = tokens[8]
        if (listed_name.rstrip("/") != path_string.rstrip("/") if mode == "d"
                else listed_name != path_string):
            raise Ri223RarError("RAR member listing identity mismatch")
        if mode == "d":
            continue
        if mode != "-":
            raise Ri223RarError("RAR special files/links are forbidden")
        size = int(tokens[4])
        expanded_total += size
        if size <= 0 or size > MAX_MEMBER_BYTES or expanded_total > MAX_TOTAL_BYTES:
            raise Ri223RarError("RAR decompressed size limit exceeded")
        if parsed.suffix.lower() not in ALLOWED_MEMBER_EXTENSIONS:
            raise Ri223RarError("RAR has unsupported inner document format")
        accepted.append((path_string, size))

    if expanded_total > max(1, archive.stat().st_size) * MAX_EXPANSION_RATIO:
        raise Ri223RarError("RAR compression ratio exceeds safety limit")
    if not accepted:
        raise Ri223RarError("RAR contains no supported regular documents")

    members = []
    for name, size in accepted:
        _remaining(deadline, MEMBER_TIMEOUT_SECONDS)
        members.append(Ri223RarMember(path=name, filename=PurePosixPath(name).name,
                                    content=_stream_member(archive, name, size, deadline)))
    _remaining(deadline, MEMBER_TIMEOUT_SECONDS)
    return tuple(members)
