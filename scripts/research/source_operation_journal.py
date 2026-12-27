"""Neutral recorded source-operation journal, not a live queue or dispatcher.

Existing EIS cycle lock, FullQueue, admission guard and resource governor remain
unchanged. This is a pure validation seam for new source records. Authentic
owner/provider receipts, durable atomic writes and actual authority lock/rate
admission must be verified by a later reviewed integration.
"""

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum

from scripts.research.source_admission import (
    AdmissionRecord,
    ReadOperation,
    check_recorded_scope,
)

_SHA = re.compile(r"[0-9a-f]{64}\Z")


def _sha(value: str, field: str) -> None:
    if type(value) is not str or not _SHA.fullmatch(value):
        raise ValueError(f"invalid {field} digest")


def _utc(value: datetime, field: str) -> None:
    if not isinstance(value, datetime) or value.utcoffset() != timedelta(0):
        raise ValueError(f"invalid {field} UTC")


def _count(value: int, field: str, *, positive=False) -> None:
    if type(value) is not int or value < int(positive):
        raise ValueError(f"invalid {field}")


def _json_value(value):
    if isinstance(value, datetime):
        _utc(value, "canonical clock")
        return value.isoformat(timespec="microseconds")
    if type(value) is Decimal:
        return str(value)
    raise TypeError("unsupported canonical metadata type")


def _digest(data) -> str:
    return hashlib.sha256(
        json.dumps(
            data,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=_json_value,
        ).encode()
    ).hexdigest()


class TerminalStatus(StrEnum):
    OBSERVED = "OBSERVED"
    EXPLICIT_EMPTY = "EXPLICIT_EMPTY"
    PARTIAL = "PARTIAL"
    NOT_DISPATCHED = "NOT_DISPATCHED"
    RATE_LIMITED = "RATE_LIMITED"
    REFUSED = "REFUSED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class OperationIntent:
    """Exact recorded request scope; construction never implies dispatch."""

    record: AdmissionRecord
    operation: ReadOperation
    admission_sha256: str
    request_sha256: str
    authority_ordinal: int
    created_utc: datetime
    previous_terminal_sha256: str | None

    def __post_init__(self):
        _sha(self.admission_sha256, "admission evidence")
        _sha(self.request_sha256, "request evidence")
        _count(self.authority_ordinal, "authority ordinal", positive=True)
        _utc(self.created_utc, "intent")
        if self.authority_ordinal == 1:
            if self.previous_terminal_sha256 is not None:
                raise ValueError("unexpected first predecessor")
        else:
            _sha(self.previous_terminal_sha256, "predecessor terminal")
        if type(self.record) is not AdmissionRecord:
            raise ValueError("invalid recorded admission")
        check_recorded_scope(
            self.record,
            self.created_utc,
            scope_sha256=self.record.approved_scope_sha256,
            operation=self.operation,
            profile_id=self.record.profile_id,
            authority_id=self.record.authority_id,
            source_id=self.record.source_id,
            tenant_id=self.record.tenant_id,
            organization_id=self.record.organization_id,
            namespace=self.record.namespace,
        )

    @property
    def sha256(self) -> str:
        return _digest({"schema": "tender.source-operation-intent/1", **asdict(self)})

    @property
    def scope_key(self) -> tuple[str, ...]:
        r = self.record
        return (
            r.source_id,
            r.authority_id,
            r.organization_id,
            r.tenant_id,
            r.profile_id,
            r.namespace,
            r.approved_scope_sha256,
        )

    @property
    def request_key(self) -> tuple:
        return (
            self.scope_key,
            self.operation.kind,
            self.operation.method,
            self.operation.host,
            self.operation.route,
            self.request_sha256,
        )


