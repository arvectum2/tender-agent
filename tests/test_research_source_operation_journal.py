from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from scripts.research.source_admission import (
    AdmissionRecord,
    AdmissionState,
    AuthClass,
    EvidencePin,
    OperationKind,
    ReadOperation,
)
from scripts.research.source_operation_journal import (
    GovernorObservation,
    JournalEntry,
    NextState,
    OperationIntent,
    OperationTerminal,
    TerminalStatus,
    assess_recorded_next,
)

NOW = datetime(2026, 12, 27, tzinfo=UTC)
PIN = EvidencePin("https://official.invalid/terms", "1" * 64, NOW)
OP = ReadOperation(
    OperationKind.LIST, "POST", "official.invalid", "/documents", 3, 1000
)
REC = AdmissionRecord(
    source_id="eis",
    authority_id="eis",
    tenant_id="public",
    organization_id="arvectum",
    profile_id="arvectum-it",
    namespace="44fz",
    state=AdmissionState.ADMITTED,
    operator_terms=PIN,
    read_interface=PIN,
    access_cost=PIN,
    cost_rub=Decimal(0),
    auth_class=AuthClass.PUBLIC_READ,
    credential_ref=None,
    approved_scope_sha256="2" * 64,
    owner_decision_sha256="3" * 64,
    independent_review_sha256="4" * 64,
    admitted_utc=NOW,
    expires_utc=NOW + timedelta(hours=4),
    authority_hosts=("official.invalid",),
    operations=(OP,),
    min_interval_seconds=1800,
    max_total_calls=4,
    max_total_bytes=4000,
    max_elapsed_seconds=60,
    max_storage_bytes=4000,
)


def intent(n=1, when=NOW, pred=None, request="5" * 64, record=REC):
    return OperationIntent(record, OP, "6" * 64, request, n, when, pred)


def terminal(i, status=TerminalStatus.OBSERVED, *, offset=1, retry_after=None):
    sent = None if status is TerminalStatus.NOT_DISPATCHED else i.created_utc
    observed = status in (TerminalStatus.OBSERVED, TerminalStatus.EXPLICIT_EMPTY)
    return OperationTerminal(
        i.sha256,
        "7" * 64,
        status,
        i.created_utc + timedelta(seconds=offset),
        sent,
        "8" * 64 if observed else None,
        200 if observed else 0,
        200 if observed else 0,
        retry_after,
    )


def gov(when, **kwargs):
    values = {
        "authority_id": "eis",
        "snapshot_sha256": "9" * 64,
        "observed_utc": when,
        "valid_until_utc": when + timedelta(minutes=2),
        "calls_remaining": 4,
        "bytes_remaining": 4000,
        "paused": False,
    }
    values.update(kwargs)
    return GovernorObservation(**values)


def assess(entries, proposed, when=None, **kwargs):
    now = when or proposed.created_utc
    return assess_recorded_next(
        tuple(entries),
        proposed,
        now,
        kwargs.pop(
            "governor",
            gov(
                now,
                journal_head_sha256=entries[-1].terminal.sha256
                if entries and entries[-1].terminal
                else None,
            ),
        ),
        stop=kwargs.pop("stop", False),
        hold=kwargs.pop("hold", False),
    )


def test_ready_metadata_only_and_stop():
    a = intent()
    assert assess([], a) is NextState.METADATA_READY_FOR_EXTERNAL_REVIEW
    assert assess([], a, stop=True) is NextState.STOPPED
    assert assess([], a, hold=True) is NextState.REVIEW_REQUIRED
    assert assess([], a, governor=gov(NOW, paused=True)) is NextState.PAUSE_RATE
    assert (
        assess([], a, governor=gov(NOW, calls_remaining=0))
        is NextState.BUDGET_EXHAUSTED
    )
    assert (
        assess([], a, governor=gov(NOW, bytes_remaining=999))
        is NextState.BUDGET_EXHAUSTED
    )
    assert (
        assess([], a, governor=gov(NOW, authority_id="other"))
        is NextState.REVIEW_REQUIRED
    )
    assert (
        assess([], a, when=NOW + timedelta(minutes=2), governor=gov(NOW))
        is NextState.REVIEW_REQUIRED
    )


