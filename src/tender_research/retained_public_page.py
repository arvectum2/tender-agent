"""Immutable bounded EIS HTML evidence; no new revision authority."""
from __future__ import annotations

import hashlib
import os
import stat
import tempfile
from pathlib import Path

from sqlalchemy import select

from src.tender_research.models import ProcurementRawArtifact

MAX_PAGE_BYTES = 8 * 1024**2
SOURCE = "external_public_223fz"
PUBLIC_44_SOURCE = "external_public_44fz"
PAGE_TYPES = {"public_detail_common_info", "public_detail_documents"}


def _verify(path: Path, data: bytes, directory: Path) -> None:
    if not path.is_absolute() or path.parent != directory or path.resolve() != path:
        raise ValueError("Untrusted retained public page path")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                or before.st_uid != os.getuid() or before.st_mode & 0o022
                or before.st_size != len(data) or stream.read(len(data) + 1) != data):
            raise ValueError("Retained public page evidence changed")
        after = os.fstat(stream.fileno())
        if (before.st_ino, before.st_dev, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                after.st_ino, after.st_dev, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise ValueError("Retained public page changed during verification")


def public_page_name(artifact_type: str, digest: str) -> str:
    return f"{artifact_type}-{digest}.html"


def store_public_223_page(repo, root: Path, directory: Path, *, tender_id: str,
                          artifact_type: str, data: bytes, raw_meta: dict):
    return store_public_page(repo, root, directory, tender_id=tender_id,
                             artifact_type=artifact_type, data=data, raw_meta=raw_meta,
                             source=SOURCE)


def store_public_page(repo, root: Path, directory: Path, *, tender_id: str,
                      artifact_type: str, data: bytes, raw_meta: dict, source: str):
    if (not 0 < len(data) <= MAX_PAGE_BYTES or not directory.is_relative_to(root)
            or artifact_type not in PAGE_TYPES or source not in {SOURCE, PUBLIC_44_SOURCE}):
        raise ValueError("Public page evidence scope or byte bound")
    # Boundary checks do not eliminate races with privileged ancestor replacement.
    root.mkdir(parents=True, exist_ok=True)
    current = root
    for part in directory.relative_to(root).parts:
        current = current / part
        current.mkdir(exist_ok=True)
        if current.is_symlink() or current.resolve() != current or not current.is_dir():
            raise ValueError("Public page evidence directory unsafe")
    digest = hashlib.sha256(data).hexdigest()
    path = directory / public_page_name(artifact_type, digest)
    legacy = directory / (artifact_type + ".html")

    def verify_artifact(existing):
        if (existing.tender_id != tender_id or existing.artifact_type != artifact_type
                or existing.source != source or existing.raw_meta != raw_meta
                or existing.size_bytes != len(data) or existing.content_type != "text/html"):
            # Global SHA uniqueness is inherited. Never silently alias scopes.
            raise ValueError("Public page provenance conflict")
        retained = Path(existing.local_path)
        if retained != path and not (source == PUBLIC_44_SOURCE and retained == legacy):
            raise ValueError("Public page path is not bound to evidence")
        _verify(retained, data, directory)
        return existing

    existing = repo._session.scalars(select(ProcurementRawArtifact).where(
        ProcurementRawArtifact.sha256 == digest,
    )).one_or_none()
    if existing is not None:
        return verify_artifact(existing)
    if not path.exists() and not path.is_symlink():
        with tempfile.NamedTemporaryFile(dir=directory, prefix=".public-page-", delete=False) as stream:
            stage = Path(stream.name)
            try:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            except BaseException:
                stage.unlink(missing_ok=True)
                raise
        try:
            try:
                os.link(stage, path)
            except FileExistsError:
                pass
        finally:
            stage.unlink(missing_ok=True)
    _verify(path, data, directory)
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    artifact = repo.upsert_artifact({"tender_id": tender_id, "artifact_type": artifact_type,
        "source": source, "local_path": str(path), "sha256": digest, "size_bytes": len(data),
        "content_type": "text/html", "raw_meta": raw_meta})
    return verify_artifact(artifact)
