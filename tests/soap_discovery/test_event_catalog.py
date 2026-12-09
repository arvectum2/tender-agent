from datetime import UTC, datetime, timedelta

import pytest

from src.modules.daily_tender_run.soap_discovery.cancellation import (
    APPLICATION,
    PURCHASE,
)
from src.modules.daily_tender_run.soap_discovery.profile_projection import (
    screen_snapshot,
)
from src.modules.daily_tender_run.soap_discovery.progress import acquire_slice
from src.modules.daily_tender_run.soap_discovery.resumable import Store, ident
from src.modules.daily_tender_run.soap_discovery.schedule_policy import plan
from src.modules.daily_tender_run.soap_discovery.soap_catalog import (
    SliceKey,
    build_snapshot,
)

from .test_cancellation import event
from .test_profile_projection import profile
from .test_soap_catalog import K2, K, evidence

NOW = datetime(2026, 12, 7, 18, tzinfo=UTC)
AGE = timedelta(days=2)
C = SliceKey("PRIZ", "77", K.day, PURCHASE)
A = SliceKey("PRIZ", "77", K.day, APPLICATION)


def snap(keys, data):
    return build_snapshot(keys, data, now=NOW, max_age=AGE)


def screen(s):
    return screen_snapshot(s, profile(), lambda *a, **kw: ("IN", 10, []), now=NOW)


def test_event_routes_to_review_not_exclusion():
    s = snap(
        (K, C, A),
        {
            K: evidence(),
            C: evidence(C, [event()]),
            A: evidence(A, [event(APPLICATION)]),
        },
    )
    assert (
        s.scope_verified
        and s.cancellation_scope_verified("44fz")
        and not s.current_market_complete
    )
    assert len(s.notices) == 1 and len(s.events) == 2
    r = screen(s)
    assert len(r.rows) == len(r.cancellation_review) == 1 and not r.review_queue
    assert r.rows[0].eligibility == "UNVERIFIED" and r.rows[0].screening == "IN"
    assert r.rows[0].cancellation_evidence == (
        next(e.xml_sha256 for e in s.events if e.document_type == PURCHASE),
    )


def test_application_does_not_hold_purchase():
    s = snap((K, A), {K: evidence(), A: evidence(A, [event(APPLICATION)])})
    r = screen(s)
    assert (
        len(r.review_queue) == 1
        and not r.cancellation_review
        and not r.cancellation_scope_verified
    )


@pytest.mark.parametrize("case", ["missing", "zero", "wrong_type", "stale"])
def test_incomplete_cancellation_scope(case):
    d = {K: evidence()}
    if case == "zero":
        d[C] = evidence(C, [])
    if case == "wrong_type":
        d[C] = evidence(C, [event(APPLICATION)])
    if case == "stale":
        d[C] = evidence(C, [event()], attempt_utc="2026-12-01T10:00:00+00:00")
    s = snap((K, C), d)
    assert (
        not s.scope_verified
        and not s.cancellation_scope_verified("44fz")
        and not s.current_market_complete
    )
    assert not s.events and len(s.notices) == 1


def test_no_event_scope_never_complete():
    s = snap((K, K2), {K: evidence(), K2: evidence(K2)})
    assert not s.cancellation_scope_verified(
        "44fz"
    ) and not s.cancellation_scope_verified("223fz")


def test_event_other_region_still_retained_but_does_not_prove_scope():
    c2 = SliceKey("PRIZ", "78", K.day, PURCHASE)
    s = snap((K, c2), {K: evidence(), c2: evidence(c2, [event()])})
    assert (
        not s.cancellation_scope_verified("44fz")
        and len(screen(s).cancellation_review) == 1
    )


def test_conflicting_event_bytes_not_erased():
    c2 = SliceKey("PRIZ", "78", K.day, PURCHASE)
    s = snap(
        (K, C, c2),
        {
            K: evidence(),
            C: evidence(C, [event()]),
            c2: evidence(c2, [event(published="2026-12-06T11:30:00+07:00")]),
        },
    )
    assert len(s.events) == 2 and len(screen(s).rows[0].cancellation_evidence) == 2


def test_event_storage_and_restart(tmp_path):
    store = Store.create(tmp_path.resolve() / "store")
    assert ident(C) != ident(A) != ident(K)
    assert store.admit(K, evidence(), now=NOW, max_age=AGE)
    e = evidence(C, [event()])
    assert store.admit(C, e, now=NOW, max_age=AGE)

    def forbidden(*a):
        pytest.fail("network")

    result, n, h = Store(store.root).collect(
        (K, C), forbidden, clock=lambda: NOW, max_age=AGE, budget=2
    )
    assert (
        not n
        and not h
        and result[C] == e
        and len(screen(snap((K, C), result)).cancellation_review) == 1
    )


def test_event_download_pipeline(tmp_path):
    class Transport:
        def __init__(self):
            self.calls = 0

        def list(self, k):
            assert k == C
            return "completed", ("https://int.zakupki.gov.ru/a.zip",)

        def download(self, url, cap):
            self.calls += 1
            return evidence(C, [event()]).archives[0]

    t = Transport()
    store = Store.create(tmp_path.resolve() / "store")
    e = acquire_slice(store, C, t, clock=lambda: NOW, max_age=AGE)
    assert t.calls == 1 and len(snap((C,), {C: e}).events) == 1
    assert (
        acquire_slice(Store(store.root), C, t, clock=lambda: NOW, max_age=AGE) == e
        and t.calls == 1
    )


def test_planner_explicit_opt_in():
    from .test_document_types import TYPES

    states = {
        k: "VERIFIED_SLICE"
        for k in (K, K2, *(SliceKey("PRIZ", "77", K.day, x) for x in TYPES))
    }
    args = {
        "now": NOW,
        "regions": ("77",),
        "lookback": 1,
        "states": states,
        "governor": "normal",
        "budget": 2,
    }
    assert plan(**args) == ((), ())
    assert plan(**args, include_events=True) == ((C, A), ())


def test_223_event_not_supported():
    with pytest.raises(ValueError):
        SliceKey("RI223", "77", K.day, PURCHASE)
