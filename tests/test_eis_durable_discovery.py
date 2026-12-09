"""Existing isolated ledger binds partial public search evidence, not authority."""

import hashlib
import sqlite3
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from test_research_stage_queue import discover_bytes, make_receipt

from scripts.research import eis_stage_admission as access
from scripts.research.stage_queue import JobSpec, Lane, QueueStore, Stage
from src.tender_research.config import TenderResearchConfig
from src.tender_research.eis_access import AccessReason, observe
from src.tender_research.providers.public_44fz_search import (
    PublicTenderSearchItem,
    PublicTenderSearchPage,
)
from src.tender_research.registry_discovery import RegistryNumberDiscovery

NOW = datetime(2026, 12, 9, 10, tzinfo=UTC)
SECRET = "synthetic-private-raw-metadata"


def number(law, n=1):
    return str(n).zfill(19 if law == "44fz" else 11)


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    now = [NOW]
    monkeypatch.setattr(access, "clock", lambda: now[0])
    return QueueStore(tmp_path / "queue.db"), now


def admit(q, law="44fz"):
    jid = q.enqueue(
        JobSpec("eis", law, Stage.DISCOVER, None, "a" * 64, "b" * 64), Lane.FRESH
    )
    row = q.claim(
        Lane.FRESH, Stage.DISCOVER, "eis", channel="public_http", access_stage="search"
    )
    assert row["job_id"] == jid
    return jid, row["attempt"]


def interrupted(monkeypatch, tmp_path, law, now, *, code=429, ids=(1, 2), typed=True):
    reason = AccessReason.HTTP_429 if code == 429 else AccessReason.HTTP_403
    obs = observe(reason, channel="public_http", stage="search", status=code)
    obs["observed_at_utc"] = now.isoformat()
    obs["retry_not_before_utc"] = (
        (now + timedelta(seconds=300)).isoformat() if code == 429 else None
    )
    d = RegistryNumberDiscovery(config=TenderResearchConfig(data_dir=str(tmp_path)))
    provider = d._public_provider if law == "44fz" else d._public_223fz_provider
    pages = [
        PublicTenderSearchPage(
            items=[
                PublicTenderSearchItem(
                    registry_number=number(law, n),
                    law_type=law,
                    raw={"private": SECRET},
                )
                for n in ids
            ],
            has_next=True,
        ),
        PublicTenderSearchPage(
            page=2,
            status="blocked",
            error=SECRET,
            access_failure=obs if typed else None,
        ),
    ]
    mock = Mock(return_value=pages)
    monkeypatch.setattr(provider, "search_pages", mock)
    result = d.discover(source=f"external_public_{law}", days_back=1, limit=100)
    mock.assert_called_once()
    assert result.coverage_incomplete
    return result


def snapshot(q):
    with q.transaction() as db:
        return "\n".join(db.iterdump())


