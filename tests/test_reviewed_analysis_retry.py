import hashlib
import json

import pytest

from scripts.ops.recover_daily_index import identity_digest, pending_journal
from scripts.ops.reviewed_analysis_retry import (
    load_review,
    reviewed_retry_journal,
    verify_failed_attempt,
)

REG = "0123456789012345678"
TARGET = {
    "run_id": "r",
    "registry_number": REG,
    "expected_deal_id": "d",
    "expected_source_fingerprint": "a" * 64,
}
OLD = "b" * 64
NEW = "c" * 64
RELEASE = "d" * 40


def write_private(p, data):
    p.write_bytes(data)
    p.chmod(0o600)
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return json.dumps(obj).encode()


@pytest.fixture
def case(tmp_path):
    root = tmp_path.resolve() / "journal"
    root.mkdir(mode=0o700)
    reviews = root / "reviewed-retries"
    reviews.mkdir(mode=0o700)
    reports = tmp_path.resolve() / "reports"
    reports.mkdir()
    evidence = b"Synthetic review fixture only"
    h = hashlib.sha256(evidence).hexdigest()
    write_private(reviews / (h + ".md"), evidence)
    events = [
        ("admitted", {"identity_sha256": OLD, "phase": "read_only_generation"}),
        ("analysis_started", {"verified_chunks": 235}),
        ("requires_review", {"reason": "attempt_not_verified"}),
    ]
    rows = [
        {"at": "2026-12-02T09:28:00+00:00", "event": e, "data": d} for e, d in events
    ]
    raw = b"".join(encode(r) + b"\n" for r in rows)
    previous = root / (REG + "-old.jsonl")
    prior_hash = write_private(previous, raw)
    receipt = {
        "schema": "reviewed_analysis_retry_v1",
        "verdict": "NO_WRITE_CONFIRMED",
        "target_sha256": identity_digest(TARGET),
        "previous_release": "e" * 40,
        "previous_plan_sha256": OLD,
        "previous_journal_sha256": prior_hash,
        "release": RELEASE,
        "plan_sha256": NEW,
        "verified_chunks": 235,
        "independent_review_sha256": h,
    }
    digest = hashlib.sha256(encode(receipt)).hexdigest()
    write_private(reviews / (digest + ".json"), encode(receipt))
    return root, reports, previous, raw, receipt, digest


def load(case):
    root, _, _, _, _, h = case
    return load_review(root, h, target=TARGET, release=RELEASE, plan_sha=NEW, count=235)


def invoke(case, review=None):
    root, reports, _, _, receipt, h = case
    return reviewed_retry_journal(
        root,
        REG,
        review_sha=h,
        review=review or receipt,
        previous_plan_sha=OLD,
        reports=reports,
    )


def test_exact_successor_consumes_authority_and_retains_old_bytes(case):
    root, _, previous, raw, receipt, h = case
    assert load(case) == receipt
    with pytest.raises(RuntimeError, match="independent reconciliation"):
        pending_journal(root, REG)
    with invoke(case, load(case)) as record:
        record("analysis_started", {"verified_chunks": 235})
        record("verified_batch", {"fixture": True})
    assert previous.read_bytes() == raw
    assert len(list(root.glob(REG + "-*.jsonl"))) == 2
    rows = [
        json.loads(l)
        for l in (root / (REG + "-" + h + ".jsonl")).read_text().splitlines()
    ]
    assert (
        rows[0]["data"]["previous_journal_sha256"] == receipt["previous_journal_sha256"]
    )
    assert rows[0]["data"]["reviewed_retry_sha256"] == h
    with pytest.raises(RuntimeError, match="already consumed"), invoke(case):
        pytest.fail("reused")
    with pytest.raises(RuntimeError, match="independent reconciliation"):
        pending_journal(root, REG)


def test_failed_successor_blocks_reuse(case):
    with pytest.raises(TimeoutError), invoke(case) as record:
        record("analysis_started", {"verified_chunks": 235})
        raise TimeoutError()
    with pytest.raises(RuntimeError, match="already consumed"), invoke(case):
        pytest.fail("reused")


