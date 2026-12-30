import json
from datetime import UTC, datetime

import pytest

from src.modules.daily_tender_run.soap_discovery import queue_runner
from src.modules.daily_tender_run.soap_discovery.failure import Failure, FailureHold
from src.modules.daily_tender_run.soap_discovery.resumable import CollectionHold, ident
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

from .test_full_queue import NOW, K, Source, setup  # noqa: F401


def capture(q, key, t):
    return q.batch(K, t, key_file=key, clock=lambda: NOW, batch_size=2)


def scope(q, indices):
    sha = digest((q._cell(K) / "listing-v2.json").read_bytes())
    return {"slice": ident(K), "listing_sha256": sha, "indices": indices}


def exact(q, key, t, grant):
    return q.batch(
        K,
        t,
        key_file=key,
        clock=lambda: NOW,
        batch_size=len(grant["indices"]),
        archive_only=grant,
    )


def test_existing_listing_only_next_exact_gets(setup):  # noqa: F811
    q, key = setup
    t = Source(n=8, documents=2)
    capture(q, key, t)
    calls = list(t.calls)
    g = scope(q, [3, 4])
    r = exact(q, key, t, g)
    assert t.calls == calls + list(t.urls[2:4])
    assert (r["verified"], r["pending"], r["documents"]) == (4, 4, 8)
    with pytest.raises(CollectionHold, match="archive_only_pending_changed"):
        exact(q, key, t, g)
    assert t.calls == calls + list(t.urls[2:4])
    with pytest.raises(CollectionHold, match="archive_only_scope"):
        exact(q, key, t, scope(q, [5, 6]) | {"listing_sha256": "a" * 64})
    assert t.calls.count("LIST") == 1


def test_missing_cell_never_lists(setup):  # noqa: F811
    q, key = setup
    t = Source(n=8)
    with pytest.raises(CollectionHold, match="archive_only_existing_listing_required"):
        exact(
            q,
            key,
            t,
            {"slice": ident(K), "listing_sha256": "a" * 64, "indices": [1, 2]},
        )
    assert t.calls == []


def test_archive_only_stops_after_first_recorded_expiry(setup):  # noqa: F811
    q, key = setup
    t = Source(n=8, documents=2)
    capture(q, key, t)
    before = list(t.calls)

    def expired(url, cap):
        t.calls.append(url)
        raise FailureHold(Failure.DOWNLOAD_URL_GONE)

    t.download = expired
    r = exact(q, key, t, scope(q, [3, 4]))
    assert t.calls == before + [t.urls[2]]
    assert r["expired_links"] == 1 and r["verified"] == 2


def test_child_parser_combines_exact_scope_and_cutoff(monkeypatch):
    calls = []
    monkeypatch.setattr(queue_runner, "worker", lambda *a, **kw: calls.append((a, kw)))
    cutoff = datetime(2026, 12, 30, 19, 59, tzinfo=UTC)
    grant = {
        "slice": "PRIZ-2026-12-29-77",
        "listing_sha256": "a" * 64,
        "indices": [3, 4],
    }
    extra = "archive-only=" + json.dumps(
        {"scope": grant, "cutoff": cutoff.isoformat()},
        sort_keys=True,
        separators=(",", ":"),
    )
    args = [
        "/fixture",
        "PRIZ",
        "77",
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
        extra,
        "4",
    ]
    assert queue_runner.main(args) == 0 and calls[0][1] == {
        "provider_cutoff": cutoff,
        "archive_only": grant,
    }
    assert calls[0][0][6] == 4
    bad = extra.replace('"indices":[3,4]', '"indices":[4,3]')
    assert queue_runner.main(args[:-2] + [bad, "4"]) == int(Failure.ADMISSION_REJECTED)
    assert len(calls) == 1