@dataclass(frozen=True, slots=True)
class OperationTerminal:
    intent_sha256: str
    receipt_evidence_sha256: str
    status: TerminalStatus
    observed_utc: datetime
    dispatched_utc: datetime | None
    response_sha256: str | None = None
    response_bytes: int = 0
    stored_bytes: int = 0
    retry_after_utc: datetime | None = None

    def __post_init__(self):
        _sha(self.intent_sha256, "bound intent")
        _sha(self.receipt_evidence_sha256, "terminal evidence")
        if not isinstance(self.status, TerminalStatus):
            raise TypeError("invalid terminal status")
        _utc(self.observed_utc, "terminal")
        _count(self.response_bytes, "response bytes")
        _count(self.stored_bytes, "stored bytes")
        if self.dispatched_utc is None:
            if self.status not in (
                TerminalStatus.NOT_DISPATCHED,
                TerminalStatus.UNKNOWN,
            ):
                raise ValueError("provider terminal missing dispatch clock")
            if (
                self.response_sha256 is not None
                or self.response_bytes
                or self.stored_bytes
            ):
                raise ValueError("missing dispatch clock cannot claim provider bytes")
        else:
            _utc(self.dispatched_utc, "dispatch")
            if (
                self.dispatched_utc > self.observed_utc
                or self.status is TerminalStatus.NOT_DISPATCHED
            ):
                raise ValueError("inconsistent terminal dispatch")
            if self.response_sha256 is None:
                if self.response_bytes or self.stored_bytes:
                    raise ValueError("unbound response bytes")
            else:
                _sha(self.response_sha256, "response evidence")
            if self.status in (
                TerminalStatus.OBSERVED,
                TerminalStatus.EXPLICIT_EMPTY,
            ) and (self.response_sha256 is None or self.response_bytes <= 0):
                raise ValueError("missing observed response evidence")
        if self.retry_after_utc is not None:
            _utc(self.retry_after_utc, "retry-after")
            if (
                self.status is not TerminalStatus.RATE_LIMITED
                or self.retry_after_utc < self.observed_utc
            ):
                raise ValueError("invalid retry-after state")

    @property
    def sha256(self) -> str:
        return _digest({"schema": "tender.source-operation-terminal/1", **asdict(self)})


@dataclass(frozen=True, slots=True)
class JournalEntry:
    intent: OperationIntent
    terminal: OperationTerminal | None

    def __post_init__(self):
        if type(self.intent) is not OperationIntent:
            raise ValueError("invalid intent")
        if self.terminal is None:
            return
        i, t = self.intent, self.terminal
        if type(t) is not OperationTerminal or t.intent_sha256 != i.sha256:
            raise ValueError("terminal intent binding")
        if t.observed_utc < i.created_utc:
            raise ValueError("terminal before intent")
        if t.dispatched_utc is not None:
            if not i.created_utc <= t.dispatched_utc < i.record.expires_utc:
                raise ValueError("dispatch outside recorded scope clock")
            if t.observed_utc - t.dispatched_utc > timedelta(
                seconds=i.record.max_elapsed_seconds
            ):
                raise ValueError("terminal elapsed outside recorded budget")
            if t.response_bytes > i.operation.max_response_bytes:
                raise ValueError("response byte budget exceeded")
            if t.stored_bytes > i.record.max_storage_bytes:
                raise ValueError("storage budget exceeded")


class NextState(StrEnum):
    STOPPED = "STOPPED"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    PAUSE_RATE = "PAUSE_RATE"
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
    METADATA_READY_FOR_EXTERNAL_REVIEW = "METADATA_READY_FOR_EXTERNAL_REVIEW"


@dataclass(frozen=True, slots=True)
class GovernorObservation:
    authority_id: str
    snapshot_sha256: str
    observed_utc: datetime
    valid_until_utc: datetime
    calls_remaining: int
    bytes_remaining: int
    paused: bool
    journal_head_sha256: str | None = None

    def __post_init__(self):
        _sha(self.snapshot_sha256, "governor evidence")
        if self.journal_head_sha256 is not None:
            _sha(self.journal_head_sha256, "governor journal head binding")
        _utc(self.observed_utc, "governor observation")
        _utc(self.valid_until_utc, "governor expiry")
        _count(self.calls_remaining, "remaining authority calls")
        _count(self.bytes_remaining, "remaining authority bytes")
        if type(self.paused) is not bool or self.valid_until_utc <= self.observed_utc:
            raise ValueError("invalid recorded governor")


