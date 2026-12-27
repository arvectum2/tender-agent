"""Pure source admission metadata shape, not authority to dispatch.

No I/O, credential access or runtime integration. Future admission must bind
authentic owner/provider/review receipts and enforce limits under shared locks.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import ClassVar
from urllib.parse import unquote, urlsplit

from scripts.research.source_catalog import SOURCES, Evidence

_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,95}\Z")
_HASH = re.compile(r"[0-9a-f]{64}\Z")
_HOST = re.compile(
    r"[a-z0-9]+(?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9]+(?:[a-z0-9-]*[a-z0-9])?)+\Z"
)
_ROUTE = re.compile(r"/[A-Za-z0-9/_.-]{0,511}\Z")


class AdmissionState(StrEnum):
    NOT_ADMITTED = "NOT_ADMITTED"
    REVIEW = "REVIEW"
    ADMITTED = "ADMITTED"
    PAUSED = "PAUSED"
    REVOKED = "REVOKED"


class AuthClass(StrEnum):
    PUBLIC_READ = "PUBLIC_READ"
    OWNER_AUTHORIZED_READ = "OWNER_AUTHORIZED_READ"
    EXISTING_OFFICIAL_SERVICE = "EXISTING_OFFICIAL_SERVICE"


class OperationKind(StrEnum):
    LIST = "LIST"
    PAGE = "PAGE"
    DETAIL = "DETAIL"
    DOCUMENT = "DOCUMENT"
    ARCHIVE = "ARCHIVE"


def _check_id(value: str, name: str) -> None:
    if type(value) is not str or not _ID.fullmatch(value):
        raise ValueError(f"invalid {name}")


def _digest(value: str, name: str) -> None:
    if type(value) is not str or not _HASH.fullmatch(value):
        raise ValueError(f"invalid {name}")


def _utc(value: datetime, name: str) -> None:
    if not isinstance(value, datetime) or value.utcoffset() != timedelta(0):
        raise ValueError(f"invalid UTC {name}")


def _positive(value: int, name: str) -> None:
    if type(value) is not int or value <= 0:
        raise ValueError(f"invalid {name}")


@dataclass(frozen=True, slots=True)
class CandidateScope:
    source_id: str
    authority_id: str
    tenant_id: str
    organization_id: str
    profile_id: str
    namespace: str | None
    state: AdmissionState = AdmissionState.NOT_ADMITTED

    def __post_init__(self):
        for field in (
            "source_id",
            "authority_id",
            "tenant_id",
            "organization_id",
            "profile_id",
        ):
            _check_id(getattr(self, field), field)
        if self.namespace is not None:
            _check_id(self.namespace, "namespace")
        if (
            not isinstance(self.state, AdmissionState)
            or self.state is AdmissionState.ADMITTED
        ):
            raise ValueError("candidate scope cannot claim admission")


@dataclass(frozen=True, slots=True)
class EvidencePin:
    locator: str
    sha256: str
    observed_utc: datetime

    def __post_init__(self):
        if (
            type(self.locator) is not str
            or len(self.locator) > 2048
            or self.locator != self.locator.strip()
        ):
            raise ValueError("invalid documentation locator")
        try:
            u = urlsplit(self.locator)
            decoded = unquote(self.locator, errors="strict")
            if (
                u.scheme != "https"
                or not u.hostname
                or not _HOST.fullmatch(u.hostname)
                or u.username is not None
                or u.password is not None
                or u.port not in (None, 443)
                or u.query
                or u.fragment
                or any(ord(c) < 33 or ord(c) == 127 for c in self.locator)
                or any(ord(c) < 32 or ord(c) == 127 or c == chr(92) for c in decoded)
                or re.search(r"%(?![0-9a-fA-F]{2})", self.locator) is not None
            ):
                raise ValueError
        except ValueError as exc:
            raise ValueError("invalid official documentation locator") from exc
        _digest(self.sha256, "evidence digest")
        _utc(self.observed_utc, "evidence observation")


@dataclass(frozen=True, slots=True)
class ReadOperation:
    kind: OperationKind
    method: str
    host: str
    route: str
    max_calls: int
    max_response_bytes: int

    def __post_init__(self):
        if not isinstance(self.kind, OperationKind) or self.method not in (
            "GET",
            "POST",
        ):
            raise ValueError("invalid read operation")
        if (
            type(self.host) is not str
            or len(self.host) > 253
            or not _HOST.fullmatch(self.host)
        ):
            raise ValueError("invalid read authority host")
        if (
            type(self.route) is not str
            or not _ROUTE.fullmatch(self.route)
            or "//" in self.route
            or any(x in (".", "..") for x in self.route.split("/"))
        ):
            raise ValueError("invalid exact route")
        _positive(self.max_calls, "operation budget")
        _positive(self.max_response_bytes, "response byte budget")


@dataclass(frozen=True, slots=True)
class AdmissionRecord:
    schema: ClassVar[str] = "tender.source-admission/1"
    source_id: str
    authority_id: str
    tenant_id: str
    organization_id: str
    profile_id: str
    namespace: str
    state: AdmissionState
    operator_terms: EvidencePin
    read_interface: EvidencePin
    access_cost: EvidencePin
    cost_rub: Decimal
    auth_class: AuthClass
    credential_ref: str | None
    approved_scope_sha256: str
    owner_decision_sha256: str
    independent_review_sha256: str
    admitted_utc: datetime
    expires_utc: datetime
    authority_hosts: tuple[str, ...]
    operations: tuple[ReadOperation, ...]
    min_interval_seconds: int
    max_total_calls: int
    max_total_bytes: int
    max_elapsed_seconds: int
    max_storage_bytes: int
    concurrency: int = 1
    honor_retry_after: bool = True
    unknown_requires_review: bool = True

    def __post_init__(self):
        for field in (
            "source_id",
            "authority_id",
            "tenant_id",
            "organization_id",
            "profile_id",
            "namespace",
        ):
            _check_id(getattr(self, field), field)
        spec = SOURCES.get(self.source_id)
        if (
            spec is None
            or self.namespace not in spec.namespaces
            or spec.fresh is Evidence.UNVERIFIED
        ):
            raise ValueError("unverified source namespace")
        if (
            not isinstance(self.state, AdmissionState)
            or self.state is not AdmissionState.ADMITTED
        ):
            raise ValueError("record is not admitted metadata")
        for pin in (self.operator_terms, self.read_interface, self.access_cost):
            if type(pin) is not EvidencePin:
                raise ValueError("missing source evidence pin")
        if (
            type(self.cost_rub) is not Decimal
            or not self.cost_rub.is_finite()
            or self.cost_rub != 0
        ):
            raise ValueError("nonzero or unknown cost")
        if not isinstance(self.auth_class, AuthClass):
            raise TypeError("unverified auth class")
        if self.auth_class is AuthClass.PUBLIC_READ:
            if self.credential_ref is not None:
                raise ValueError("public read cannot have credential reference")
        else:
            _digest(self.credential_ref, "approved credential reference digest")
        for field in (
            "approved_scope_sha256",
            "owner_decision_sha256",
            "independent_review_sha256",
        ):
            _digest(getattr(self, field), field)
        _utc(self.admitted_utc, "admission")
        _utc(self.expires_utc, "expiry")
        if self.expires_utc <= self.admitted_utc or any(
            pin.observed_utc > self.admitted_utc
            for pin in (self.operator_terms, self.read_interface, self.access_cost)
        ):
            raise ValueError("inconsistent admission/evidence clocks")
        if (
            type(self.authority_hosts) is not tuple
            or not self.authority_hosts
            or not all(
                type(host) is str and len(host) <= 253 and _HOST.fullmatch(host)
                for host in self.authority_hosts
            )
            or len(set(self.authority_hosts)) != len(self.authority_hosts)
        ):
            raise ValueError("invalid authority hosts")
        if (
            type(self.operations) is not tuple
            or not self.operations
            or not all(type(x) is ReadOperation for x in self.operations)
            or any(x.host not in self.authority_hosts for x in self.operations)
            or len({(x.kind, x.method, x.host, x.route) for x in self.operations})
            != len(self.operations)
        ):
            raise ValueError("invalid or duplicate admitted operations")
        for field in (
            "min_interval_seconds",
            "max_total_calls",
            "max_total_bytes",
            "max_elapsed_seconds",
            "max_storage_bytes",
        ):
            _positive(getattr(self, field), field)
        if (
            type(self.concurrency) is not int
            or self.concurrency != 1
            or self.honor_retry_after is not True
            or self.unknown_requires_review is not True
            or any(
                op.max_calls > self.max_total_calls
                or op.max_response_bytes > self.max_total_bytes
                for op in self.operations
            )
        ):
            raise ValueError("unsafe admission limits")


def check_recorded_scope(
    record: AdmissionRecord,
    now: datetime,
    *,
    scope_sha256: str,
    operation: ReadOperation,
    profile_id: str,
    authority_id: str,
    source_id: str,
    tenant_id: str,
    organization_id: str,
    namespace: str,
) -> None:
    """Check recorded scope, not the authenticity of approval or dispatch authority."""
    if type(record) is not AdmissionRecord or type(operation) is not ReadOperation:
        raise ValueError("invalid admission metadata")
    _utc(now, "dispatch observation")
    if not record.admitted_utc <= now < record.expires_utc:
        raise ValueError("admission expired or not yet valid")
    if (
        record.profile_id != profile_id
        or record.authority_id != authority_id
        or record.source_id != source_id
        or record.tenant_id != tenant_id
        or record.organization_id != organization_id
        or record.namespace != namespace
        or record.approved_scope_sha256 != scope_sha256
        or operation not in record.operations
    ):
        raise ValueError("unbound recorded scope")


@dataclass(frozen=True, slots=True)
class WriterAssignment:
    worker_id: str
    record: AdmissionRecord

    def __post_init__(self):
        _check_id(self.worker_id, "worker identity")
        if type(self.record) is not AdmissionRecord:
            raise ValueError("invalid writer metadata")


def check_single_authority_writers(assignments: tuple[WriterAssignment, ...]) -> None:
    """Cross-profile scopes can share one writer; no second actor per authority."""
    if type(assignments) is not tuple or not all(
        type(a) is WriterAssignment for a in assignments
    ):
        raise ValueError("invalid writer assignments")
    authorities: dict[str, str] = {}
    source_authorities: dict[str, str] = {}
    scope_keys: set[tuple[str, ...]] = set()
    hosts: dict[str, tuple[str, str]] = {}
    for assignment in assignments:
        r, worker = assignment.record, assignment.worker_id
        # Catalog source identities have one recorded governing authority.
        # This is structural: authenticated authority mapping is still required.
        if source_authorities.setdefault(r.source_id, r.authority_id) != r.authority_id:
            raise ValueError("conflicting source authority")
        scope_key = (
            r.source_id,
            r.authority_id,
            r.organization_id,
            r.tenant_id,
            r.profile_id,
            r.namespace,
            r.approved_scope_sha256,
        )
        if scope_key in scope_keys:
            raise ValueError("duplicate recorded scope")
        scope_keys.add(scope_key)
        if authorities.setdefault(r.authority_id, worker) != worker:
            raise ValueError("duplicate authority writer")
        for host in r.authority_hosts:
            if hosts.setdefault(host, (r.authority_id, worker)) != (
                r.authority_id,
                worker,
            ):
                raise ValueError("conflicting authority host")