def test_exact_chain_distinct_read_and_duplicate_refusal():
    a = intent()
    t = terminal(a)
    e = JournalEntry(a, t)
    b = intent(2, NOW + timedelta(seconds=1800), t.sha256, "a" * 64)
    assert assess([e], b) is NextState.METADATA_READY_FOR_EXTERNAL_REVIEW
    for change in (
        {"request_sha256": a.request_sha256},
        {"previous_terminal_sha256": "0" * 64},
        {"authority_ordinal": 3},
        {"admission_sha256": "0" * 64},
        {"record": replace(REC, max_total_calls=5)},
    ):
        assert assess([e], replace(b, **change)) is NextState.REVIEW_REQUIRED
    assert (
        assess([e], replace(b, created_utc=NOW + timedelta(seconds=10)))
        is NextState.PAUSE_RATE
    )
    assert assess([e], b, when=NOW) is NextState.REVIEW_REQUIRED


def test_pending_unknown_partial_and_refusal():
    a = intent()
    b = intent(2, NOW + timedelta(hours=1), "7" * 64, "a" * 64)
    assert assess([JournalEntry(a, None)], b) is NextState.REVIEW_REQUIRED
    for status in (
        TerminalStatus.UNKNOWN,
        TerminalStatus.PARTIAL,
        TerminalStatus.REFUSED,
        TerminalStatus.FAILED,
    ):
        t = terminal(a, status)
        assert (
            assess([JournalEntry(a, t)], replace(b, previous_terminal_sha256=t.sha256))
            is NextState.REVIEW_REQUIRED
        )
    t = OperationTerminal(a.sha256, "7" * 64, TerminalStatus.UNKNOWN, NOW, None)
    assert (
        assess([JournalEntry(a, t)], replace(b, previous_terminal_sha256=t.sha256))
        is NextState.REVIEW_REQUIRED
    )


def test_retry_after_and_no_duplicate_retry():
    a = intent()
    retry = NOW + timedelta(hours=1)
    t = terminal(a, TerminalStatus.RATE_LIMITED, retry_after=retry)
    b = intent(2, NOW + timedelta(minutes=30), t.sha256, "a" * 64)
    assert assess([JournalEntry(a, t)], b) is NextState.PAUSE_RATE
    b = replace(b, created_utc=retry)
    assert (
        assess([JournalEntry(a, t)], b) is NextState.METADATA_READY_FOR_EXTERNAL_REVIEW
    )
    assert (
        assess([JournalEntry(a, t)], replace(b, request_sha256=a.request_sha256))
        is NextState.REVIEW_REQUIRED
    )
    no_clock = terminal(a, TerminalStatus.RATE_LIMITED)
    assert (
        assess(
            [JournalEntry(a, no_clock)],
            replace(b, previous_terminal_sha256=no_clock.sha256),
        )
        is NextState.REVIEW_REQUIRED
    )


def test_local_non_dispatch_cannot_reset_shared_rate():
    a = intent()
    t = terminal(a)
    first = JournalEntry(a, t)
    b = intent(2, NOW + timedelta(seconds=5), t.sha256, "a" * 64)
    u = terminal(b, TerminalStatus.NOT_DISPATCHED)
    second = JournalEntry(b, u)
    c = intent(3, NOW + timedelta(seconds=10), u.sha256, "b" * 64)
    assert assess([first, second], c) is NextState.PAUSE_RATE
    assert (
        assess([first, second], replace(c, created_utc=NOW + timedelta(seconds=1800)))
        is NextState.METADATA_READY_FOR_EXTERNAL_REVIEW
    )
    sent = JournalEntry(b, terminal(b))
    assert (
        assess([first, sent], replace(c, previous_terminal_sha256=sent.terminal.sha256))
        is NextState.REVIEW_REQUIRED
    )


def test_cross_profile_duplicate_request_and_budget():
    a = intent()
    t = terminal(a)
    e = JournalEntry(a, t)
    other = replace(
        REC,
        organization_id="sionika",
        profile_id="sionika-electrical",
        approved_scope_sha256="a" * 64,
    )
    b = intent(2, NOW + timedelta(hours=1), t.sha256, a.request_sha256, other)
    assert assess([e], b) is NextState.REVIEW_REQUIRED
    assert (
        assess([e], replace(b, request_sha256="b" * 64))
        is NextState.METADATA_READY_FOR_EXTERNAL_REVIEW
    )
    op = replace(OP, max_calls=1)
    r = replace(REC, operations=(op,))
    i = replace(a, record=r, operation=op)
    ti = terminal(i)
    j = replace(
        i,
        authority_ordinal=2,
        created_utc=NOW + timedelta(hours=1),
        request_sha256="b" * 64,
        previous_terminal_sha256=ti.sha256,
    )
    assert assess([JournalEntry(i, ti)], j) is NextState.BUDGET_EXHAUSTED


