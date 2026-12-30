from datetime import UTC, datetime

import pytest

from scripts import run_dtr_soap_shadow as m
from src.modules.daily_tender_run.soap_discovery.full_queue import FullQueue
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    js,
    put,
)

from .test_runner import gov

NOW = datetime(2026, 12, 27, 12, tzinfo=UTC)


@pytest.fixture
def staged(tmp_path):
    p = tmp_path.resolve()
    q = p / "queue"
    q.mkdir(mode=0o700)
    (q / "scratch").mkdir(mode=0o700)
    FullQueue.create(q / "store")
    put(q / "cycle.lock", b"")
    home = p / "service"
    home.mkdir(mode=0o700)
    for name in ("journal", "reports"):
        (home / name).mkdir(mode=0o700)
    put(home / "pilot.lock", b"")
    raw = js(
        {
            "schema": 2,
            "first_day": "2026-12-27",
            "last_day": "2026-12-27",
            "regions": list(m.REGIONS),
            "document_types": list(m.DOCS),
        }
    )
    put(q / "plan.json", raw)
    g = p / "gov"
    put(g, gov(checked_at_utc=datetime.now(UTC).isoformat()))
    policy = home / "policy.json"
    data = js(
        {
            "queue_root": str(q),
            "reports_root": str(home / "reports"),
            "governor": str(g),
            "key": str(p / "key"),
            "history": [],
        }
    )
    put(policy, data)
    return q, home, policy, m.digest(data)


def test_dry_before_after_close_without_calls(staged):
    q, h, p, pin = staged

    def forbidden(*a, **kw):
        raise AssertionError("never uses worker")

    a = m.run(p, pin, now=NOW, executor=forbidden)
    assert a["coverage"]["states"] == {"NOT_DUE": 8}
    b = m.run(p, pin, now=datetime(2026, 12, 28, 9, tzinfo=UTC), executor=forbidden)
    assert b["coverage"]["states"] == {"MISSING": 8}
    assert b["history"] == {
        "historical_cells": 0,
        "new_due_cells": 8,
        "historical_documents": 0,
    }
    c = m.run(p, pin, now=datetime(2026, 12, 29, 9, tzinfo=UTC), executor=forbidden)
    assert c["plan_roll"]["mode"] == "DRY_RUN" and c["plan_roll"]["added_cells"] == 8
    assert not (q / "plan-history").exists() and not list((h / "journal").iterdir())
    assert not list((q / "store/cells").iterdir())


def test_unknown_previous_attempt_stops_before_any_network(staged):
    _q, h, p, pin = staged
    (h / "journal/tick-interrupted").mkdir(mode=0o700)

    def forbidden(*a, **kw):
        raise AssertionError("worker forbidden")

    assert (
        m.run(p, pin, collect=True, now=NOW, executor=forbidden)["status"]
        == "HOLD_PREVIOUS_INCOMPLETE_TICK"
    )
    put(h / "STOP", b"")
    assert (
        m.run(p, pin, collect=True, now=NOW, executor=forbidden)["status"]
        == "STOPPED_OWNER_OR_REVIEW"
    )


def test_scope_and_failure_denials(staged):
    q, _h, p, pin = staged
    for v in (
        "retry_ready",
        "retry_waiting",
        "generation_count",
        "expired_links",
        "refresh_ready",
        "local_pending",
        "review",
    ):
        assert m.unsafe({"status": "PENDING", v: 1})
    assert m.unsafe({"status": "PENDING", "distinct": 17})
    assert not m.unsafe({"status": "PENDING", "distinct": 16})
    with pytest.raises(CollectionHold):
        m.run(p, "0" * 64, now=NOW)
    plan = q / "plan.json"
    import json

    old = json.loads(plan.read_bytes())
    old["regions"] = ["77", "42"]
    plan.write_bytes(js(old))
    with pytest.raises(CollectionHold):
        m.run(p, pin, now=NOW)


def test_atomic_pointer_rejects_old_or_same_time_different_bytes(staged):
    _, home, _, _ = staged

    def pointer(obs, pub, report_hash="a" * 64):
        return js(
            {
                "schema": "tender.dtr-soap-owner-latest/1",
                "observed_at_utc": obs,
                "publication_utc": pub,
                "report_sha256": report_hash,
                "active_shortlist_sha256": "b" * 64,
            }
        )

    path = home / "latest.json"
    t0 = "2026-12-27T10:00:00+00:00"
    t1 = "2026-12-27T10:01:00+00:00"
    t2 = "2026-12-27T10:02:00+00:00"
    m.atomic_latest(path, pointer(t0, t1))
    with pytest.raises(CollectionHold):
        m.atomic_latest(path, pointer(t0, t2, "c" * 64))
    with pytest.raises(CollectionHold):
        m.atomic_latest(path, pointer(t1, t0))
    m.atomic_latest(path, pointer(t1, t2))
    assert path.read_bytes() == pointer(t1, t2)