def test_real_stock_popen_selects_existing_cell_not_fair_first(tmp_path, monkeypatch):
    import os
    from datetime import UTC, datetime, timedelta

    from src.modules.daily_tender_run.soap_discovery.full_queue import FullQueue
    from src.modules.daily_tender_run.soap_discovery.resumable import js, put

    from .test_admission_cli_chain import HOOK, SOURCE, write_fixture_hook
    from .test_runner import gov

    root = tmp_path.resolve() / "queue"
    root.mkdir(mode=0o700)
    (root / "scratch").mkdir(mode=0o700)
    q = FullQueue.create(root / "store")
    put(root / "cycle.lock", b"")
    keys = tmp_path.resolve() / "keys"
    keys.mkdir(mode=0o700)
    key = keys / "queue-key"
    put(key, b"Q" * 32)
    t = Source(n=8, documents=2)
    capture(q, key, t)
    raw = js(
        {
            "schema": 2,
            "first_day": K.day.isoformat(),
            "last_day": K.day.isoformat(),
            "regions": ["77", "78"],
            "document_types": ["epNotificationEF2020"],
        }
    )
    put(root / "plan.json", raw)
    now = datetime.now(UTC)
    g = tmp_path.resolve() / "gov"
    put(g, gov(checked_at_utc=now.isoformat()))
    hook = tmp_path.resolve() / "hook"
    hook.mkdir(mode=0o700)
    code = HOOK.replace(
        "        return settings.ZakupkiSoapSettings(",
        "        raise RuntimeError('fixture denied settings before GET')\n        return settings.ZakupkiSoapSettings(",
        1,
    )
    write_fixture_hook(hook, code)
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join((str(hook), str(SOURCE))))
    monkeypatch.setenv("SOAP_TEST_ROOT", str(root))
    monkeypatch.setenv("SOAP_TEST_DAY", K.day.isoformat())
    selected = []

    def guard(_fresh, k):
        selected.append(k)
        return k == K

    result = queue_runner.tick(
        root,
        digest(raw),
        collect=True,
        key_file=key,
        governor_path=g,
        batch_size=2,
        before_dispatch=guard,
        provider_cutoff=now + timedelta(seconds=30),
        archive_only=scope(q, [3, 4]),
    )
    assert selected == [K]
    assert result["cycle"]["reason"] == "SETTINGS_REJECTED"
    calls = [
        json.loads(l)["kind"] for l in (hook / "calls.jsonl").read_text().splitlines()
    ]
    assert calls == ["settings"]
    assert q.status(K, now=NOW)["verified"] == 2
    assert not (q._cell(K) / "archive-00000003.intent").exists()


def test_declared_expiry_unknown_or_explicit_no_raw_values():
    from scripts.ops import run_dtr_archive_only as c

    assert c.declared_expiries("https://int.zakupki.gov.ru/a?token=synthetic") == []
    assert c.declared_expiries("https://int.zakupki.gov.ru/a?Expires=1798659000")
    with pytest.raises(CollectionHold, match="archive_expiry_ambiguous"):
        c.declared_expiries(
            "https://int.zakupki.gov.ru/a?Expires=bad&Expires=1798659000"
        )


