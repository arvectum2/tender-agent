"""Explicit review-only nested ZIP projection. No disk unpacking or live writes."""
from __future__ import annotations

import stat
import subprocess
import unicodedata
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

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

    def visit(data, chain, depth):
        nonlocal entries, expanded
        with base.safe_zip(data) as z:
            infos = z.infolist()
            declared = sum(i.file_size for i in infos)
            if (depth > MAX_DEPTH or entries + len(infos) > MAX_ENTRIES
                    or expanded + declared > MAX_EXPANDED or declared > len(data)*MAX_RATIO):
                raise ValueError('nested ZIP cumulative budget')
            entries += len(infos)
            expanded += declared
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
                if info.is_dir():
                    continue
                suffix = Path(info.filename).suffix.lower()
                location = [*chain, {'name': info.filename}]
                if not 0 < info.file_size <= MAX_MEMBER or suffix not in base.DOCUMENTS | {'.zip'}:
                    review.append({'member_chain': location, 'reason': 'unsupported or oversized member'})
                    continue
                try:
                    member = z.read(info)
                    if len(member) != info.file_size:
                        raise ValueError('member size mismatch')
                    sha = base.digest(member)
                    location[-1]['sha256'] = sha
                    if suffix == '.zip':
                        before = (len(parts), len(review))
                        visit(member, location, depth+1)
                        if before == (len(parts), len(review)):
                            raise ValueError('empty nested ZIP')
                    else:
                        count = len(parts)
                        for part, text in base.document_parts(member, suffix):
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
    visit(raw, [], 0)
    return {'schema': 'technical_nested_review_v1', 'source_sha256': expected_sha,
            'verification': 'LEXICAL_HITS_NOT_CONFIRMED_SCOPE_OR_AWARD',
            'parts': parts, 'review': review, 'entry_count': entries, 'expanded_bytes': expanded,
            'status': 'partial_review' if review else ('extracted' if parts else 'empty')}