def test_journal_requires_exact_private_intent_report_and_rows(staged):
    _, home, _, _ = staged
    t = "2026-12-27T12:00:00+00:00"
    name = "tick-2026-12-27T120000.000000+0000"
    d = home / "journal" / name
    d.mkdir(mode=0o700)
    out = home / "reports" / ("report-" + name)
    out.mkdir(mode=0o700)
    intent = js({"plan_sha256": "a" * 64, "at_utc": t})
    put(d / "intent.json", intent)
    report = js({"active_shortlist": {"sha256": m.digest(b""), "observed_at_utc": t}})
    put(out / "REPORT.json", report)
    put(out / "active-shortlist.jsonl", b"")
    proof = {
        "schema": "tender.dtr-soap-owner-latest/1",
        "status": "NO_WORK",
        "tick_intent_sha256": m.digest(intent),
        "plan_sha256": "a" * 64,
        "tick_at_utc": t,
        "report_dir": str(out),
        "report_sha256": m.digest(report),
        "active_shortlist_sha256": m.digest(b""),
        "observed_at_utc": t,
        "publication_utc": t,
    }
    assert not m.journal_complete(d, home / "reports", now=NOW)
    result = d / "result.json"
    put(result, js(proof))
    assert m.journal_complete(d, home / "reports", now=NOW)
    result.write_bytes(js(proof | {"plan_sha256": "b" * 64}))
    assert not m.journal_complete(d, home / "reports", now=NOW)
    result.write_bytes(js(proof))
    (out / "active-shortlist.jsonl").write_bytes(b"tamper")
    assert not m.journal_complete(d, home / "reports", now=NOW)
    result.unlink()
    result.symlink_to(out / "REPORT.json")
    assert not m.journal_complete(d, home / "reports", now=NOW)


def test_future_observation_blocks_before_mutation_or_dispatch(staged):
    q, home, p, pin = staged
    real_plan = (q / "plan.json").read_bytes()

    def forbidden(*a, **kw):
        raise AssertionError("clock regression reached worker")

    for name, schema in (
        ("attempt-status.json", "tender.dtr-soap-shadow-attempt/1"),
        ("latest.json", "tender.dtr-soap-owner-latest/1"),
    ):
        t = "2026-12-29T09:00:00+00:00"
        raw = js({"schema": schema, "observed_at_utc": t, "publication_utc": t})
        put(home / name, raw)
        stale = datetime(2026, 12, 28, 9, tzinfo=UTC)
        assert (
            m.run(p, pin, collect=True, now=stale, executor=forbidden)["status"]
            == "HOLD_CLOCK_OR_RECEIPT"
        )
        assert (q / "plan.json").read_bytes() == real_plan and (
            home / name
        ).read_bytes() == raw
        (home / name).unlink()


