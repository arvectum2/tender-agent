"""Synthetic exact admission only; no provider or production access."""

import io
import json
import tarfile
from datetime import UTC, datetime

import pytest

from scripts import run_dtr_soap_shadow as shadow
from scripts.ops import run_dtr_one_listing_trial as trial
from src.modules.daily_tender_run.soap_discovery import finite_successor as fs
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    ident,
    js,
    put,
)

from .test_runner import gov
from .test_scheduled_shadow import staged  # noqa: F401

NOW = datetime(2026, 12, 30, 12, tzinfo=UTC)


@pytest.fixture
def admitted(staged, monkeypatch):  # noqa: F811
    q, home, policy, _ = staged
    old = q.parent / "old-service"
    old.mkdir(mode=0o700)
    oq, ore = q.parent / "oldqueue", q.parent / "oldreports"
    oq.mkdir(mode=0o700)
    ore.mkdir(mode=0o700)
    put(old / "pilot.lock", b"")
    p = json.loads(policy.read_bytes())
    external_reports = q.parent.parent / (q.parent.name + "-external-reports")
    external_reports.mkdir(mode=0o700)
    p["reports_root"] = str(external_reports)
    (q.parent / "gov").write_bytes(gov(checked_at_utc=NOW.isoformat()))

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return NOW

    monkeypatch.setattr(shadow, "datetime", Clock)
    prev = {
        "policy.json": js(
            {"queue_root": str(oq), "reports_root": str(ore), "governor": p["governor"]}
        ),
        "HOLD": b"hold",
        "latest.json": b"latest",
    }
    for n, raw in prev.items():
        put(old / n, raw)
    p["successor"] = {
        "schema": "tender.dtr-77-78-successor-20261229-30/1",
        "home": str(old),
        "policy_sha256": shadow.digest(prev["policy.json"]),
        "hold_sha256": shadow.digest(prev["HOLD"]),
        "latest_sha256": shadow.digest(prev["latest.json"]),
    }
    policy.write_bytes(js(p))
    pin = shadow.digest(policy.read_bytes())
    plan = json.loads((q / "plan.json").read_bytes())
    plan.update(first_day="2026-12-29", last_day="2026-12-29")
    (q / "plan.json").write_bytes(js(plan))
    pp = shadow.digest((q / "plan.json").read_bytes())
    manifest = js({"files": {"home/policy.json": pin, "queues/queue/plan.json": pp}})
    put(home.parent / "MANIFEST.json", manifest)
    mp = shadow.digest(manifest)
    sp = "c" * 64

    def source_check(_root, value):
        if value != sp:
            raise CollectionHold("fixture_source_pin")

    monkeypatch.setattr(fs, "verify_sealed_source", source_check)
    raw = js(
        {
            "schema": "tender.dtr-one-listing-external-admission/2",
            "policy_sha256": pin,
            "predecessor_hold_sha256": p["successor"]["hold_sha256"],
            "plan_sha256": pp,
            "candidate_manifest_sha256": mp,
            "trial_source_manifest_sha256": sp,
            "scope": fs.ONE_LISTING_CELL,
            "document_type": fs.ONE_LISTING_DOC,
            "max_listing_posts": 1,
            "max_archive_gets": 2,
            "deadline_utc": fs.ONE_LISTING_CUTOFF.isoformat(),
            "scheduler_activation": False,
            "authority": "EXTERNALLY_REVIEWED_AND_OWNER_APPROVED_EXACT_ONE_LISTING_ONLY",
        }
    )
    put(home / "ONE-LISTING-ADMISSION.json", raw)
    grant = {
        "plan": pp,
        "finite_manifest": mp,
        "source_manifest": sp,
        "approval": shadow.digest(raw),
    }
    return q, home, policy, p, pin, grant, old, prev


def test_narrow_grant_never_authorizes_scheduled_successor(admitted):
    _, home, policy, p, pin, grant, _, _ = admitted
    assert fs.one_listing_admission(p, home, pin, grant, NOW) is None

    def no_source(*_a, **_kw):
        pytest.fail("scheduled source must not be called")

    with pytest.raises((CollectionHold, OSError)):
        shadow.run(
            policy,
            pin,
            now=NOW,
            collect=True,
            successor_approval=grant["approval"],
            executor=no_source,
        )
    assert not list((home / "journal").iterdir())
    assert not (home / "SUCCESSOR-ADMISSION.json").exists()
    put(
        home / "SUCCESSOR-ADMISSION.json",
        (home / "ONE-LISTING-ADMISSION.json").read_bytes(),
    )
    with pytest.raises(CollectionHold, match="successor_admission_scope"):
        shadow.run(
            policy,
            pin,
            now=NOW,
            collect=True,
            successor_approval=grant["approval"],
            executor=no_source,
        )
    with pytest.raises(CollectionHold, match="trial_narrow_scope"):
        fs.one_listing_admission(p, home, pin, grant, NOW)