@pytest.mark.parametrize("law", ["44fz", "223fz"])
@pytest.mark.parametrize("code", [429, 403])
def test_actual_result_durable_and_not_admission(
    ledger, monkeypatch, tmp_path, law, code
):
    q, now = ledger
    jid, attempt = admit(q, law)
    r = interrupted(monkeypatch, tmp_path, law, now[0], code=code, ids=(2, 1))
    outcome = q.record_discovery_interruption(jid, attempt, r)
    q = QueueStore(q.path)
    (receipt,) = q.discovery_interruptions(jid)
    assert receipt["pending_members"] == [number(law, 1), number(law, 2)]
    assert (
        receipt["receipt_sha256"] == outcome["interruption_sha256"]
        and outcome["pending_count"] == 2
    )
    assert (
        receipt["namespace"] == law
        and receipt["coverage_incomplete"] is True
        and receipt["absence_proven"] is False
    )
    assert receipt["attempt"] == attempt and receipt["attempt_number"] == 1
    assert receipt["recorded_at_utc"] == NOW.isoformat()
    with q.transaction() as db:
        failure = db.execute("SELECT observation FROM eis_access_failures").fetchone()[
            0
        ]
        assert (
            receipt["access_failure_sha256"]
            == hashlib.sha256(failure.encode()).hexdigest()
        )
    assert SECRET not in snapshot(q)
    assert q.get(jid)["receipt_sha256"] is None
    with pytest.raises(ValueError, match="completed input"):
        q.enqueue(
            JobSpec(
                "eis",
                law,
                Stage.DETAIL,
                number(law),
                "c" * 64,
                receipt["receipt_sha256"],
            ),
            Lane.FRESH,
            parent_id=jid,
        )
    other = q.enqueue(
        JobSpec("eis", law, Stage.DISCOVER, None, "d" * 64, "b" * 64), Lane.HISTORY
    )
    assert (
        q.claim(
            Lane.HISTORY,
            Stage.DISCOVER,
            "eis",
            channel="browser",
            access_stage="search",
        )
        is None
    )
    before = snapshot(q)
    with pytest.raises(ValueError):
        q.record_discovery_interruption(jid, attempt, r)
    assert snapshot(q) == before
    if code == 429:
        now[0] += timedelta(seconds=300)
        retry = q.claim(
            Lane.FRESH,
            Stage.DISCOVER,
            "eis",
            channel="public_http",
            access_stage="search",
        )
        assert retry["job_id"] == jid and retry["attempt"] != attempt
        rr = interrupted(monkeypatch, tmp_path, law, now[0], ids=(3,))
        q.record_discovery_interruption(jid, retry["attempt"], rr)
        q = QueueStore(q.path)
        assert [x["pending_members"] for x in q.discovery_interruptions(jid)] == [
            [number(law, 1), number(law, 2)],
            [number(law, 3)],
        ]
        now[0] += timedelta(seconds=300)
        final = q.claim(
            Lane.FRESH,
            Stage.DISCOVER,
            "eis",
            channel="public_http",
            access_stage="search",
        )
        body = discover_bytes(number(law, 3))
        done = make_receipt(q, jid, body, members=(number(law, 3),))
        q.complete(jid, final["attempt"], done, body)
        assert len(q.discovery_interruptions(jid)) == 2
        with pytest.raises(ValueError, match="completed input"):
            q.enqueue(
                JobSpec(
                    "eis", law, Stage.DETAIL, number(law, 1), "c" * 64, done.sha256
                ),
                Lane.FRESH,
                parent_id=jid,
            )
    else:
        now[0] += timedelta(days=1)
        assert q.access_status()["stopped"] and q.get(jid)["status"] == "review"
    assert q.get(other)["status"] == "queued"


def test_untyped_failure_is_durable_review_not_fabricated(
    ledger, monkeypatch, tmp_path
):
    q, now = ledger
    jid, attempt = admit(q)
    r = interrupted(monkeypatch, tmp_path, "44fz", now[0], typed=False)
    outcome = q.record_discovery_interruption(jid, attempt, r)
    q = QueueStore(q.path)
    (receipt,) = q.discovery_interruptions(jid)
    assert outcome["status"] == "review" and q.access_status()["stopped"]
    assert receipt["access_failure_sha256"] is None and receipt["pending_members"] == [
        number("44fz", 1),
        number("44fz", 2),
    ]
    with q.transaction() as db:
        assert db.execute("SELECT count(*) FROM eis_access_failures").fetchone()[0] == 0
    assert SECRET not in snapshot(q)


@pytest.mark.parametrize("typed", [True, False])
def test_failed_insert_rolls_back_gate_and_failure(
    ledger, monkeypatch, tmp_path, typed
):
    q, now = ledger
    jid, attempt = admit(q)
    r = interrupted(monkeypatch, tmp_path, "44fz", now[0], typed=typed)
    with q.transaction() as db:
        db.execute(
            "CREATE TRIGGER fail_witness BEFORE INSERT ON eis_discovery_interruptions BEGIN SELECT RAISE(ABORT, 'synthetic'); END"
        )
    before = snapshot(q)
    with pytest.raises(sqlite3.IntegrityError):
        q.record_discovery_interruption(jid, attempt, r)
    assert snapshot(q) == before and q.get(jid)["status"] == "running"
    assert not q.discovery_interruptions(jid)