@pytest.mark.parametrize("fail", [False, True])
def test_controller_three_bounded_batches_or_stop_first_error(
    tmp_path, monkeypatch, fail
):
    from contextlib import nullcontext
    from datetime import UTC, datetime

    from scripts.ops import run_dtr_archive_only as c
    from src.modules.daily_tender_run.soap_discovery.resumable import js, put

    now = datetime(2026, 12, 30, 19, 45, tzinfo=UTC)
    control = tmp_path.resolve()
    control.chmod(0o700)
    plan = control / "PLAN.json"
    put(plan, b"fixture plan")
    v = {
        "plan_sha256": "a" * 64,
        "verified_receipts": {"1": "1" * 64, "2": "2" * 64},
        "deadline_utc": "2026-12-30T20:37:30+00:00",
    }
    prior = {"key": str(control / "unused"), "governor": str(control / "unused-gov")}
    monkeypatch.setattr(c, "read_plan", lambda *_: v)
    monkeypatch.setattr(
        c, "observed_context", lambda *_: (control, control, prior, None, None)
    )
    monkeypatch.setattr(c, "pilot_lock", lambda _: nullcontext())
    monkeypatch.setattr(c, "cycle_lock", lambda _: nullcontext())
    monkeypatch.setattr(c, "capacity", lambda *_: 2)
    monkeypatch.setattr(
        c.finite_successor, "verify_sealed_source", lambda *_a, **_kw: None
    )
    pending = list(c.INDICES)
    verified = {"1": "1" * 64, "2": "2" * 64}

    def current(_v, _root, _p, expected_pending, **kw):
        if expected_pending != pending:
            raise CollectionHold("fixture mismatch")
        assert all(
            verified.get(str(i)) == sha for i, sha in kw["prior_verified"].items()
        )
        return {
            "pending": list(pending),
            "verified": dict(verified),
            "state": "PENDING" if pending else "VERIFIED",
            "documents": len(verified) * 100,
            "expiry": [],
        }

    monkeypatch.setattr(c, "current", current)

    def view(*_a, **_kw):
        return {
            "cells": [
                {
                    "slice": c.CELL,
                    "status": "PENDING" if pending else "VERIFIED",
                    "verified": len(verified),
                    "pending": len(pending),
                    "review": 0,
                }
            ]
        }, []

    monkeypatch.setattr(c, "inspect", view)
    # Avoid a real GenerationQueue; controller never accesses transport in fixture.
    monkeypatch.setattr(c, "GenerationQueue", lambda _: None)

    def report(*_a, destination, **_kw):
        destination.mkdir()
        put(destination / "REPORT.json", b"synthetic report")
        return {"active_shortlist": {"sha256": "b" * 64}}

    monkeypatch.setattr(c, "history_export", report)
    raw = js(c.approval_value(v, "p" * 64, "s" * 64))
    put(control / "ARCHIVE-ONLY-ADMISSION.json", raw)
    calls = []

    def fake(_root, _pin, **kw):
        grant = kw["archive_only"]
        assert grant["slice"] == c.CELL and grant["indices"] == pending[:2]
        assert (
            kw["batch_size"] == 2
            and kw["provider_cutoff"].isoformat() == v["deadline_utc"]
        )
        assert kw["before_dispatch"](view()[0], c.KEY)
        calls.append(list(grant["indices"]))
        if fail:
            return {"cycle": {"status": "HOLD", "reason": "DOWNLOAD_URL_GONE"}}
        for i in grant["indices"]:
            verified[str(i)] = str(i) * 64
        del pending[:2]
        return {"cycle": {"status": "PASS", "reason": None}}

    result = c.run(
        plan,
        "p" * 64,
        "s" * 64,
        approval_pin=digest(raw),
        execute=True,
        clock=lambda: now,
        worker=fake,
    )
    assert calls == ([[3, 4]] if fail else [[3, 4], [5, 6], [7, 8]])
    assert result["status"] == ("HOLD_BATCH_UNVERIFIED" if fail else "PASS")
    assert not result["new_listing_authorized"] and not result["scheduler_activation"]
    with pytest.raises(CollectionHold, match="archive_continuation_consumed"):
        c.run(
            plan,
            "p" * 64,
            "s" * 64,
            approval_pin=digest(raw),
            execute=True,
            clock=lambda: now,
            worker=fake,
        )


