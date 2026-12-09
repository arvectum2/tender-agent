from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from src.modules.daily_tender_run.soap_discovery.profile_projection import (
    screen_snapshot,
)
from src.modules.daily_tender_run.soap_discovery.soap_catalog import Snapshot

from .test_soap_catalog import K2, K, build, evidence

NOW = datetime(2026, 12, 7, 18, tzinfo=UTC)


def profile(law="44fz", cap=20):
    return SimpleNamespace(
        profile_id="test",
        law=law,
        max_deep_analysis=cap,
        queries=["разработка", "сайта", ""],
    )


def test_exact_callback_and_unknown_status():
    s = build({K: evidence(), K2: evidence(K2)}, (K, K2))
    calls = []

    def screen(p, card, *, now):
        calls.append(card)
        assert now == NOW and card["status"] == "UNKNOWN"
        return "IN", 10, ["test"]

    a = screen_snapshot(s, profile(), screen, now=NOW)
    b = screen_snapshot(s, profile("223fz"), screen, now=NOW)
    assert len(calls) == 2 and calls[0]["deadline"].endswith("+00:00")
    assert calls[1]["deadline"] is None
    assert a.rows[0].query_hints == ("разработка", "сайта")
    assert a.rows[0].eligibility == b.rows[0].eligibility == "UNVERIFIED"
    assert not a.current_market_complete and not b.current_market_complete


def test_cap_does_not_hide_rows():
    s = build({K: evidence()})
    n = s.notices[0]
    s = Snapshot(s.cells, (n, replace(n, registry="1111111111111111111")), ())
    r = screen_snapshot(s, profile(cap=1), lambda *a, **kw: ("IN", 10, []), now=NOW)
    assert len(r.rows) == 2 and len(r.review_queue) == 1 and r.deferred_count == 1
    assert r.review_queue[0].registry == n.registry


def test_incomplete_empty_not_complete():
    r = screen_snapshot(
        build({}, (K,)), profile(), lambda *a, **kw: ("IN", 1, []), now=NOW
    )
    assert not r.source_scope_verified and not r.current_market_complete and not r.rows


def test_out_rows_retained():
    r = screen_snapshot(
        build({K: evidence()}),
        profile(),
        lambda *a, **kw: ("OUT", 0, ["excluded"]),
        now=NOW,
    )
    assert (
        len(r.rows) == 1 and not r.review_queue and r.rows[0].reasons == ("excluded",)
    )


@pytest.mark.parametrize("bad", [profile("other"), profile(cap=-1)])
def test_invalid_profile(bad):
    with pytest.raises(ValueError):
        screen_snapshot(build({K: evidence()}), bad, lambda *a, **kw: None, now=NOW)


def test_unexpected_outcome():
    with pytest.raises(ValueError):
        screen_snapshot(
            build({K: evidence()}),
            profile(),
            lambda *a, **kw: ("READY", 1, []),
            now=NOW,
        )