@pytest.mark.parametrize(
    "defect",
    [
        "journal_hash",
        "postwrite",
        "truncated",
        "second",
        "report",
        "historical_plan",
        "symlink",
        "permissions",
    ],
)
def test_ambiguous_or_changed_evidence_blocks_before_new_journal(case, defect):
    root, reports, previous, raw, receipt, _ = case
    prior = OLD
    if defect == "journal_hash":
        previous.write_bytes(raw + b" ")
    elif defect == "postwrite":
        rows = [json.loads(l) for l in raw.splitlines()]
        rows.insert(2, {"at": rows[1]["at"], "event": "write_admitted", "data": {}})
        receipt["previous_journal_sha256"] = write_private(
            previous, b"".join(encode(r) + b"\n" for r in rows)
        )
    elif defect == "truncated":
        receipt["previous_journal_sha256"] = write_private(previous, raw[:-1])
    elif defect == "second":
        write_private(root / (REG + "-other.jsonl"), b"")
    elif defect == "report":
        (reports / ("analyze_tender_" + REG + "_recovery_other.md")).write_text(
            "existing"
        )
    elif defect == "historical_plan":
        prior = "f" * 64
    elif defect == "symlink":
        previous.rename(previous.with_suffix(".old"))
        previous.symlink_to(previous.with_suffix(".old"))
    else:
        previous.chmod(0o644)
    before = set(root.glob(REG + "-*.jsonl"))
    with pytest.raises((RuntimeError, OSError, ValueError)):
        verify_failed_attempt(
            root, REG, receipt, previous_plan_sha=prior, reports=reports
        )
    assert set(root.glob(REG + "-*.jsonl")) == before


@pytest.mark.parametrize(
    "field,value",
    [
        ("verdict", "HOLD"),
        ("target_sha256", "f" * 64),
        ("release", "f" * 40),
        ("plan_sha256", "f" * 64),
        ("verified_chunks", 234),
    ],
)
def test_review_scope_must_match(case, field, value):
    root, _, _, _, receipt, _ = case
    receipt[field] = value
    raw = encode(receipt)
    h = hashlib.sha256(raw).hexdigest()
    write_private(root / "reviewed-retries" / (h + ".json"), raw)
    with pytest.raises(RuntimeError, match="scope mismatch"):
        load_review(root, h, target=TARGET, release=RELEASE, plan_sha=NEW, count=235)


def test_review_evidence_bytes_must_match(case):
    root, _, _, _, receipt, _ = case
    (
        root / "reviewed-retries" / (receipt["independent_review_sha256"] + ".md")
    ).write_bytes(b"changed")
    with pytest.raises(RuntimeError, match="evidence hash mismatch"):
        load(case)


def test_consumed_marker_survives_successor_loss(case):
    root, _, previous, raw, _, h = case
    with invoke(case, load(case)) as record:
        record("analysis_started", {"verified_chunks": 235})
    (root / (REG + "-" + h + ".jsonl")).unlink()
    assert previous.read_bytes() == raw
    assert len(list(root.glob("*.consumed"))) == 1
    with pytest.raises(RuntimeError, match="already consumed"), invoke(case):
        pytest.fail("reused")


def test_parent_directory_replacement_fails_closed(case, monkeypatch):
    from scripts.ops import reviewed_analysis_retry as retry

    root, _, _, _, _, _ = case
    old = root.with_name("displaced")
    verify = retry._verify_failed_attempt

    def replace_directory(*args, **kwargs):
        verify(*args, **kwargs)
        root.rename(old)
        root.mkdir(mode=0o700)

    monkeypatch.setattr(retry, "_verify_failed_attempt", replace_directory)
    with pytest.raises(RuntimeError, match="directory identity changed"), invoke(case):
        pytest.fail("generation entered")
    assert not list(root.iterdir())
    assert not list(old.glob("*.consumed"))


def test_interruption_between_consumption_and_successor_creation(case, monkeypatch):
    from scripts.ops import reviewed_analysis_retry as retry

    root, _, previous, raw, _, h = case
    original_open = retry.os.open

    def interrupted(path, *args, **kwargs):
        if path == REG + "-" + h + ".jsonl":
            raise InterruptedError("synthetic crash")
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(retry.os, "open", interrupted)
    with pytest.raises(InterruptedError), invoke(case):
        pytest.fail("generation entered")
    assert previous.read_bytes() == raw
    assert len(list(root.glob("*.consumed"))) == 1
    with pytest.raises(RuntimeError, match="already consumed"), invoke(case):
        pytest.fail("reused")