@pytest.mark.parametrize(
    "field,value",
    [
        ("scope", "PRIZ-2026-12-29-78"),
        ("document_type", "epNotificationEZK2020"),
        ("scheduler_activation", True),
        ("max_archive_gets", 3),
        ("max_listing_posts", 2),
        ("authority", "EXTERNALLY_REVIEWED_AND_OWNER_APPROVED_EXACT_SUCCESSOR"),
    ],
)
def test_changed_scope_rejected(admitted, field, value):
    _, home, _, p, pin, grant, _, _ = admitted
    path = home / "ONE-LISTING-ADMISSION.json"
    receipt = json.loads(path.read_bytes())
    receipt[field] = value
    path.write_bytes(js(receipt))
    grant = grant | {"approval": shadow.digest(path.read_bytes())}
    with pytest.raises(CollectionHold, match="trial_external_approval_scope"):
        fs.one_listing_admission(p, home, pin, grant, NOW)


def test_exact_single_trial_claim_dispatch_terminal_and_replay(admitted):
    _q, home, policy, p, pin, grant, old, prev = admitted
    calls = []

    def fake(root, plan_pin, **kw):
        state, eligible = shadow.inspect(
            root, plan_pin, shadow.GenerationQueue(root / "store"), NOW
        )
        assert kw["provider_cutoff"] == fs.ONE_LISTING_CUTOFF
        assert kw["batch_size"] <= 2 and "first_timeout" not in kw
        assert kw["before_dispatch"](state, eligible[0])
        assert not kw["before_dispatch"](state, eligible[1])
        calls.append(ident(eligible[0]))
        return state | {"cycle": {"status": "PAUSED"}}

    assert fs.one_listing_admission(p, home, pin, grant, NOW) is None
    with pytest.raises((CollectionHold, OSError)):
        shadow.run(policy, pin, collect=True, now=NOW, one_listing=grant, executor=fake)
    result = trial.execute(
        policy,
        pin,
        manifest_pin=grant["finite_manifest"],
        source_manifest_pin=grant["source_manifest"],
        trial_approval=grant["approval"],
        collect=True,
        clock=lambda: NOW,
        worker=fake,
    )
    assert calls == [fs.ONE_LISTING_CELL]
    assert result["authority_scope"]["scheduler_activation"] is False
    assert result["authority_scope"]["max_listing_posts"] == 1
    assert result["authority_scope"]["max_archive_gets"] == 2
    assert all(
        (home / n).exists()
        for n in (
            "ONE-LISTING-CLAIM.json",
            "ONE-LISTING-DISPATCH.json",
            "ONE-LISTING-TERMINAL.json",
        )
    )
    assert not (home / "SUCCESSOR-ADMISSION.json").exists()
    assert all((old / n).read_bytes() == raw for n, raw in prev.items())
    with pytest.raises(CollectionHold, match="trial_previous_state"):
        trial.execute(
            policy,
            pin,
            manifest_pin=grant["finite_manifest"],
            source_manifest_pin=grant["source_manifest"],
            trial_approval=grant["approval"],
            collect=True,
            clock=lambda: NOW,
            worker=fake,
        )
    with pytest.raises(CollectionHold, match="trial_dispatch_already_consumed"):
        shadow.run(policy, pin, collect=True, now=NOW, one_listing=grant, executor=fake)
    assert len(calls) == 1


def test_source_tar_pins_actual_extracted_tree(tmp_path):
    tmp_path.chmod(0o700)
    source = tmp_path / "source"
    source.mkdir(mode=0o700)
    content = b"fixture source"
    (source / "f.py").write_bytes(content)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        info = tarfile.TarInfo("f.py")
        info.size = len(content)
        t.addfile(info, io.BytesIO(content))
    raw = buf.getvalue()
    put(tmp_path / "trial-source.tar", raw)
    manifest = js(
        {
            "schema": "tender.dtr-one-listing-proposal-package/3",
            "files": {"trial-source.tar": shadow.digest(raw)},
        }
    )
    put(tmp_path / "MANIFEST.json", manifest)
    pin = shadow.digest(manifest)
    fs.verify_sealed_source(source, pin)
    (source / "f.py").write_bytes(b"changed")
    with pytest.raises(CollectionHold, match="trial_source_file_pin"):
        fs.verify_sealed_source(source, pin)
    (source / "f.py").write_bytes(content)
    (source / "extra.py").write_bytes(b"extra")
    with pytest.raises(CollectionHold, match="trial_source_roster"):
        fs.verify_sealed_source(source, pin)


def test_cutoff_and_source_pin_fail_closed(admitted):
    _, home, policy, p, pin, grant, _, _ = admitted
    with pytest.raises(CollectionHold, match="trial_narrow_scope"):
        fs.one_listing_admission(p, home, pin, grant, fs.ONE_LISTING_CUTOFF)
    with pytest.raises(CollectionHold, match="fixture_source_pin"):
        fs.one_listing_admission(
            p, home, pin, grant | {"source_manifest": "d" * 64}, NOW
        )
    with pytest.raises(CollectionHold, match="trial_narrow_authority_only"):
        trial.execute(
            policy,
            pin,
            manifest_pin=grant["finite_manifest"],
            source_manifest_pin=grant["source_manifest"],
            trial_approval=grant["approval"],
            successor_approval="e" * 64,
            collect=True,
            clock=lambda: NOW,
        )
    assert not (home / "ONE-LISTING-CLAIM.json").exists()
    assert not (home / "ONE-LISTING-DISPATCH.json").exists()
    assert not list((home / "journal").iterdir())
