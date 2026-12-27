"""Neutral source-scoped identity/revision and original/derivative binding.

Pure evidence shape only; no provider access, authenticity check, merge, bidding
or runtime mutation. Existing source catalog namespaces remain authoritative
for this structural contract, not proof of provider admission.
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from urllib.parse import parse_qsl, unquote, urlsplit

from scripts.research.source_catalog import SourceIdentity

_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,95}\Z")
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_ISO_CLOCK = re.compile(
    r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:\d{2})?)?\Z"
)


def _opaque(value: str, field: str, maximum: int = 256) -> None:
    if (
        type(value) is not str
        or not value
        or value != value.strip()
        or any(unicodedata.category(c).startswith("C") for c in value)
    ):
        raise ValueError(f"invalid {field}")
    if len(value.encode("utf-8")) > maximum:
        raise ValueError(f"{field} over limit")


def _sha(value: str, field: str) -> None:
    if type(value) is not str or not _SHA.fullmatch(value):
        raise ValueError(f"invalid {field} digest")


class LotKind(StrEnum):
    NOTICE_ONLY = "NOTICE_ONLY"
    EXPLICIT_LOT = "EXPLICIT_LOT"
    UNCONFIRMED = "UNCONFIRMED"


@dataclass(frozen=True, slots=True)
class NoticeIdentity:
    """Never collapse cross-source IDs or an unknown lot into a notice-level key."""

    authority_id: str
    source_identity: SourceIdentity
    lot_kind: LotKind
    lot_id: str | None = None

    def __post_init__(self):
        if type(self.authority_id) is not str or not _ID.fullmatch(self.authority_id):
            raise ValueError("invalid authority identity")
        if type(self.source_identity) is not SourceIdentity:
            raise ValueError("invalid source identity")
        _opaque(self.source_identity.external_id, "notice identity")
        if not isinstance(self.lot_kind, LotKind):
            raise TypeError("invalid lot kind")
        if self.lot_kind is LotKind.EXPLICIT_LOT:
            _opaque(self.lot_id, "lot identity")
        elif self.lot_id is not None:
            raise ValueError("unexpected lot identity")

    @property
    def dedup_key(self) -> tuple[str, str, str, str, str, str | None] | None:
        if self.lot_kind is LotKind.UNCONFIRMED:
            return None
        return (
            self.authority_id,
            *self.source_identity.key,
            self.lot_kind.value,
            self.lot_id,
        )


class ClockStatus(StrEnum):
    ABSENT = "ABSENT"
    INVALID = "INVALID"
    NAIVE_UNCONFIRMED = "NAIVE_UNCONFIRMED"
    OFFSET_UNCONFIRMED = "OFFSET_UNCONFIRMED"
    EXPLICIT_OFFSET = "EXPLICIT_OFFSET"


@dataclass(frozen=True, slots=True)
class SourceClock:
    raw: str | None
    status: ClockStatus
    utc: datetime | None

    def __post_init__(self):
        if not isinstance(self.status, ClockStatus):
            raise TypeError("invalid clock status")
        state, value = _clock_value(self.raw)
        if self.status is not state or self.utc != value:
            raise ValueError("raw clock/UTC mismatch")
        if self.utc is not None and self.utc.utcoffset() != timedelta(0):
            raise ValueError("derived clock must be UTC")


def _clock_value(raw: str | None) -> tuple[ClockStatus, datetime | None]:
    if raw is None:
        return ClockStatus.ABSENT, None
    _opaque(raw, "source clock", 128)
    # Strict scalar, no inferred region/buyer timezone, calendar date only
    # remains unconfirmed. Preserve the original spelling in SourceClock.
    if not _ISO_CLOCK.fullmatch(raw):
        return ClockStatus.INVALID, None
    # RFC3339 negative zero denotes an unknown local offset, not UTC proof.
    offset = re.search(r"([+-])(\d{2}):(\d{2})$", raw)
    if offset and (int(offset[2]) > 23 or int(offset[3]) > 59):
        return ClockStatus.INVALID, None
    try:
        parsed = datetime.fromisoformat(raw)
        if offset and offset[1] == "-" and offset.groups()[1:] == ("00", "00"):
            return ClockStatus.OFFSET_UNCONFIRMED, None
        if parsed.utcoffset() is None:
            return ClockStatus.NAIVE_UNCONFIRMED, None
        return ClockStatus.EXPLICIT_OFFSET, parsed.astimezone(UTC)
    except (ValueError, OverflowError):
        return ClockStatus.INVALID, None


def source_clock(raw: str | None) -> SourceClock:
    status, value = _clock_value(raw)
    return SourceClock(raw, status, value)


@dataclass(frozen=True, slots=True)
class RevisionEvidence:
    identity: NoticeIdentity
    original_sha256: str
    native_revision_id: str | None = None
    source_order: int | None = None
    ordering_policy_sha256: str | None = None

    def __post_init__(self):
        if type(self.identity) is not NoticeIdentity:
            raise ValueError("invalid notice identity")
        _sha(self.original_sha256, "original")
        if self.native_revision_id is not None:
            _opaque(self.native_revision_id, "native revision")
        if self.source_order is None:
            if self.ordering_policy_sha256 is not None:
                raise ValueError("unbound order policy")
        elif type(self.source_order) is not int or self.source_order < 0:
            raise ValueError("invalid source order")
        else:
            _sha(self.ordering_policy_sha256, "documented ordering policy")


class RevisionRelation(StrEnum):
    SAME_BYTES = "SAME_BYTES"
    CONFLICT = "CONFLICT"
    OLDER = "OLDER"
    NEWER = "NEWER"
    INCOMPARABLE = "INCOMPARABLE"


def compare_revisions(a: RevisionEvidence, b: RevisionEvidence) -> RevisionRelation:
    """Compare recorded order, not authenticated revision authority."""
    if type(a) is not RevisionEvidence or type(b) is not RevisionEvidence:
        raise ValueError("invalid revision evidence")
    if a.identity.dedup_key is None or a.identity.dedup_key != b.identity.dedup_key:
        return RevisionRelation.INCOMPARABLE
    if a.original_sha256 == b.original_sha256:
        if (
            a.native_revision_id is not None
            and b.native_revision_id is not None
            and a.native_revision_id != b.native_revision_id
        ):
            return RevisionRelation.CONFLICT
        if (
            a.source_order is not None
            and b.source_order is not None
            and a.ordering_policy_sha256 == b.ordering_policy_sha256
            and a.source_order != b.source_order
        ):
            return RevisionRelation.CONFLICT
        return RevisionRelation.SAME_BYTES
    if (
        a.native_revision_id is not None
        and a.native_revision_id == b.native_revision_id
    ):
        return RevisionRelation.CONFLICT
    if (
        a.source_order is None
        or b.source_order is None
        or a.ordering_policy_sha256 != b.ordering_policy_sha256
    ):
        return RevisionRelation.INCOMPARABLE
    if a.source_order == b.source_order:
        return RevisionRelation.CONFLICT
    return (
        RevisionRelation.OLDER
        if a.source_order < b.source_order
        else RevisionRelation.NEWER
    )


class OriginalDisposition(StrEnum):
    ACQUIRED = "ACQUIRED"
    PENDING = "PENDING"
    MISSING = "MISSING"
    RESTRICTED = "RESTRICTED"
    EXPIRED_LINK = "EXPIRED_LINK"
    LIMIT = "LIMIT"
    UNKNOWN = "UNKNOWN"
    FAILED = "FAILED"
    QUARANTINE = "QUARANTINE"


@dataclass(frozen=True, slots=True)
class DocumentBinding:
    """One advertised document ID bound to the exact source revision.

    A fixture cannot certify inventory completeness, AV or authority.
    """

    revision: RevisionEvidence
    document_id: str
    disposition: OriginalDisposition
    original_sha256: str | None = None
    derived_sha256: str | None = None
    captured_sha256: str | None = None

    def __post_init__(self):
        if type(self.revision) is not RevisionEvidence:
            raise ValueError("invalid document revision binding")
        _opaque(self.document_id, "document identity")
        if not isinstance(self.disposition, OriginalDisposition):
            raise TypeError("invalid document disposition")
        if self.captured_sha256 is not None:
            _sha(self.captured_sha256, "captured but not necessarily admitted bytes")
        if self.disposition is OriginalDisposition.ACQUIRED:
            _sha(self.original_sha256, "document original")
            if (
                self.captured_sha256 is not None
                and self.captured_sha256 != self.original_sha256
            ):
                raise ValueError("captured/original hash mismatch")
            if self.derived_sha256 is not None:
                _sha(self.derived_sha256, "document derivative")
        elif self.original_sha256 is not None or self.derived_sha256 is not None:
            raise ValueError("non-acquired document cannot claim accepted bytes")


@dataclass(frozen=True, slots=True)
class PositionEvidence:
    """Bind an extracted position to original AND derivative, never invent cells."""

    document: DocumentBinding
    position_locator: str
    original_sha256: str
    derived_sha256: str

    def __post_init__(self):
        if type(self.document) is not DocumentBinding:
            raise ValueError("invalid document binding")
        if self.document.disposition is not OriginalDisposition.ACQUIRED:
            raise ValueError("no acquired document evidence")
        _opaque(self.position_locator, "position locator", 512)
        _sha(self.original_sha256, "position original")
        _sha(self.derived_sha256, "position derivative")
        if (
            self.original_sha256 != self.document.original_sha256
            or self.derived_sha256 != self.document.derived_sha256
        ):
            raise ValueError("position hash binding mismatch")


@dataclass(frozen=True, slots=True)
class RecordedAliasEvidence:
    """Recorded authoritative-map metadata, not a merge decision.

    Consumers must independently verify the original mapping and both source
    identities before deduplicating; title/buyer/price similarity is not a map.
    """

    left: NoticeIdentity
    right: NoticeIdentity
    official_mapping_sha256: str
    review_sha256: str

    def __post_init__(self):
        if (
            type(self.left) is not NoticeIdentity
            or type(self.right) is not NoticeIdentity
        ):
            raise ValueError("invalid aliases")
        if (
            self.left.dedup_key is None
            or self.right.dedup_key is None
            or self.left.dedup_key == self.right.dedup_key
            or self.left.lot_kind is not self.right.lot_kind
        ):
            raise ValueError("unbound or incompatible lot alias")
        _sha(self.official_mapping_sha256, "mapping original")
        _sha(self.review_sha256, "mapping review")


class SourceMode(StrEnum):
    OPEN_COMPETITIVE = "OPEN_COMPETITIVE"
    DIRECTED_INVITATION = "DIRECTED_INVITATION"
    SOLE_SOURCE = "SOLE_SOURCE"
    MARKET_RESEARCH = "MARKET_RESEARCH"
    SALE = "SALE"
    UNKNOWN = "UNKNOWN"


class Lifecycle(StrEnum):
    OPEN = "OPEN"
    CANCELLED = "CANCELLED"
    AWARDED = "AWARDED"
    FINISHED = "FINISHED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class LifecycleEvidence:
    """Recorded source interpretation, NOT current eligibility or legal status."""

    raw_mode: str | None
    mode: SourceMode
    raw_status: str | None
    status: Lifecycle
    documented_mapping_sha256: str | None = None

    def __post_init__(self):
        if not isinstance(self.mode, SourceMode) or not isinstance(
            self.status, Lifecycle
        ):
            raise TypeError("invalid lifecycle metadata")
        for field in ("raw_mode", "raw_status"):
            value = getattr(self, field)
            if value is not None:
                _opaque(value, field)
        if self.mode is not SourceMode.UNKNOWN or self.status is not Lifecycle.UNKNOWN:
            _sha(self.documented_mapping_sha256, "source status/mode interpretation")
        if self.mode is not SourceMode.UNKNOWN and self.raw_mode is None:
            raise ValueError("unbound source mode")
        if self.status is not Lifecycle.UNKNOWN and self.raw_status is None:
            raise ValueError("unbound source status")
        if self.documented_mapping_sha256 is not None:
            _sha(self.documented_mapping_sha256, "source status/mode interpretation")


@dataclass(frozen=True, slots=True)
class OfficialLocator:
    """Bound displayed HTTPS locator; not an access grant or fetch operation."""

    url: str
    authority_host: str
    allowed_query_keys: tuple[str, ...] = ()

    def __post_init__(self):
        _opaque(self.url, "official locator", 2048)
        _opaque(self.authority_host, "authority host")
        if (
            type(self.allowed_query_keys) is not tuple
            or not all(
                type(k) is str and re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,63}", k)
                for k in self.allowed_query_keys
            )
            or len(set(self.allowed_query_keys)) != len(self.allowed_query_keys)
        ):
            raise ValueError("invalid query-key contract")
        try:
            u = urlsplit(self.url)
            decoded = unquote(self.url, errors="strict")
            decoded_path = unquote(u.path, errors="strict")
            if (
                u.scheme != "https"
                or u.hostname != self.authority_host
                or not re.fullmatch(r"[a-z0-9][a-z0-9.-]+[a-z0-9]", self.authority_host)
                or ".." in self.authority_host
                or u.port not in (None, 443)
                or u.username is not None
                or u.password is not None
                or u.fragment
                or not u.path.startswith("/")
                or "//" in decoded_path
                or any(x in (".", "..") for x in decoded_path.split("/"))
                or any(ord(c) < 33 or ord(c) == 127 for c in self.url)
                or any(
                    unicodedata.category(c).startswith("C") or c == chr(92)
                    for c in decoded
                )
                or re.search(r"%[0-9a-fA-F]{2}", decoded_path) is not None
                or re.search(r"%(?![0-9a-fA-F]{2})", self.url) is not None
            ):
                raise ValueError
            keys = []
            for k, v in parse_qsl(
                u.query, keep_blank_values=True, strict_parsing=True, max_num_fields=16
            ):
                if k not in self.allowed_query_keys or re.search(
                    r"token|secret|auth|session|signature|password|cookie|credential|key",
                    k,
                    re.IGNORECASE,
                ):
                    raise ValueError
                _opaque(v, "query value")
                if re.search(r"%[0-9a-fA-F]{2}", v):
                    raise ValueError
                keys.append(k)
            if len(keys) != len(set(keys)):
                raise ValueError
        except (ValueError, UnicodeError) as exc:
            raise ValueError("invalid official locator shape") from exc


class PriceBasis(StrEnum):
    NOTICE = "NOTICE"
    LOT = "LOT"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class SourcePrice:
    raw: str | None
    amount: Decimal | None
    currency: str | None
    basis: PriceBasis

    def __post_init__(self):
        if not isinstance(self.basis, PriceBasis):
            raise TypeError("invalid price basis")
        if self.raw is not None:
            _opaque(self.raw, "published price", 128)
        if self.currency is not None and (
            type(self.currency) is not str
            or not re.fullmatch(r"[A-Z]{3}", self.currency)
        ):
            raise ValueError("invalid source currency")
        if self.amount is not None and (
            type(self.amount) is not Decimal
            or not self.amount.is_finite()
            or self.amount < 0
            or not self.raw
            or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", self.raw)
            or Decimal(self.raw) != self.amount
            or self.currency is None
            or self.basis is PriceBasis.UNKNOWN
        ):
            raise ValueError("unbound exact monetary value")


class MissingReason(StrEnum):
    ABSENT = "ABSENT"
    SOURCE_UNKNOWN = "SOURCE_UNKNOWN"
    INVALID = "INVALID"
    CONFLICT = "CONFLICT"
    RESTRICTED = "RESTRICTED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


@dataclass(frozen=True, slots=True)
class NoticeObservation:
    revision: RevisionEvidence
    observed_utc: datetime
    source_receipt_sha256: str
    parser_revision: str
    title: str | None
    buyer: str | None
    organizer: str | None
    locator: OfficialLocator | None
    publication: SourceClock
    deadline: SourceClock
    price: SourcePrice
    lifecycle: LifecycleEvidence
    missing_fields: tuple[tuple[str, MissingReason], ...]

    def __post_init__(self):
        if type(self.revision) is not RevisionEvidence:
            raise ValueError("missing source revision")
        if not isinstance(
            self.observed_utc, datetime
        ) or self.observed_utc.utcoffset() != timedelta(0):
            raise ValueError("invalid source observation UTC")
        _sha(self.source_receipt_sha256, "source receipt")
        _opaque(self.parser_revision, "parser revision")
        for field in ("title", "buyer", "organizer"):
            value = getattr(self, field)
            if value is not None:
                _opaque(value, field, 2048)
        if (
            self.locator is not None
            and type(self.locator) is not OfficialLocator
            or type(self.publication) is not SourceClock
            or type(self.deadline) is not SourceClock
            or type(self.price) is not SourcePrice
            or type(self.lifecycle) is not LifecycleEvidence
        ):
            raise ValueError("unbound observation fields")
        required = {
            key
            for key in ("title", "buyer", "organizer", "locator")
            if getattr(self, key) is None
        }
        required.update(
            key for key in ("publication", "deadline") if getattr(self, key).utc is None
        )
        if self.price.amount is None:
            required.add("price")
        if self.lifecycle.mode is SourceMode.UNKNOWN:
            required.add("mode")
        if self.lifecycle.status is Lifecycle.UNKNOWN:
            required.add("status")
        if type(self.missing_fields) is not tuple or not all(
            type(row) is tuple
            and len(row) == 2
            and type(row[0]) is str
            and isinstance(row[1], MissingReason)
            for row in self.missing_fields
        ):
            raise ValueError("invalid missing-field reasons")
        fields = [row[0] for row in self.missing_fields]
        if len(set(fields)) != len(fields) or set(fields) != required:
            raise ValueError("unaccounted or foreign missing-field reason")