def _authority_request_key(i: OperationIntent) -> tuple:
    """Possible repeated provider read; never silently share private scope data."""
    r, op = i.record, i.operation
    # Same exact canonical wire request remains the same read even if a
    # source/namespace/operation-kind label is changed. Tenant remains a separate
    # custody boundary; the request digest must be authenticated by integration.
    return (r.authority_id, r.tenant_id, op.method, op.host, op.route, i.request_sha256)


def _budget_key(i: OperationIntent) -> tuple:
    return i.scope_key, i.operation


def _may_record_request(previous, current: OperationIntent) -> bool:
    # Only recorded definitive non-dispatch under the exact same admission
    # may preserve an unused request. Authentic receipt proof remains external.
    return previous is None or previous == (
        current.scope_key,
        current.admission_sha256,
        TerminalStatus.NOT_DISPATCHED,
    )


def assess_recorded_next(
    entries: tuple[JournalEntry, ...],
    proposed: OperationIntent,
    now: datetime,
    governor: GovernorObservation,
    *,
    stop: bool,
    hold: bool,
) -> NextState:
    """Pure metadata check; even READY_FOR_EXTERNAL_REVIEW is not dispatch.

    No intent is created on disk, no receipt authenticated and no lock acquired.
    The later real worker must enforce the existing authority lock and provider
    governor at the dispatch boundary, with actual write-ahead custody.
    """
    if (
        type(entries) is not tuple
        or not all(type(x) is JournalEntry for x in entries)
        or type(proposed) is not OperationIntent
        or type(governor) is not GovernorObservation
        or type(stop) is not bool
        or type(hold) is not bool
    ):
        raise ValueError("invalid recorded history")
    _utc(now, "assessment")
    if stop:
        return NextState.STOPPED
    if hold:
        return NextState.REVIEW_REQUIRED
    authority = proposed.record.authority_id
    if (
        governor.authority_id != authority
        or not governor.observed_utc <= now < governor.valid_until_utc
        or proposed.created_utc > now
        or now >= proposed.record.expires_utc
    ):
        return NextState.REVIEW_REQUIRED
    expected_predecessor = None
    previous = None
    last_dispatch = None
    last_interval = None
    requests = {}
    scope_records = {}
    calls = {}
    bytes_by_scope = {}
    storage_by_scope = {}
    elapsed_by_scope = {}
    calls_by_operation = {}

    for ordinal, entry in enumerate(entries, 1):
        i, t = entry.intent, entry.terminal
        if (
            i.record.authority_id != authority
            or i.authority_ordinal != ordinal
            or i.previous_terminal_sha256 != expected_predecessor
            or i.created_utc > now
            or (previous is not None and i.created_utc < previous.observed_utc)
        ):
            return NextState.REVIEW_REQUIRED
        if t is None or t.observed_utc > now or t.status is TerminalStatus.UNKNOWN:
            return NextState.REVIEW_REQUIRED
        if previous is not None:
            if previous.status is TerminalStatus.RATE_LIMITED and (
                previous.retry_after_utc is None
                or i.created_utc < previous.retry_after_utc
            ):
                return NextState.REVIEW_REQUIRED
            if previous.status in (
                TerminalStatus.REFUSED,
                TerminalStatus.FAILED,
                TerminalStatus.PARTIAL,
            ):
                return NextState.REVIEW_REQUIRED
        if scope_records.setdefault(i.scope_key, (i.record, i.admission_sha256)) != (
            i.record,
            i.admission_sha256,
        ):
            return NextState.REVIEW_REQUIRED
        request_key = _authority_request_key(i)
        if not _may_record_request(requests.get(request_key), i):
            return NextState.REVIEW_REQUIRED
        requests[request_key] = (i.scope_key, i.admission_sha256, t.status)
        if t.dispatched_utc is not None:
            if (
                last_dispatch is not None
                and t.dispatched_utc
                < last_dispatch
                + timedelta(seconds=max(last_interval, i.record.min_interval_seconds))
            ):
                return NextState.REVIEW_REQUIRED
            last_dispatch, last_interval = (
                t.dispatched_utc,
                i.record.min_interval_seconds,
            )
            k, op = i.scope_key, _budget_key(i)
            calls[k] = calls.get(k, 0) + 1
            calls_by_operation[op] = calls_by_operation.get(op, 0) + 1
            bytes_by_scope[k] = bytes_by_scope.get(k, 0) + t.response_bytes
            storage_by_scope[k] = storage_by_scope.get(k, 0) + t.stored_bytes
            elapsed_by_scope[k] = elapsed_by_scope.get(k, timedelta(0)) + (
                t.observed_utc - t.dispatched_utc
            )
            if (
                calls[k] > i.record.max_total_calls
                or calls_by_operation[op] > i.operation.max_calls
                or bytes_by_scope[k] > i.record.max_total_bytes
                or storage_by_scope[k] > i.record.max_storage_bytes
                or elapsed_by_scope[k] > timedelta(seconds=i.record.max_elapsed_seconds)
            ):
                return NextState.REVIEW_REQUIRED
        expected_predecessor, previous = t.sha256, t

    # A later real integration must atomically bind the governor observation
    # to this exact authenticated journal head under the existing authority lock.
    if governor.journal_head_sha256 != expected_predecessor or (
        previous is not None and governor.observed_utc < previous.observed_utc
    ):
        return NextState.REVIEW_REQUIRED
    r, k = proposed.record, proposed.scope_key
    if (
        proposed.authority_ordinal != len(entries) + 1
        or proposed.previous_terminal_sha256 != expected_predecessor
        or (previous is not None and proposed.created_utc < previous.observed_utc)
        or scope_records.setdefault(k, (r, proposed.admission_sha256))
        != (r, proposed.admission_sha256)
        or not _may_record_request(
            requests.get(_authority_request_key(proposed)), proposed
        )
    ):
        return NextState.REVIEW_REQUIRED
    if previous is not None:
        if previous.status in (
            TerminalStatus.PARTIAL,
            TerminalStatus.REFUSED,
            TerminalStatus.FAILED,
        ):
            return NextState.REVIEW_REQUIRED
        if previous.status is TerminalStatus.RATE_LIMITED:
            if previous.retry_after_utc is None:
                return NextState.REVIEW_REQUIRED
            if (
                now < previous.retry_after_utc
                or proposed.created_utc < previous.retry_after_utc
            ):
                return NextState.PAUSE_RATE
    if last_dispatch is not None and proposed.created_utc < last_dispatch + timedelta(
        seconds=max(last_interval, r.min_interval_seconds)
    ):
        return NextState.PAUSE_RATE
    if governor.paused:
        return NextState.PAUSE_RATE
    if (
        governor.calls_remaining <= 0
        or governor.bytes_remaining < proposed.operation.max_response_bytes
        or calls.get(k, 0) + 1 > r.max_total_calls
        or calls_by_operation.get(_budget_key(proposed), 0) + 1
        > proposed.operation.max_calls
        or bytes_by_scope.get(k, 0) + proposed.operation.max_response_bytes
        > r.max_total_bytes
        or storage_by_scope.get(k, 0) + proposed.operation.max_response_bytes
        > r.max_storage_bytes
        or elapsed_by_scope.get(k, timedelta(0))
        >= timedelta(seconds=r.max_elapsed_seconds)
    ):
        return NextState.BUDGET_EXHAUSTED
    return NextState.METADATA_READY_FOR_EXTERNAL_REVIEW
