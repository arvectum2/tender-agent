"""Default-off, exact RI223 notice RAR observation (no network or persistence).

Receives bytes from a separately source-admitted, bounded direct transport.
It does not confer source permission, legal status or indexing authority.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath
from threading import Lock

from src.modules.daily_tender_run.soap_discovery.archive_document_inventory import (
    HEX,
    HOST223,
    inventory_from_notice,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import (
    parse_xml,
    project_tree,
)
from src.tender_research.eis_access import attachment_reason
from src.tender_research.providers.ri223_rar_members import (
    Ri223RarError,
    Ri223RarMember,
    extract_ri223_rar_members,
)

MAX_ORIGINAL_BYTES = 8_000_000
RAR_SIGNATURES = (b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00")


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _canonical(body):
    return json.dumps(
        body, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")


def _pin(value):
    return type(value) is str and HEX.fullmatch(value) is not None


def _instant(value):
    return type(value) is datetime and value.utcoffset() is not None


@dataclass(frozen=True, slots=True)
class RarObservation:
    original: bytes = field(repr=False)
    members: tuple[Ri223RarMember, ...] = field(repr=False)
    receipt: bytes
    receipt_sha256: str


@dataclass(frozen=True, slots=True)
class PreparedRarCapture:
    registry: str
    edition: int
    notice_sha256: str
    source_archive_sha256: str
    source_chain_sha256: str
    source_observed_at: datetime
    published_utc: datetime | None
    source_id: str
    filename: str
    request_url: str = field(repr=False)
    maximum_bytes: int
    plan_sha256: str
    attempted: bool = field(default=False, init=False, compare=False)
    _claim_lock: Lock = field(
        default_factory=Lock, init=False, repr=False, compare=False
    )
    result: RarObservation | None = field(
        default=None, init=False, repr=False, compare=False
    )

    def observe_verified_direct(
        self,
        *,
        independently_admitted_plan_sha256,
        final_url,
        status,
        content_type,
        content,
        direct,
        redirected,
        observed_at,
        trusted_now,
    ) -> RarObservation:
        """Validate one response, reuse existing safe extractor once.

        Caller must establish real source permission and transport metadata;
        these typed arguments are bindings, not authentication substitutes.
        A failed attempt is not reusable through this receiver.
        """
        # Reserve the one-shot before inspection. Concurrent callbacks
        # must not both see an unused receiver; a failed reservation is
        # never reset. No long-running work is done under this lock.
        with self._claim_lock:
            if self.attempted or independently_admitted_plan_sha256 != self.plan_sha256:
                raise ValueError("RAR receiver repeated or plan unadmitted")
            object.__setattr__(self, "attempted", True)
        if (
            type(status) is not int
            or status != 200
            or direct is not True
            or redirected is not False
            or final_url != self.request_url
            or type(content_type) is not str
            or len(content_type) > 256
            or type(content) is not bytes
            or not 0 < len(content) <= self.maximum_bytes
            or not content.startswith(RAR_SIGNATURES)
            or len(content) <= max(map(len, RAR_SIGNATURES))
            or attachment_reason(content, content_type, file_name=self.filename)
            is not None
            or not _instant(observed_at)
            or not _instant(trusted_now)
            or not self.source_observed_at <= observed_at <= trusted_now
            or (self.published_utc is not None and observed_at < self.published_utc)
        ):
            raise ValueError(
                "RAR response identity, chronology, format or bound rejected"
            )
        original_sha = _sha(content)
        members = ()
        member_status = "NEEDS_REVIEW"
        with tempfile.TemporaryDirectory(prefix="ta-ri223-rar-observation-") as root:
            archive = Path(root) / "original.rar"
            # Private isolated file; never write archive member paths.
            with archive.open("xb") as f:
                f.write(content)
            try:
                members = extract_ri223_rar_members(archive)
                member_status = "ALL_SUPPORTED_MEMBERS_STREAMED"
            except Ri223RarError:
                # Preserve exact original but never claim complete members.
                members = ()
            if _sha(archive.read_bytes()) != original_sha:
                raise ValueError("RAR source changed during inspection")
        receipt = {
            "schema": "ta.ri223-rar-observation/1",
            "registry": self.registry,
            "edition": self.edition,
            "notice_sha256": self.notice_sha256,
            "source_archive_sha256": self.source_archive_sha256,
            "source_chain_sha256": self.source_chain_sha256,
            "source_observed_at": self.source_observed_at.isoformat(),
            "published_utc": self.published_utc.isoformat()
            if self.published_utc
            else None,
            "plan_sha256": self.plan_sha256,
            "source_id": self.source_id,
            "filename": self.filename,
            "url_sha256": _sha(self.request_url.encode()),
            "status": status,
            "observed_at": observed_at.isoformat(),
            "direct_no_redirect": True,
            "original_sha256": original_sha,
            "original_bytes": len(content),
            "member_status": member_status,
            "members": [
                {
                    "path_sha256": _sha(m.path.encode()),
                    "content_sha256": _sha(m.content),
                    "size_bytes": len(m.content),
                }
                for m in members
            ],
            "current_live_verified": False,
            "full_extraction_verified": False,
            "index_authorized": False,
            "registration_authorized": False,
        }
        raw = _canonical(receipt)
        result = RarObservation(content, members, raw, _sha(raw))
        object.__setattr__(self, "result", result)
        return result


def prepare_rar_capture(
    notice_bytes,
    *,
    registry,
    edition,
    notice_sha256,
    source_archive_sha256,
    source_chain_sha256,
    source_observed_at,
    source_id,
    maximum_bytes,
    enabled=False,
) -> PreparedRarCapture | None:
    """Bind one RAR ref to exact independently held RI223 notice metadata."""
    if enabled is not True:
        return None
    if (
        not _pin(source_archive_sha256)
        or not _pin(source_chain_sha256)
        or not _instant(source_observed_at)
        or type(source_id) is not str
        or type(maximum_bytes) is not int
        or not 0 < maximum_bytes <= MAX_ORIGINAL_BYTES
    ):
        raise ValueError("invalid held RAR capture scope")
    inv = inventory_from_notice(
        notice_bytes,
        held_notice_sha256=notice_sha256,
        law="223fz",
        registry=registry,
        edition=edition,
        document_type="purchaseNotice",
    )
    notice = project_tree(
        parse_xml(notice_bytes),
        notice_sha256,
        "223fz",
        source_archive_sha256,
        "notice.xml",
        "purchaseNotice",
    )
    if notice.published_utc is not None and notice.published_utc > source_observed_at:
        raise ValueError("RAR notice source observation predates publication")
    refs = [ref for ref in inv.refs or () if ref.source_id == source_id]
    url = HOST223 + source_id
    if (
        len(refs) != 1
        or PurePosixPath(refs[0].name).suffix.lower() != ".rar"
        or refs[0].url_sha256 != _sha(url.encode())
    ):
        raise ValueError("RAR reference is not uniquely bound to exact notice")
    body = {
        "registry": registry,
        "edition": edition,
        "notice_sha256": notice_sha256,
        "source_archive_sha256": source_archive_sha256,
        "source_chain_sha256": source_chain_sha256,
        "source_observed_at": source_observed_at.isoformat(),
        "published_utc": notice.published_utc.isoformat()
        if notice.published_utc
        else None,
        "source_id": source_id,
        "filename": refs[0].name,
        "url_sha256": refs[0].url_sha256,
        "maximum_bytes": maximum_bytes,
    }
    return PreparedRarCapture(
        registry,
        edition,
        notice_sha256,
        source_archive_sha256,
        source_chain_sha256,
        source_observed_at,
        notice.published_utc,
        source_id,
        refs[0].name,
        url,
        maximum_bytes,
        _sha(_canonical(body)),
    )
