import json
from datetime import UTC, datetime, timedelta

import pytest

from scripts import run_dtr_soap_shadow as shadow
from src.modules.daily_tender_run.soap_discovery import finite_group as group
from src.modules.daily_tender_run.soap_discovery import finite_successor, queue_runner
from src.modules.daily_tender_run.soap_discovery.failure import Failure, FailureHold
from src.modules.daily_tender_run.soap_discovery.generations import GenerationQueue
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    js,
    put,
)

from .test_full_queue import NOW, K, Source, setup  # noqa: F401
from .test_runner import gov
from .test_scheduled_shadow import staged  # noqa: F401


def first(q, key, t):
    return q.batch(
        K, t, key_file=key, clock=lambda: NOW, batch_size=2, strict_first=True
    )


def test_group_first_halts_after_recorded_error(setup):  # noqa: F811
    q, key = setup
    t = Source(n=4, documents=2)

    def fail(url, _cap):
        t.calls.append(url)
        raise FailureHold(Failure.DOWNLOAD_TIMEOUT)

    t.download = fail
    with pytest.raises(FailureHold) as caught:
        first(q, key, t)
    assert caught.value.code is Failure.DOWNLOAD_TIMEOUT
    assert t.calls == ["LIST", t.urls[0]]
    with pytest.raises(CollectionHold, match="group_first_archive_or_review"):
        first(q, key, t)
    assert t.calls == ["LIST", t.urls[0]]


def test_group_over_limit_no_get(setup):  # noqa: F811
    q, key = setup
    t = Source(n=17, documents=2)
    with pytest.raises(CollectionHold, match="group_first_archive_or_review"):
        first(q, key, t)
    assert t.calls == ["LIST"]
    with pytest.raises(CollectionHold, match="group_first_archive_or_review"):
        first(q, key, t)
    assert t.calls == ["LIST"]


def test_strict_group_only_unattempted_and_no_relist(setup):  # noqa: F811
    q, key = setup
    t = Source(n=4, documents=2)
    g = GenerationQueue(q.root)

    def advance():
        return g.batch(
            K, t, key_file=key, clock=lambda: NOW, batch_size=2, strict_first=True
        )

    assert advance()["status"] == "PENDING"
    assert advance()["status"] == "VERIFIED"
    with pytest.raises(CollectionHold, match="group_first_no_relist"):
        advance()
    assert t.calls == ["LIST", *t.urls]


def test_actual_child_parser_group_flag(monkeypatch):
    calls = []
    monkeypatch.setattr(queue_runner, "worker", lambda *a, **kw: calls.append((a, kw)))
    args = [
        "/fixture",
        "PRIZ",
        "78",
        "2026-12-29",
        "epNotificationEF2020",
        "3",
        "pin",
        "/gov",
        "2",
        "1",
        "2",
        "11",
        "1",
        "/key",
        "2",
        "group-cutoff=" + group.CUTOFF.isoformat(),
        "4",
    ]
    assert queue_runner.main(args) == 0
    assert calls[0][0][6] == 4
    assert calls[0][1] == {"provider_cutoff": group.CUTOFF, "strict_first": True}
    assert queue_runner.main(args[:-2] + ["group-cutoff=invalid", "4"]) != 0
    assert len(calls) == 1


def test_group_canonical_home_and_no_regular_authority(tmp_path):
    old, other = tmp_path.resolve() / "old", tmp_path.resolve() / "other"
    for p in (old, other):
        p.mkdir(mode=0o700)
    assert group.identity(old) != group.identity(other)
    v = {"finite_group": {"home_identity": group.identity(old)}}
    with pytest.raises(CollectionHold, match="group_scope_identity"):
        group.validate(v, other)
    with pytest.raises(CollectionHold, match="group_separate_authority_only"):
        finite_successor.admission(v, old, "a" * 64, "b" * 64)


def test_cadence_and_lost_cell_hold(tmp_path):
    home = tmp_path.resolve()
    journal = home / "journal"
    journal.mkdir(mode=0o700)
    seed = {group.CELL: "a" * 64}
    assert group.prior_ledger(home, group.START, seed)
    with pytest.raises(CollectionHold, match="group_unrecorded_cell"):
        group.prior_ledger(home, group.START, seed | {"other": "b" * 64})
    tick = journal / "tick-fake"
    tick.mkdir(mode=0o700)
    raw = js(
        {
            "tick_at_utc": group.START.isoformat(),
            "finite_group_ledger": seed | {"other": "b" * 64},
        }
    )
    put(tick / "result.json", raw)
    put(home / "latest.json", raw)
    with pytest.raises(CollectionHold, match="group_started_evidence_changed"):
        group.prior_ledger(home, group.START + timedelta(minutes=30), seed)
    current = seed | {"other": "b" * 64}
    assert not group.prior_ledger(home, group.START + timedelta(minutes=29), current)
    assert group.prior_ledger(home, group.START + timedelta(minutes=30), current)


