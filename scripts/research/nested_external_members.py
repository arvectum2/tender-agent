"""Strict metadata and bounded stream for nested RAR/7z review containers."""
from __future__ import annotations

import re
import time
import unicodedata
from pathlib import Path

from scripts.research import technical_document_evidence as base

TOOL = '/usr/bin/bsdtar'
SIGNATURES = {'.rar': (b'Rar!\x1a\x07\x00', b'Rar!\x1a\x07\x01\x00'),
              '.7z': (b'7z\xbc\xaf\x27\x1c',)}
# Exact name binding is important: reject alternate layouts, symlink/hardlink
# suffixes and ambiguous escaping rather than guessing which entry is meant.
VERBOSE = re.compile(r'([d-][rwxstST-]{9})\s+\d+\s+\S+\s+\S+\s+(\d+)\s+[A-Za-z]{3}\s+\d{1,2}\s+(?:\d{2}:\d{2}|\d{4})\s+(.+)')


def stream(path: Path, args: list[str], cap: int, deadline: float) -> bytes:
    remaining=deadline-time.monotonic()
    if remaining<=0:
        raise ValueError('nested archive deadline')
    return base.archive_stream([TOOL,*args,str(path)],cap,timeout=min(remaining,10))


def inventory(path: Path, raw: bytes, extension: str, *, deadline: float) -> list[tuple[str,int,bool]]:
    if not raw.startswith(SIGNATURES[extension]):
        raise ValueError('nested archive signature mismatch')
    names=stream(path,['-tf'],256000,deadline).decode('utf8').splitlines()
    verbose=stream(path,['-tvf'],512000,deadline).decode('utf8').splitlines()
    if not names or len(names)!=len(verbose) or len(names)>128:
        raise ValueError('nested archive listing mismatch')
    result=[];seen=set()
    for name,line in zip(names,verbose,strict=True):
        key=unicodedata.normalize('NFC',name.rstrip('/')).casefold()
        match=VERBOSE.fullmatch(line)
        if (not base.safe_archive_name(name) or '\ufffd' in name or key in seen
                or not match or match.group(3)!=name):
            raise ValueError('unsafe, duplicate or unbound nested member')
        seen.add(key)
        directory=match.group(1).startswith('d')
        size=int(match.group(2))
        if directory and size!=0:
            raise ValueError('invalid directory size')
        if not directory and name.endswith('/'):
            raise ValueError('invalid file name')
        result.append((name,size,directory))
    return result


def read_member(path: Path, name: str, size: int, *, deadline: float) -> bytes:
    remaining=deadline-time.monotonic()
    if remaining<=0:
        raise ValueError('nested archive deadline')
    data=base.archive_stream([TOOL,'-xOf',str(path),'--',name],size,timeout=min(remaining,10))
    if len(data)!=size:
        raise ValueError('nested member size mismatch')
    return data