def test_real_stock_child_downloads_only_selected_pending_pair(tmp_path, monkeypatch):
    """Real subprocess, fake HTTPS responses, all real sockets denied."""
    import os
    from datetime import UTC, datetime, timedelta

    from src.modules.daily_tender_run.soap_discovery.full_queue import FullQueue
    from src.modules.daily_tender_run.soap_discovery.resumable import js, put

    from .test_admission_cli_chain import HOOK, SOURCE, write_fixture_hook
    from .test_runner import gov

    root = tmp_path.resolve() / "queue"
    root.mkdir(mode=0o700)
    (root / "scratch").mkdir(mode=0o700)
    q = FullQueue.create(root / "store")
    put(root / "cycle.lock", b"")
    keys = tmp_path.resolve() / "keys"
    keys.mkdir(mode=0o700)
    key = keys / "key"
    put(key, b"Q" * 32)
    now = datetime.now(UTC)
    t = Source(n=8, documents=2)
    q.batch(K, t, key_file=key, clock=lambda: now, batch_size=2)
    raw = js(
        {
            "schema": 2,
            "first_day": K.day.isoformat(),
            "last_day": K.day.isoformat(),
            "regions": ["77", "78"],
            "document_types": ["epNotificationEF2020"],
        }
    )
    put(root / "plan.json", raw)
    g = tmp_path.resolve() / "gov"
    put(g, gov(checked_at_utc=now.isoformat()))
    hook = tmp_path.resolve() / "hook"
    hook.mkdir(mode=0o700)
    for i in (2, 3):
        put(hook / f"{i}.zip", t.download(t.urls[i], 8 * 1024 * 1024))
    extra = """
    from src.modules.daily_tender_run.soap_discovery import streaming
    from urllib.parse import urlsplit
    class ArchiveResponse(ListingResponse):
        pass
    def archive_open(req,timeout):
        assert req.get_method()=='GET'
        name=Path(urlsplit(req.full_url).path).name
        assert name in ('2.zip','3.zip')
        record('GET');return ArchiveResponse(base/name)
    streaming.create_urllib_context=lambda url:(ssl.create_default_context(),None)
    streaming.build_opener=lambda *a,**kw:SimpleNamespace(open=archive_open)
"""
    code = HOOK.replace("except BaseException:\n", extra + "except BaseException:\n", 1)
    write_fixture_hook(hook, code)
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join((str(hook), str(SOURCE))))
    monkeypatch.setenv("SOAP_TEST_ROOT", str(root))
    monkeypatch.setenv("SOAP_TEST_DAY", K.day.isoformat())
    result = queue_runner.tick(
        root,
        digest(raw),
        collect=True,
        key_file=key,
        governor_path=g,
        batch_size=2,
        provider_cutoff=now + timedelta(seconds=30),
        archive_only=scope(q, [3, 4]),
    )
    assert result["cycle"]["status"] == "PASS"
    r = q.status(K)
    assert (r["verified"], r["pending"]) == (4, 4)
    calls = [
        json.loads(l)["kind"] for l in (hook / "calls.jsonl").read_text().splitlines()
    ]
    assert calls == ["settings", "GET", "GET"]


def test_copied_plan_cannot_replace_consumed_control_identity(tmp_path):
    import os
    import stat

    from scripts.ops import run_dtr_archive_only as c
    from src.modules.daily_tender_run.soap_discovery.resumable import js, put

    original = tmp_path.resolve() / "original"
    original.mkdir(mode=0o700)
    another = tmp_path.resolve() / "another"
    another.mkdir(mode=0o700)
    st = original.lstat()
    v = {
        "schema": "tender.dtr-archive-only-plan/1",
        "cell": c.CELL,
        "document_type": c.KEY.document_type,
        "indices": c.INDICES,
        "max_gets": 6,
        "max_per_tick": 2,
        "max_listing_posts": 0,
        "prior_terminal_sha256": c.PRIOR_TERMINAL,
        "listing_sha256": c.PRIOR_LISTING,
        "policy_sha256": c.PRIOR_SCOPE_POLICY,
        "control_path": str(original),
        "control_identity": [st.st_dev, st.st_ino, st.st_uid, stat.S_IMODE(st.st_mode)],
    }
    raw = js(v)
    put(original / "PLAN.json", raw)
    put(another / "PLAN.json", raw)
    put(original / "ARCHIVE-ONLY-CLAIM.json", b"already consumed")
    put(
        another / "ARCHIVE-ONLY-ADMISSION.json",
        b"same bytes cannot change plan address",
    )
    assert c.read_plan(original / "PLAN.json", digest(raw)) == v
    with pytest.raises(CollectionHold, match="archive_control_identity"):
        c.read_plan(another / "PLAN.json", digest(raw))
    assert os.path.lexists(original / "ARCHIVE-ONLY-CLAIM.json")
    assert not os.path.lexists(another / "ARCHIVE-ONLY-CLAIM.json")