def test_group_shadow_pins_direct_cutoff_and_refuses_seed(staged, monkeypatch):  # noqa: F811
    q, home, policy, _ = staged

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return group.START if tz is None else group.START.astimezone(tz)

    monkeypatch.setattr(shadow, "datetime", Clock)
    monkeypatch.setattr(finite_successor, "predecessor", lambda p, home: None)
    monkeypatch.setattr(finite_successor, "preserved", lambda p, home: None)
    monkeypatch.setattr(group, "validate", lambda p, home: None)
    monkeypatch.setattr(group, "admission", lambda *a: None)
    v = json.loads(policy.read_bytes())
    qparent = q.parent / "queues"
    qparent.mkdir(mode=0o700)
    q = q.rename(qparent / q.name)
    v.update(
        finite_group={}, successor={}, recovery_mode="legacy-stop", queue_root=str(q)
    )
    key = home / "key"
    put(key, b"f" * 32)
    v["key"] = str(key)
    policy.write_bytes(js(v))
    pin = shadow.digest(policy.read_bytes())
    import pathlib

    pathlib.Path(v["governor"]).write_bytes(gov(checked_at_utc=group.START.isoformat()))
    p = q / "plan.json"
    plan = json.loads(p.read_bytes())
    plan.update(first_day="2026-12-29", last_day="2026-12-30")
    p.write_bytes(js(plan))
    from src.modules.daily_tender_run.soap_discovery.full_queue import FullQueue

    FullQueue(q / "store").batch(
        group.KEY,
        Source(n=1, documents=1),
        key_file=key,
        clock=lambda: group.START,
        batch_size=1,
    )
    calls = []

    def executor(root, queue_pin, **kw):
        state, eligible = shadow.inspect(
            root, queue_pin, shadow.GenerationQueue(root / "store"), group.START
        )
        assert kw["strict_first"] and kw["provider_cutoff"] == group.CUTOFF
        assert kw["batch_size"] == 2 and eligible
        assert kw["before_dispatch"](state, eligible[0])
        assert not kw["before_dispatch"](state, group.KEY)
        calls.append(eligible[0])
        return state | {"cycle": {"status": "PASS"}}

    result = shadow.run(
        policy,
        pin,
        collect=True,
        now=group.START,
        executor=executor,
        group_approval="x",
        group_source="y",
    )
    assert len(calls) == 1 and result["status"] == "PASS"
    assert set(result["finite_group_ledger"]) == {group.CELL}
    again = shadow.run(
        policy,
        pin,
        collect=True,
        now=group.START,
        executor=executor,
        group_approval="x",
        group_source="y",
    )
    assert again["status"] == "PAUSED_CADENCE" and len(calls) == 1


def test_group_real_child_reaches_denied_settings_without_source(tmp_path, monkeypatch):
    """Stock Popen, actual parser and child, synthetic clock window, no sockets."""
    import os

    from src.modules.daily_tender_run.soap_discovery.full_queue import FullQueue

    from .test_admission_cli_chain import HOOK, SOURCE, write_fixture_hook

    root = tmp_path.resolve() / "queue"
    root.mkdir(mode=0o700)
    (root / "scratch").mkdir(mode=0o700)
    FullQueue.create(root / "store")
    put(root / "cycle.lock", b"")
    keys = tmp_path.resolve() / "keys"
    keys.mkdir(mode=0o700)
    key = keys / "queue-key"
    put(key, b"Q" * 32)
    now = datetime.now(UTC)
    cutoff = now + timedelta(seconds=30)
    raw = js(
        {
            "schema": 2,
            "first_day": "2026-12-29",
            "last_day": "2026-12-29",
            "regions": ["78"],
            "document_types": ["epNotificationEF2020"],
        }
    )
    put(root / "plan.json", raw)
    gov_path = tmp_path.resolve() / "gov"
    put(gov_path, gov(checked_at_utc=now.isoformat()))
    hook = tmp_path.resolve() / "hook"
    hook.mkdir(mode=0o700)
    code = HOOK.replace(
        "        return settings.ZakupkiSoapSettings(",
        "        raise RuntimeError('fixture denied settings before provider')\n        return settings.ZakupkiSoapSettings(",
        1,
    )
    extra = """
    from datetime import UTC, datetime, timedelta, UTC
    from src.modules.daily_tender_run.soap_discovery import finite_group
    finite_group.START=datetime.now(UTC)-timedelta(minutes=1)
    finite_group.CUTOFF=datetime.fromisoformat(os.environ['GROUP_TEST_CUTOFF'])
    finite_group.PLAN_PIN=os.environ['GROUP_TEST_PLAN']
"""
    code = code.replace("except BaseException:\n", extra + "except BaseException:\n", 1)
    write_fixture_hook(hook, code)
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join((str(hook), str(SOURCE))))
    monkeypatch.setenv("SOAP_TEST_ROOT", str(root))
    monkeypatch.setenv("SOAP_TEST_DAY", "2026-12-29")
    monkeypatch.setenv("GROUP_TEST_CUTOFF", cutoff.isoformat())
    monkeypatch.setenv("GROUP_TEST_PLAN", shadow.digest(raw))
    result = queue_runner.tick(
        root,
        shadow.digest(raw),
        collect=True,
        key_file=key,
        governor_path=gov_path,
        provider_cutoff=cutoff,
        strict_first=True,
    )
    assert result["cycle"]["status"] == "HOLD"
    assert result["cycle"]["reason"] == "SETTINGS_REJECTED"
    calls = [
        json.loads(l)["kind"] for l in (hook / "calls.jsonl").read_text().splitlines()
    ]
    assert calls == ["settings"]
    assert not list((root / "store/cells").iterdir())


