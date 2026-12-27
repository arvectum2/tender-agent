import json
from datetime import UTC, date, datetime, timedelta

import pytest

from src.modules.daily_tender_run.soap_discovery.full_screen import export_screened
from src.modules.daily_tender_run.soap_discovery.queue_runner import fair_closed_order
from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey
from src.modules.daily_tender_run.soap_discovery.soap_projection import Notice

NOW = datetime(2026, 12, 27, 9, tzinfo=UTC)
DAY = date(2026, 12, 26)
A = SliceKey("PRIZ","77",DAY,"epNotificationEF2020")
B = SliceKey("RI223","77",DAY,"purchaseNotice")
PROFILES = ("arvectum-it", "arvectum-it-223")


class Queue:
    def __init__(self, root, states, *, notices=(), rejected=()):
        self.root = root
        self.states = states
        self.notices = dict(notices)
        self.rejected = frozenset(rejected)

    def status(self, key):
        return {"status": self.states[key], "rejected_members": int(key in self.rejected)}

    def iter_documents(self, key, *, allow_partial, on_reject):
        if key.day > DAY:
            raise AssertionError("future source must not be read")
        if key in self.rejected:
            on_reject({"reason":"fixture_bad_member"})
        yield from self.notices.get(key, ())


def replay(tmp_path, queue, keys):
    root = tmp_path.resolve()
    root.chmod(0o700)
    out = root / "projected"
    report = export_screened(queue, keys, PROFILES, now=NOW, output=out)
    assert json.loads((out / "REPORT.json").read_bytes()) == report
    assert not report["current_market_complete"]
    assert (out / "REPORT.json").stat().st_mode & 0o777 == 0o600
    return report, report["profile_coverage"]["profiles"]


def test_observed_pilot_zero_does_not_invent_223_empty(tmp_path):
    q=Queue(tmp_path.resolve()/"queue", {A:"VERIFIED", B:"MISSING"})
    report, profiles = replay(tmp_path, q, (A,B))
    assert report["status"]=="PARTIAL_OR_REVIEW"
    assert profiles["arvectum-it"]["state"]=="OBSERVED_SCOPE_ONLY"
    assert profiles["arvectum-it"]["counts"]["screened"]==0
    assert profiles["arvectum-it-223"]["state"]=="INCOMPLETE_SCOPE"
    assert profiles["arvectum-it-223"]["counts"] is None


def test_law_not_planned_or_future_never_gets_a_count(tmp_path):
    future=SliceKey("PRIZ","77",DAY+timedelta(days=1))
    q=Queue(tmp_path.resolve()/"queue", {A:"VERIFIED",future:"MISSING"})
    _, p = replay(tmp_path, q,(A,future))
    assert p["arvectum-it"]["state"]=="INCOMPLETE_SCOPE"
    assert (p["arvectum-it"]["planned_cells"],p["arvectum-it"]["verified_cells"]) == (2,1)
    assert p["arvectum-it-223"]["state"]=="UNOBSERVED"
    assert p["arvectum-it"]["counts"] is p["arvectum-it-223"]["counts"] is None


def test_member_reject_preserves_other_law_and_global_partial(tmp_path):
    q=Queue(tmp_path.resolve()/"queue", {A:"VERIFIED",B:"VERIFIED"}, rejected=(A,))
    report,p=replay(tmp_path,q,(A,B))
    assert report["status"]=="PARTIAL_OR_REVIEW"
    assert p["arvectum-it"]["rejected_members"]==1 and p["arvectum-it"]["counts"] is None
    assert p["arvectum-it-223"]["state"]=="OBSERVED_SCOPE_ONLY"


def test_revision_conflict_holds_only_affected_profile(tmp_path):
    a = Notice("44fz","0123456789012345678",1,"fixture","2026-12-26",NOW,None,None,None,"a"*64,"a.xml","b"*64)
    b = Notice("44fz",a.registry,1,"other fixture","2026-12-26",NOW,None,None,None,"a"*64,"b.xml","c"*64)
    q=Queue(tmp_path.resolve()/"queue", {A:"VERIFIED",B:"VERIFIED"}, notices=((A,(a,b)),))
    report,p=replay(tmp_path,q,(A,B))
    assert report["revision_holds"]==1
    assert p["arvectum-it"]["revision_holds"]==1 and p["arvectum-it"]["counts"] is None
    assert p["arvectum-it-223"]["state"]=="OBSERVED_SCOPE_ONLY"


def test_fair_order_prefers_unserved_law_before_another_large_resume():
    a2 = SliceKey("PRIZ","78",DAY,"epNotificationEF2020")
    b2 = SliceKey("RI223","78",DAY,"purchaseNotice")
    states={A:{"status":"PENDING","verified":8},a2:{"status":"MISSING"},
            B:{"status":"MISSING"},b2:{"status":"MISSING"}}
    order=fair_closed_order([A,a2,B,b2],states,["77","78"])
    assert order[0]==B and set(order)==set(states)


def test_fair_order_prioritizes_older_day_then_resumes_inside_lane():
    old=SliceKey("RI223","78",DAY-timedelta(days=1))
    a2=SliceKey("PRIZ","78",DAY,"epNotificationEF2020")
    states={A:{"status":"MISSING"},a2:{"status":"READY"},old:{"status":"MISSING"}}
    assert fair_closed_order([A,a2,old],states,["77","78"])==[old,a2,A]


def test_invalid_durable_counter_cannot_enable_another_cell():
    with pytest.raises(RuntimeError,match="fair_progress_shape"):
        fair_closed_order([A],{A:{"status":"PENDING","review":True}},["77"])
