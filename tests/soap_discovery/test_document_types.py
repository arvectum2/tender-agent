"""Receipt identity binds exact requested procurement document type."""

from datetime import UTC, datetime, timedelta

import pytest

from src.modules.daily_tender_run.soap_discovery.resumable import Store, ident
from src.modules.daily_tender_run.soap_discovery.schedule_policy import plan
from src.modules.daily_tender_run.soap_discovery.soap_catalog import (
    SliceKey,
    build_snapshot,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import (
    ProjectionError,
    digest,
    scan,
)

from .test_soap_catalog import K2, K, evidence
from .test_soap_projection import archive, xml44

NOW = datetime(2026, 12, 7, 18, tzinfo=UTC)
AGE = timedelta(days=2)
TYPES = ("epNotificationEZK2020", "epNotificationEOK2020")


def xml_type(typ, version=1):
    return xml44(
        version=version, published=f"2026-12-06T1{version}:00:00+03:00"
    ).replace(b"epNotificationEF2020", typ.encode())


def snap(keys, receipts):
    return build_snapshot(keys, receipts, now=NOW, max_age=AGE)


@pytest.mark.parametrize("typ", TYPES)
def test_type_projection_and_binding(typ):
    k = SliceKey("PRIZ", "77", K.day, typ)
    e = evidence(k, [xml_type(typ)])
    a = snap((k,), {k: e})
    assert a.scope_verified and len(a.notices) == 1
    assert (
        a.notices[0].document_type == typ and a.notices[0].current_status == "UNKNOWN"
    )
    assert not a.current_market_complete
    wrong = evidence(K, [xml_type(typ)])
    assert snap((K,), {K: wrong}).cells[0].status == "INVALID"
    wrong = evidence(k, [xml44()])
    assert snap((k,), {k: wrong}).cells[0].status == "INVALID"


@pytest.mark.parametrize("typ", TYPES)
def test_store_separate_types(tmp_path, typ):
    k = SliceKey("PRIZ", "77", K.day, typ)
    st = Store.create(tmp_path.resolve() / "store")
    assert ident(K) == f"PRIZ-{K.day.isoformat()}-77" and ident(k) != ident(K)
    assert st.admit(K, evidence(), now=NOW, max_age=AGE)
    assert st.admit(k, evidence(k, [xml_type(typ)]), now=NOW, max_age=AGE)
    assert st.existing(k, NOW, AGE) is not None and st.existing(K, NOW, AGE) is not None
    assert len(list(st.cells.iterdir())) == 2


@pytest.mark.parametrize("typ", TYPES)
def test_procedure_change_conflict(typ):
    k = SliceKey("PRIZ", "77", K.day, typ)
    s = snap((K, k), {K: evidence(), k: evidence(k, [xml_type(typ, 2)])})
    assert not s.scope_verified and not s.notices and len(s.conflicts) == 1


def test_unsupported_cancellation_no_silent_fallback():
    with pytest.raises(ValueError):
        SliceKey("PRIZ", "77", K.day, "epNoticeCancel")
    with pytest.raises(ValueError):
        SliceKey("RI223", "77", K.day, TYPES[0])
    b = archive([("n.xml", xml_type("epNoticeCancel"))])
    with pytest.raises(ProjectionError):
        scan(b, digest(b), "44fz", "epNoticeCancel")


def test_planner_type_coverage():
    k1, k2 = (SliceKey("PRIZ", "77", K.day, t) for t in TYPES)
    a, b = plan(
        now=NOW,
        regions=("77",),
        lookback=1,
        states={K: "VERIFIED_SLICE", K2: "VERIFIED_SLICE"},
        governor="normal",
        budget=2,
    )
    assert a == (k1, k2) and not b
    a, b = plan(
        now=NOW,
        regions=("77",),
        lookback=1,
        states={K: "VERIFIED_SLICE", K2: "VERIFIED_SLICE", k1: "INVALID"},
        governor="normal",
        budget=2,
    )
    assert a == (k2,) and b == (k1,)