def test_strict_group_expiry_before_and_during_transport(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from src.modules.daily_tender_run.soap_discovery import streaming

    t = object.__new__(streaming.StreamingTransport)
    t.settings = SimpleNamespace(
        allowed_hosts=("int.zakupki.gov.ru",),
        user_agent="fixture",
        token_header_name="X-Fixture",
        token="synthetic",
    )
    t.provider_window = lambda: 30
    t.strict_first = True
    calls = []
    t.admit = lambda: calls.append("admit")
    t.space = lambda: True
    t.progress = lambda: None
    clock = [datetime(2026, 12, 31, 0, tzinfo=UTC)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0] if tz is None else clock[0].astimezone(tz)

    monkeypatch.setattr(streaming, "datetime", Clock)

    def fake_get(url, headers, path, **kw):
        calls.append("connected")
        clock[0] += timedelta(seconds=2)
        kw["provider_window"]()
        calls.append("sent")

    monkeypatch.setattr(streaming, "stream_get", fake_get)
    base = "https://int.zakupki.gov.ru/a.zip"
    with pytest.raises(FailureHold):
        t.download_to(base + "?expires=2026-12-30T23%3A59%3A59Z", tmp_path / "local")
    assert calls == []
    with pytest.raises(FailureHold):
        t.download_to(base + "?expires=2026-12-31T00%3A00%3A01Z", tmp_path / "local")
    assert calls == ["admit", "connected"]


@pytest.mark.parametrize("method", ["POST", "GET"])
def test_group_clock_regression_after_connection_before_bytes(
    tmp_path, monkeypatch, method
):
    """Actual urllib connection path: regression across child START denies bytes."""
    import http.client
    import ssl

    from src.modules.daily_tender_run.soap_discovery import soap_listing, streaming

    clock = [group.START + timedelta(seconds=1)]
    connected, sent, closed = [], [], []

    def window():
        return queue_runner.group_provider_window(
            group.CUTOFF, 20, wall_clock=lambda: clock[0], monotonic_clock=lambda: 10
        )

    class Socket:
        def settimeout(self, _):
            pass

        def sendall(self, data):
            sent.append(data)

        def close(self):
            closed.append(True)

    def connect(self):
        connected.append(True)
        self.sock = Socket()
        clock[0] = group.START - timedelta(microseconds=1)

    monkeypatch.setattr(http.client.HTTPSConnection, "connect", connect)
    mod = soap_listing if method == "POST" else streaming
    monkeypatch.setattr(
        mod, "create_urllib_context", lambda _: (ssl.create_default_context(), None)
    )
    url = "https://int.zakupki.gov.ru/a.zip"
    with pytest.raises(CollectionHold, match="admission_deadline"):
        if method == "POST":
            list(
                mod.stream_post(
                    url,
                    {},
                    b"fixture",
                    space=lambda: True,
                    progress=lambda: None,
                    provider_window=window,
                )
            )
        else:
            tmp_path.chmod(0o700)
            mod.stream_get(
                url,
                {},
                tmp_path / "a.part",
                space=lambda: True,
                progress=lambda: None,
                provider_window=window,
            )
    assert connected == [True] and sent == [] and closed


def test_group_rejects_nondormant_prior_candidate(tmp_path, monkeypatch):
    base = tmp_path.resolve()
    home, q, prior = base / "home", base / "q", base / "prior/home"
    for p in (home, q, prior.parent, prior, prior / "journal"):
        p.mkdir(mode=0o700)
    raw = js({"fixture": True})
    put(prior.parent / "MANIFEST.json", raw)
    monkeypatch.setattr(group, "R1_STAGE_PIN", shadow.digest(raw))
    policy = {
        "queue_root": str(q),
        "recovery_mode": "legacy-stop",
        "successor": {},
        "finite_group": {
            "schema": "tender.dtr-finite-group-policy/1",
            "home_identity": group.identity(home),
            "queue_identity": group.identity(q),
            "r5_home": "unused",
            "r2_control": "unused",
            "seed_manifest_sha256": "x",
            "prior_draft": {
                "home_identity": group.identity(prior),
                "manifest_sha256": shadow.digest(raw),
            },
        },
    }
    put(prior / "FINITE-GROUP-ADMISSION.json", b"fixture")
    with pytest.raises(CollectionHold, match="group_prior_draft_not_dormant"):
        group.validate(policy, home)
