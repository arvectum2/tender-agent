"""Synthetic cross-channel and restart controls at existing stage queue seam."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from test_research_stage_queue import discover_bytes, discovery, make_receipt

from scripts.research import eis_stage_admission as access
from scripts.research.stage_queue import JobSpec, Lane, QueueStore, Stage
from src.tender_research.eis_access import AccessReason, observe

NOW = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
A = "a" * 64
B = "b" * 64


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    now = [NOW]
    monkeypatch.setattr(access, "clock", lambda: now[0])
    return QueueStore(tmp_path / "queue.db"), now


def add(q, n=1, lane=Lane.FRESH):
    return q.enqueue(JobSpec("eis", "44fz", Stage.DISCOVER, None, f"{n:064x}", B), lane)


def claim(q, channel="public_http", lane=Lane.FRESH, stage=Stage.DISCOVER):
    access_stage = "listing" if channel == "soap" else "search"
    return q.claim(lane, stage, "eis", channel=channel, access_stage=access_stage)


def observation(reason, channel, now, status=None, delay=None, stage="search"):
    data = observe(reason, channel=channel, stage=stage, status=status)
    data["observed_at_utc"] = now.isoformat()
    data["retry_not_before_utc"] = (
        None if delay is None else (now + timedelta(seconds=delay)).isoformat()
    )
    return data


@pytest.mark.parametrize(
    "reason,status",
    [
        (AccessReason.HTTP_429, 429),
        (AccessReason.HTTP_503, 503),
        (AccessReason.TIMEOUT, None),
        (AccessReason.TRANSPORT, None),
    ],
)
def test_retry_after_reopen_and_same_channel_only(ledger, reason, status):
    q, now = ledger
    j = add(q)
    other = add(q, 2, Lane.HISTORY)
    attempt = claim(q)
    r = q.access_failed(
        j, attempt["attempt"], observation(reason, "public_http", NOW, status, 300)
    )
    assert (
        r["status"] == "queued"
        and r["not_before"] == (NOW + timedelta(seconds=300)).isoformat()
    )
    q = QueueStore(q.path)
    now[0] += timedelta(seconds=299)
    assert claim(q) is None and claim(q, "browser", Lane.HISTORY) is None
    assert q.get(j)["status"] == "queued" and q.get(other)["status"] == "queued"
    now[0] += timedelta(seconds=1)
    assert claim(q, "browser") is None
    assert claim(q, "soap", Lane.HISTORY) is None
    r = claim(q)
    assert (
        r["job_id"] == j
        and r["attempt"] != attempt["attempt"]
        and r["access_attempts"] == 2
    )
    with pytest.raises(ValueError):
        q.access_failed(
            j, attempt["attempt"], observation(reason, "public_http", now[0], status)
        )
    assert claim(q, "soap", Lane.HISTORY) is None
    body = discover_bytes("0123456789012345678")
    receipt = make_receipt(q, j, body, members=("0123456789012345678",))
    assert q.complete(j, r["attempt"], receipt, body) == receipt.sha256
    assert claim(q, "soap", Lane.HISTORY)["job_id"] == other
    with q.transaction() as db:
        f = db.execute("SELECT * FROM eis_access_failures").fetchone()
        assert (
            f["attempt"] == attempt["attempt"]
            and json.loads(f["observation"])["reason"] == reason.value
        )


@pytest.mark.parametrize(
    "reason,status",
    [
        (AccessReason.HTTP_403, 403),
        (AccessReason.CAPTCHA, 200),
        (AccessReason.ANUBIS, 403),
        (AccessReason.TLS, None),
        (AccessReason.UNEXPECTED_HTML, 200),
        (AccessReason.HTTP_OTHER, 404),
    ],
)
def test_refusal_persists_stop_and_pending(ledger, reason, status):
    q, now = ledger
    j = add(q)
    other = add(q, 2, Lane.HISTORY)
    r = claim(q)
    assert (
        q.access_failed(
            j, r["attempt"], observation(reason, "public_http", NOW, status)
        )["status"]
        == "review"
    )
    q = QueueStore(q.path)
    now[0] += timedelta(days=365)
    assert q.get(j)["status"] == "review" and q.get(other)["status"] == "queued"
    assert claim(q, "browser", Lane.HISTORY) is None and claim(q, "soap") is None
    # Unrelated source remains available.
    g = q.enqueue(discovery(), Lane.FRESH)
    assert q.claim(Lane.FRESH, Stage.DISCOVER, "etp_gpb")["job_id"] == g
    body = discover_bytes(empty=True)
    with pytest.raises(ValueError):
        q.complete(
            j,
            r["attempt"],
            make_receipt(q, j, body, members=(), explicit_empty=True),
            body,
        )


def test_finite_attempts_and_no_reset_by_reenqueue(ledger):
    q, now = ledger
    j = add(q)
    add(q, 2, Lane.HISTORY)
    for i, delay in enumerate((60, 120, None), 1):
        row = claim(q)
        assert row["access_attempts"] == i
        r = q.access_failed(
            j,
            row["attempt"],
            observation(AccessReason.HTTP_429, "public_http", now[0], 429, 1),
        )
        if delay is not None:
            assert r["not_before"] == (now[0] + timedelta(seconds=delay)).isoformat()
            now[0] += timedelta(seconds=delay)
        q = QueueStore(q.path)
        assert add(q) == j
    assert r["status"] == "review" and claim(q, "browser", Lane.HISTORY) is None
    with q.transaction() as db:
        assert db.execute("SELECT count(*) FROM eis_access_failures").fetchone()[0] == 3


def test_concurrent_claim_cross_lane_channel(ledger):
    q, _now = ledger
    for i in range(10):
        add(q, i + 1, Lane.FRESH if i % 2 else Lane.HISTORY)
    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = list(
            pool.map(
                lambda i: claim(
                    QueueStore(q.path),
                    ("public_http", "browser", "soap")[i % 3],
                    Lane.FRESH if i % 2 else Lane.HISTORY,
                ),
                range(16),
            )
        )
    assert sum(r is not None for r in rows) == 1
    running = next(r for r in rows if r is not None)
    q.reconcile_interrupted(running["job_id"], running["attempt"])
    q = QueueStore(q.path)
    assert (
        claim(q, "soap", Lane.FRESH) is None
        and claim(q, "browser", Lane.HISTORY) is None
    )


@pytest.mark.parametrize(
    "change",
    [
        {"channel": "browser"},
        {"stage": "attachment"},
        {"schema": True},
        {"reason": "secret"},
        {"http_status": 403},
        {"absence_proven": True},
        {"automatic_fallback_allowed": True},
        {"body_sha256": "invalid"},
        {"retry_not_before_utc": "not-date"},
        {"observed_at_utc": (NOW - timedelta(seconds=1)).isoformat()},
        {"observed_at_utc": (NOW + timedelta(seconds=1)).isoformat()},
        {"secret": "raw"},
    ],
)
def test_malformed_observation_keeps_uncertain_inflight(ledger, change):
    q, _now = ledger
    j = add(q)
    add(q, 2, Lane.HISTORY)
    r = claim(q)
    obs = observation(AccessReason.HTTP_429, "public_http", NOW, 429)
    obs.update(change)
    with pytest.raises(ValueError):
        q.access_failed(j, r["attempt"], obs)
    assert q.get(j)["status"] == "running" and claim(q, "soap", Lane.HISTORY) is None
    with q.transaction() as db:
        assert db.execute("SELECT count(*) FROM eis_access_failures").fetchone()[0] == 0


def test_clock_rollback_and_missing_gate_fail_closed(ledger):
    q, now = ledger
    add(q)
    assert claim(q)
    now[0] -= timedelta(seconds=1)
    with pytest.raises(ValueError, match="rollback"):
        claim(q)
    with q.transaction() as db:
        db.execute("DELETE FROM eis_access_gate")
    with pytest.raises(ValueError, match="missing"):
        QueueStore(q.path)


def test_channel_required_and_legacy_running_stops(ledger):
    q, _now = ledger
    j = add(q)
    with pytest.raises(ValueError):
        q.claim(Lane.FRESH, Stage.DISCOVER, "eis")
    with q.transaction() as db:
        db.execute(
            "UPDATE jobs SET status='running',attempt='legacy' WHERE job_id=?", (j,)
        )
    q = QueueStore(q.path)
    add(q, 2, Lane.HISTORY)
    assert claim(q, "soap", Lane.HISTORY) is None


def test_bound_stage_cannot_switch_and_other_stages_wait(ledger):
    q, now = ledger
    number = "0123456789012345678"
    j = add(q)
    first = claim(q)
    payload = discover_bytes(number)
    digest = q.complete(
        j, first["attempt"], make_receipt(q, j, payload, members=(number,)), payload
    )
    d = q.enqueue(
        JobSpec("eis", "44fz", Stage.DETAIL, number, A, digest), Lane.FRESH, parent_id=j
    )
    other = add(q, 2, Lane.HISTORY)
    row = q.claim(
        Lane.FRESH, Stage.DETAIL, "eis", channel="public_http", access_stage="inventory"
    )
    assert row["job_id"] == d and row["access_stage"] == "inventory"
    with pytest.raises(ValueError, match="scope"):
        q.access_failed(
            d,
            row["attempt"],
            observation(AccessReason.HTTP_429, "public_http", NOW, 429, stage="card"),
        )
    q.access_failed(
        d,
        row["attempt"],
        observation(AccessReason.HTTP_429, "public_http", NOW, 429, stage="inventory"),
    )
    assert q.access_status()["cooldown"] and q.access_status()["retry_job_id"] == d
    now[0] += timedelta(seconds=60)
    q = QueueStore(q.path)
    assert not q.access_status()["cooldown"]
    assert claim(q, "soap", Lane.HISTORY) is None
    assert (
        q.claim(
            Lane.FRESH, Stage.DETAIL, "eis", channel="public_http", access_stage="card"
        )
        is None
    )
    row = q.claim(
        Lane.FRESH, Stage.DETAIL, "eis", channel="public_http", access_stage="inventory"
    )
    assert row["job_id"] == d
    payload = b"exact synthetic inventory"
    digest = q.complete(
        d, row["attempt"], make_receipt(q, d, payload, members=(number,)), payload
    )
    a = q.enqueue(
        JobSpec("eis", "44fz", Stage.ATTACHMENT, number, A, digest),
        Lane.FRESH,
        parent_id=d,
    )
    with pytest.raises(ValueError):
        q.claim(
            Lane.FRESH,
            Stage.ATTACHMENT,
            "eis",
            channel="browser",
            access_stage="attachment",
        )
    row = q.claim(
        Lane.FRESH, Stage.ATTACHMENT, "eis", channel="soap", access_stage="attachment"
    )
    assert row["job_id"] == a and q.access_status()["running_job_id"] == a
    q.access_failed(
        a,
        row["attempt"],
        observation(AccessReason.HTTP_503, "soap", now[0], 503, stage="attachment"),
    )
    now[0] += timedelta(seconds=60)
    assert claim(q, "soap", Lane.HISTORY) is None
    row = q.claim(
        Lane.FRESH, Stage.ATTACHMENT, "eis", channel="soap", access_stage="attachment"
    )
    payload = b"exact synthetic original"
    q.complete(
        a, row["attempt"], make_receipt(q, a, payload, members=(number,)), payload
    )
    assert q.access_status()["retry_job_id"] is None
    assert claim(q, "soap", Lane.HISTORY)["job_id"] == other


def test_retry_job_lane_promotion_and_no_aggregate_job_cap(ledger):
    q, now = ledger
    older = add(q, 1, Lane.FRESH)
    j = add(q, 2, Lane.HISTORY)
    row = claim(q, "soap", Lane.HISTORY)
    assert row["job_id"] == j
    q.access_failed(
        j,
        row["attempt"],
        observation(AccessReason.HTTP_429, "soap", NOW, 429, stage="listing"),
    )
    assert add(q, 2, Lane.FRESH) == j
    now[0] += timedelta(seconds=60)
    row = claim(q, "soap")
    assert row["job_id"] == j
    payload = discover_bytes("0123456789012345678")
    q.complete(
        j,
        row["attempt"],
        make_receipt(q, j, payload, members=("0123456789012345678",)),
        payload,
    )
    for i in range(3, 43):
        add(q, i)
    for i in range(41):
        row = claim(q)
        assert row is not None
        if i == 0:
            assert row["job_id"] == older
        jid = row["job_id"]
        q.complete(
            jid,
            row["attempt"],
            make_receipt(q, jid, payload, members=("0123456789012345678",)),
            payload,
        )
    assert claim(q) is None and not q.access_status()["stopped"]


def test_generic_review_stops_source_and_keeps_other_work(ledger):
    q, _now = ledger
    j = add(q)
    other = add(q, 2, Lane.HISTORY)
    row = claim(q)
    q.review(j, row["attempt"], "unclassified_failure")
    q = QueueStore(q.path)
    assert q.access_status()["stopped"] and q.get(other)["status"] == "queued"
    assert claim(q, "browser", Lane.HISTORY) is None


@pytest.mark.parametrize(
    "reason,status",
    [
        (AccessReason.TLS, 200),
        (AccessReason.TLS, 404),
        (AccessReason.HTTP_OTHER, None),
        (AccessReason.HTTP_OTHER, 200),
        (AccessReason.HTTP_OTHER, 403),
        (AccessReason.HTTP_OTHER, 429),
        (AccessReason.HTTP_OTHER, 503),
    ],
)
def test_contradictory_http_observation_no_mutation(ledger, reason, status):
    q, _now = ledger
    j = add(q)
    other = add(q, 2, Lane.HISTORY)
    row = claim(q)
    before = q.get(j)
    gate = q.access_status()
    with pytest.raises(ValueError, match="status mismatch"):
        q.access_failed(
            j, row["attempt"], observation(reason, "public_http", NOW, status)
        )
    assert (
        q.get(j) == before
        and q.access_status() == gate
        and q.get(other)["status"] == "queued"
    )
    with q.transaction() as db:
        assert db.execute("SELECT count(*) FROM eis_access_failures").fetchone()[0] == 0
    assert claim(q, "soap", Lane.HISTORY) is None


@pytest.mark.parametrize(
    "reason,status",
    [
        (AccessReason.TLS, None),
        (AccessReason.HTTP_OTHER, 204),
        (AccessReason.HTTP_OTHER, 404),
        (AccessReason.HTTP_OTHER, 502),
        (AccessReason.ANUBIS, 403),
        (AccessReason.CAPTCHA, 200),
    ],
)
def test_valid_nontransient_status_controls(ledger, reason, status):
    q, _now = ledger
    j = add(q)
    row = claim(q)
    r = q.access_failed(
        j, row["attempt"], observation(reason, "public_http", NOW, status)
    )
    assert r["status"] == "review" and q.access_status()["stopped"]
    with q.transaction() as db:
        record = db.execute("SELECT observation FROM eis_access_failures").fetchone()
        assert json.loads(record[0])["http_status"] == status