def test_receipt_integrity_and_empty_evidence():
    a = intent()
    t = terminal(a)
    with pytest.raises(ValueError):
        JournalEntry(a, replace(t, intent_sha256="a" * 64))
    with pytest.raises(ValueError):
        JournalEntry(a, replace(t, response_bytes=1001))
    with pytest.raises(ValueError):
        JournalEntry(a, replace(t, observed_utc=NOW + timedelta(seconds=61)))
    with pytest.raises(ValueError):
        replace(t, response_sha256=None)
    with pytest.raises(ValueError):
        OperationTerminal(a.sha256, "7" * 64, TerminalStatus.EXPLICIT_EMPTY, NOW, NOW)
    assert terminal(a, TerminalStatus.EXPLICIT_EMPTY).response_sha256


def test_definitive_non_dispatch_preserves_unused_same_scope_not_authority():
    a = intent()
    t = terminal(a, TerminalStatus.NOT_DISPATCHED)
    b = intent(2, NOW + timedelta(seconds=2), t.sha256, a.request_sha256)
    assert (
        assess([JournalEntry(a, t)], b) is NextState.METADATA_READY_FOR_EXTERNAL_REVIEW
    )
    assert (
        assess([JournalEntry(a, t)], replace(b, admission_sha256="0" * 64))
        is NextState.REVIEW_REQUIRED
    )
    sent = terminal(b)
    c = intent(3, NOW + timedelta(hours=1), sent.sha256, a.request_sha256)
    assert (
        assess([JournalEntry(a, t), JournalEntry(b, sent)], c)
        is NextState.REVIEW_REQUIRED
    )


def test_wire_request_not_namespace_or_kind_alias():
    a = intent()
    t = terminal(a)
    e = JournalEntry(a, t)
    other = replace(REC, namespace="223fz", approved_scope_sha256="a" * 64)
    b = intent(2, NOW + timedelta(hours=1), t.sha256, a.request_sha256, other)
    assert assess([e], b) is NextState.REVIEW_REQUIRED
    page = replace(OP, kind=OperationKind.PAGE)
    r = replace(other, operations=(page,))
    assert (
        assess([e], replace(b, record=r, operation=page)) is NextState.REVIEW_REQUIRED
    )


def test_governor_snapshot_binds_current_terminal_and_not_old_clock():
    a = intent()
    t = terminal(a)
    e = JournalEntry(a, t)
    b = intent(2, NOW + timedelta(hours=1), t.sha256, "a" * 64)
    now = b.created_utc
    assert (
        assess([e], b, governor=gov(now, journal_head_sha256="0" * 64))
        is NextState.REVIEW_REQUIRED
    )
    stale = gov(
        NOW, valid_until_utc=now + timedelta(minutes=1), journal_head_sha256=t.sha256
    )
    assert assess([e], b, governor=stale) is NextState.REVIEW_REQUIRED


def test_cumulative_active_elapsed_not_wall_wait():
    a = intent()
    t = terminal(a, offset=30)
    b = intent(2, NOW + timedelta(hours=1), t.sha256, "a" * 64)
    assert (
        assess([JournalEntry(a, t)], b) is NextState.METADATA_READY_FOR_EXTERNAL_REVIEW
    )
    u = terminal(b, offset=30)
    c = intent(3, NOW + timedelta(hours=2), u.sha256, "b" * 64)
    assert (
        assess([JournalEntry(a, t), JournalEntry(b, u)], c)
        is NextState.BUDGET_EXHAUSTED
    )
    exceeded = terminal(b, offset=31)
    assert (
        assess(
            [JournalEntry(a, t), JournalEntry(b, exceeded)],
            replace(c, previous_terminal_sha256=exceeded.sha256),
        )
        is NextState.REVIEW_REQUIRED
    )