@pytest.mark.parametrize("enabled", [False, True])
def test_classified_timeout_backoff_is_opt_in_and_keeps_the_old_hold(
    staged, monkeypatch, enabled
):
    import json
    from datetime import timedelta
    from pathlib import Path

    from src.modules.daily_tender_run.soap_discovery.backlog import load_plan
    from src.modules.daily_tender_run.soap_discovery.failure import Failure, FailureHold
    from src.modules.daily_tender_run.soap_discovery.resumable import read

    q, home, policy, _ = staged
    clock = datetime(2026, 12, 28, 12, tzinfo=UTC)

    class TestClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock if tz is None else clock.astimezone(tz)

    monkeypatch.setattr(m, "datetime", TestClock)
    data = json.loads(policy.read_bytes())
    queue_parent = q.parent / "queues"
    queue_parent.mkdir(mode=0o700)
    q = q.rename(queue_parent / q.name)
    data["queue_root"] = str(q)
    if enabled:
        data["recovery_mode"] = "one-first-sealed-timeout"
    gov_path = Path(data["governor"])
    gov_path.write_bytes(gov(checked_at_utc=clock.isoformat()))
    keys = Path(data["key"]).parent / "keys"
    keys.mkdir(mode=0o700)
    key_file = keys / "file"
    put(key_file, b"f" * 32)
    data["key"] = str(key_file)
    raw = js(data)
    policy.write_bytes(raw)
    pin = m.digest(raw)
    plan = load_plan(q, m.digest(read(q / "plan.json", 16384)), full=True)
    k = plan.keys()[0]

    class KnownTimeout:
        def list(self, _):
            return "completed", ("https://int.zakupki.gov.ru/fixture.zip",)

        def download_to(self, _url, _path):
            raise FailureHold(Failure.DOWNLOAD_TIMEOUT)

    FullQueue(q / "store").batch(
        k, KnownTimeout(), key_file=key_file, clock=lambda: clock, batch_size=1
    )

    def forbidden(*a, **kw):
        raise AssertionError("waiting or held path attempted dispatch")

    result = m.run(policy, pin, now=clock, collect=True, executor=forbidden)
    assert result["status"] == ("PAUSED" if enabled else "HOLD_SOURCE_REVIEW")
    assert (home / "HOLD").exists() is not enabled
    if not enabled:
        data["recovery_mode"] = "one-first-sealed-timeout"
        raw = js(data)
        policy.write_bytes(raw)
        assert (
            m.run(
                policy,
                m.digest(raw),
                now=clock + timedelta(seconds=60),
                collect=True,
                executor=forbidden,
            )["status"]
            == "STOPPED_OWNER_OR_REVIEW"
        )
        return

    clock += timedelta(seconds=60)
    calls = []

    def exact_child(root, queue_pin, **kw):
        state, _eligible = m.inspect(
            root, queue_pin, m.GenerationQueue(root / "store"), clock
        )
        assert kw["batch_size"] == 1
        selected, claim = kw["first_timeout"]
        assert selected == k and len(claim) == 64
        assert kw["before_dispatch"](state, selected)
        assert not kw["before_dispatch"](state, plan.keys()[1])
        calls.append(selected)
        return state | {"cycle": {"status": "PAUSED"}}

    result = m.run(policy, pin, now=clock, collect=True, executor=exact_child)
    assert calls == [k] and result["status"] == "PAUSED"
    assert not (home / "HOLD").exists()


def test_finite_successor_dry_and_no_implicit_live_authority(staged):
    import json

    from src.modules.daily_tender_run.soap_discovery import finite_successor as fs

    q, home, policy, _ = staged
    oldhome = q.parent / "old-service"
    oldhome.mkdir(mode=0o700)
    oldq = q.parent / "oldqueue"
    oldq.mkdir(mode=0o700)
    oldreports = q.parent / "oldreports"
    oldreports.mkdir(mode=0o700)
    put(oldhome / "pilot.lock", b"")
    old = {
        "policy.json": js(
            {
                "queue_root": str(oldq),
                "reports_root": str(oldreports),
                "governor": json.loads(policy.read_bytes())["governor"],
            }
        ),
        "HOLD": b"old immutable hold",
        "latest.json": b"old immutable latest",
    }
    for filename, raw in old.items():
        put(oldhome / filename, raw)
    data = json.loads(policy.read_bytes())
    data["successor"] = {
        "schema": "tender.dtr-77-78-successor-20261229-30/1",
        "home": str(oldhome),
        "policy_sha256": m.digest(old["policy.json"]),
        "hold_sha256": m.digest(old["HOLD"]),
        "latest_sha256": m.digest(old["latest.json"]),
    }
    raw = js(data)
    policy.write_bytes(raw)
    pin = m.digest(raw)
    plan = json.loads((q / "plan.json").read_bytes())
    plan.update(
        first_day=fs.SUCCESSOR_START.isoformat(),
        last_day=fs.SUCCESSOR_START.isoformat(),
    )
    plan_raw = js(plan)
    (q / "plan.json").write_bytes(plan_raw)

    def forbid(*a, **kw):
        raise AssertionError("no vendor")

    now = datetime(2026, 12, 30, 22, tzinfo=UTC)
    r = m.run(policy, pin, now=now, executor=forbid)
    assert r["coverage"]["states"] == {"MISSING": 8}
    assert r["plan_roll"] is None and r["provider_calls"] == 0
    rollover = datetime(2026, 12, 31, 0, tzinfo=UTC)
    r = m.run(policy, pin, now=rollover, executor=forbid)
    assert r["plan_roll"]["added_cells"] == 8
    assert (q / "plan.json").read_bytes() == plan_raw
    with pytest.raises(CollectionHold, match="successor_admission_required"):
        m.run(policy, pin, now=rollover, collect=True, executor=forbid)
    assert not list((home / "journal").iterdir())
    assert not (home / "SUCCESSOR-ADMISSION.json").exists()
    assert all((oldhome / n).read_bytes() == v for n, v in old.items())
    (oldhome / "HOLD").write_bytes(b"changed")
    with pytest.raises(CollectionHold, match="successor_predecessor_changed"):
        m.run(policy, pin, now=rollover, executor=forbid)
