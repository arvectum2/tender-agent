"""Explicit review-only nested archive projection. No disk unpacking or live writes."""
from __future__ import annotations

import stat
import subprocess
import tempfile
import time
import unicodedata
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from scripts.research import nested_external_members as external
from scripts.research import technical_document_evidence as base

MAX_DEPTH = 2
MAX_ENTRIES = 128
MAX_EXPANDED = 32 * 1024**2
MAX_MEMBER = 8 * 1024**2
MAX_RATIO = 200


def extract(path: Path, expected_sha: str) -> dict:
    # Preserve baseline for non-ZIP originals. Nested handling is explicit.
    if path.suffix.lower() != '.zip':
        return base.extract(path, expected_sha)
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= 25 * 1024**2:
        raise ValueError('original bounds')
    with path.open('rb') as stream:
        raw = stream.read(25 * 1024**2 + 1)
    if len(raw) > 25 * 1024**2 or base.digest(raw) != expected_sha:
        raise ValueError('original SHA mismatch')
    parts, review = [], []
    entries = expanded = 0

    deadline = time.monotonic() + 30
    containers = {'.zip', '.rar', '.7z'}

    def reserve(count, declared, compressed, depth):
        nonlocal entries, expanded
        if (time.monotonic() >= deadline or depth > MAX_DEPTH
                or entries + count > MAX_ENTRIES or expanded + declared > MAX_EXPANDED
                or declared > compressed * MAX_RATIO):
            raise ValueError('nested archive cumulative budget')
        entries += count
        expanded += declared

    def member(name, size, chain, depth, read):
        suffix = Path(name).suffix.lower()
        location = [*chain, {'name': name}]
        if not 0 < size <= MAX_MEMBER or suffix not in base.DOCUMENTS | containers:
            review.append({'member_chain': location, 'reason': 'unsupported or oversized member'})
            return
        try:
            if time.monotonic() >= deadline:
                raise ValueError('nested archive deadline')
            data = read()
            if len(data) != size:
                raise ValueError('member size mismatch')
            sha = base.digest(data)
            location[-1]['sha256'] = sha
            if suffix in containers:
                before = (len(parts), len(review))
                visit(data, location, depth+1, suffix)
                if before == (len(parts), len(review)):
                    raise ValueError('empty nested archive')
            else:
                count = len(parts)
                for part, text in base.document_parts(data, suffix):
                    if not text.strip():
                        raise ValueError('empty text part')
                    parts.append({'member_chain': location, 'member_sha256': sha,
                                  'part': part, 'text_sha256': base.digest(text.encode()),
                                  'chars': len(text), 'matches': base.matches(text)})
                if len(parts) == count:
                    raise ValueError('no text parts')
        except (ValueError, KeyError, OSError, RuntimeError, NotImplementedError,
                subprocess.SubprocessError, ET.ParseError, zipfile.BadZipFile) as exc:
            review.append({'member_chain': location, 'reason': type(exc).__name__,
                           'detail': str(exc)[:130]})

    def visit(data, chain, depth, extension):
        if depth > MAX_DEPTH or time.monotonic() >= deadline:
            raise ValueError('nested archive depth or deadline')
        if extension != '.zip':
            with tempfile.TemporaryDirectory(prefix='ta-nested-review-') as tmp:
                path = Path(tmp) / ('container' + extension)
                path.write_bytes(data)
                rows = external.inventory(path, data, extension, deadline=deadline)
                reserve(len(rows), sum(size for _, size, _ in rows), len(data), depth)
                for name, size, directory in rows:
                    if not directory:
                        member(name, size, chain, depth,
                               lambda name=name, size=size: external.read_member(path, name, size, deadline=deadline))
                if base.digest(path.read_bytes()) != base.digest(data):
                    raise ValueError('nested container changed')
            return
        with base.safe_zip(data) as z:
            infos = z.infolist()
            reserve(len(infos), sum(i.file_size for i in infos), len(data), depth)
            seen = set()
            for info in infos:
                name = info.filename
                key = unicodedata.normalize('NFC', name.rstrip('/')).casefold()
                kind = stat.S_IFMT(info.external_attr >> 16)
                if (not base.safe_archive_name(name) or key in seen or '\ufffd' in name
                        or kind not in (0, stat.S_IFDIR if info.is_dir() else stat.S_IFREG)):
                    raise ValueError('unsafe or duplicate ZIP member')
                seen.add(key)
            for info in infos:
                if not info.is_dir():
                    member(info.filename, info.file_size, chain, depth, lambda info=info: z.read(info))
    visit(raw, [], 0, '.zip')
    return {'schema': 'technical_nested_review_v1', 'source_sha256': expected_sha,
            'verification': 'LEXICAL_HITS_NOT_CONFIRMED_SCOPE_OR_AWARD',
            'parts': parts, 'review': review, 'entry_count': entries, 'expanded_bytes': expanded,
            'status': 'partial_review' if review else ('extracted' if parts else 'empty')}