@pytest.mark.parametrize(
    "change",
    [
        "wrong_law",
        "demo",
        "complete",
        "duplicate",
        "bad_id",
        "wrong_count",
        "wrong_channel",
        "bad_observation",
        "wrong_attempt",
    ],
)
def test_invalid_result_no_mutation(ledger, monkeypatch, tmp_path, change):
    q, now = ledger
    jid, attempt = admit(q)
    r = interrupted(monkeypatch, tmp_path, "44fz", now[0])
    if change == "wrong_law":
        r.numbers[0].law_type = "223fz"
    elif change == "demo":
        r.numbers[0].is_demo = True
    elif change == "complete":
        r.coverage_incomplete = False
    elif change == "duplicate":
        r.numbers = [r.numbers[0], r.numbers[0]]
    elif change == "bad_id":
        r.numbers[0].registry_number = SECRET
    elif change == "wrong_count":
        r.discovered_count = 1
    elif change == "wrong_channel":
        r.access_failures[0]["channel"] = "browser"
    elif change == "bad_observation":
        r.access_failures = [None]
    elif change == "wrong_attempt":
        attempt = "not-current"
    before = snapshot(q)
    with pytest.raises(ValueError):
        q.record_discovery_interruption(jid, attempt, r)
    assert snapshot(q) == before and q.get(jid)["status"] == "running"


def test_receipt_and_failure_tamper_rejected(ledger, monkeypatch, tmp_path):
    q, now = ledger
    jid, attempt = admit(q)
    q.record_discovery_interruption(
        jid, attempt, interrupted(monkeypatch, tmp_path, "44fz", now[0])
    )
    with q.transaction() as db:
        raw = db.execute(
            "SELECT receipt_json FROM eis_discovery_interruptions"
        ).fetchone()[0]
        db.execute("UPDATE eis_discovery_interruptions SET receipt_json='{}'")
    with pytest.raises(ValueError, match="hash mismatch"):
        q.discovery_interruptions(jid)
    with q.transaction() as db:
        db.execute("UPDATE eis_discovery_interruptions SET receipt_json=?", (raw,))
        db.execute("UPDATE eis_access_failures SET observation='{}'")
    with pytest.raises(ValueError, match="failure binding"):
        q.discovery_interruptions(jid)


@pytest.mark.parametrize("typed", [True, False])
def test_empty_pending_is_not_absence(ledger, monkeypatch, tmp_path, typed):
    q, now = ledger
    jid, attempt = admit(q)
    r = interrupted(monkeypatch, tmp_path, "44fz", now[0], typed=typed, ids=())
    result = q.record_discovery_interruption(jid, attempt, r)
    (receipt,) = QueueStore(q.path).discovery_interruptions(jid)
    assert result["pending_count"] == 0 and receipt["pending_members"] == []
    assert receipt["coverage_incomplete"] and receipt["absence_proven"] is False
    assert q.get(jid)["receipt_sha256"] is None


@pytest.mark.parametrize("channel,stage", [("browser", "search"), ("soap", "listing")])
def test_different_channel_admission_cannot_record_public_discovery(
    ledger, monkeypatch, tmp_path, channel, stage
):
    q, now = ledger
    jid = q.enqueue(
        JobSpec("eis", "44fz", Stage.DISCOVER, None, "a" * 64, "b" * 64), Lane.FRESH
    )
    row = q.claim(
        Lane.FRESH, Stage.DISCOVER, "eis", channel=channel, access_stage=stage
    )
    r = interrupted(monkeypatch, tmp_path, "44fz", now[0])
    before = snapshot(q)
    with pytest.raises(ValueError, match="attempt mismatch"):
        q.record_discovery_interruption(jid, row["attempt"], r)
    assert snapshot(q) == before and not q.discovery_interruptions(jid)


def test_old_ledger_schema_additive_migration(ledger, monkeypatch, tmp_path):
    q, now = ledger
    jid, attempt = admit(q)
    with q.transaction() as db:
        db.execute("DROP TABLE eis_discovery_interruptions")
    q = QueueStore(q.path)
    assert q.get(jid)["attempt"] == attempt and q.get(jid)["status"] == "running"
    assert not q.discovery_interruptions(jid)
    q.record_discovery_interruption(
        jid, attempt, interrupted(monkeypatch, tmp_path, "44fz", now[0])
    )
    assert len(QueueStore(q.path).discovery_interruptions(jid)) == 1
