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
        {"at": "2000-01-01T00:00:00+00:00", "event": e, "data": d} for e, d in events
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


@pytest.fixture
def chain_case(case):
    root, reports, original, _raw, prior, prior_sha = case
    with pytest.raises(TimeoutError), invoke(case, load(case)) as record:
        record("analysis_started", {"verified_chunks": 235})
        raise TimeoutError("synthetic retrieval failure")
    failed = root / (REG + "-" + prior_sha + ".jsonl")
    proof = b"Synthetic independent second no-write review"
    proof_sha = hashlib.sha256(proof).hexdigest()
    write_private(root / "reviewed-retries" / (proof_sha + ".md"), proof)
    review = dict(
        prior,
        schema="reviewed_analysis_retry_v2",
        previous_release=RELEASE,
        previous_plan_sha256=NEW,
        previous_journal_sha256=hashlib.sha256(failed.read_bytes()).hexdigest(),
        release="f" * 40,
        plan_sha256="d" * 64,
        independent_review_sha256=proof_sha,
        initial_release=prior["previous_release"],
        initial_plan_sha256=OLD,
        initial_journal_sha256=prior["previous_journal_sha256"],
        previous_review_sha256=prior_sha,
    )
    raw_review = encode(review)
    h = hashlib.sha256(raw_review).hexdigest()
    write_private(root / "reviewed-retries" / (h + ".json"), raw_review)
    return root, reports, original, failed, review, h


def invoke_chain(case, *, initial_plan=OLD):
    root, reports, _, _, review, h = case
    return reviewed_retry_journal(
        root,
        REG,
        review_sha=h,
        review=review,
        previous_plan_sha=NEW,
        initial_plan_sha=initial_plan,
        reports=reports,
    )


def test_second_reviewed_retry_preserves_and_consumes_entire_chain(chain_case):
    root, _, original, failed, review, h = chain_case
    before = {p: p.read_bytes() for p in (original, failed, *root.glob("*.consumed"))}
    assert (
        load_review(
            root,
            h,
            target=TARGET,
            release=review["release"],
            plan_sha=review["plan_sha256"],
            count=235,
        )
        == review
    )
    with pytest.raises(TimeoutError), invoke_chain(chain_case) as record:
        record("analysis_started", {"verified_chunks": 235})
        raise TimeoutError("synthetic third failure")
    assert all(p.read_bytes() == b for p, b in before.items())
    assert len(list(root.glob("*.jsonl"))) == 3
    assert len(list(root.glob("*.consumed"))) == 2
    with (
        pytest.raises(RuntimeError, match="already consumed"),
        invoke_chain(chain_case),
    ):
        pytest.fail("reused")
    # A different receipt claiming the same failure still cannot be consumed.
    new = dict(review, independent_review_sha256="f" * 64)
    proof = b"Another review cannot undo consumption"
    new["independent_review_sha256"] = hashlib.sha256(proof).hexdigest()
    write_private(
        root / "reviewed-retries" / (new["independent_review_sha256"] + ".md"), proof
    )
    raw = encode(new)
    digest = hashlib.sha256(raw).hexdigest()
    write_private(root / "reviewed-retries" / (digest + ".json"), raw)
    with (
        pytest.raises(RuntimeError, match="already consumed"),
        invoke_chain((root, chain_case[1], original, failed, new, digest)),
    ):
        pytest.fail("reused under a different receipt")


@pytest.mark.parametrize(
    "defect",
    [
        "marker_missing",
        "marker_changed",
        "old_bytes",
        "prior_bytes",
        "prior_receipt",
        "prior_proof",
        "extra_journal",
        "extra_marker",
        "initial_plan",
        "postwrite",
        "wrong_previous_review",
        "prior_scope",
    ],
)
def test_chain_rejects_missing_or_changed_evidence(chain_case, defect):
    root, reports, original, failed, review, _ = chain_case
    marker = next(root.glob("*.consumed"))
    prior_path = (
        root / "reviewed-retries" / (review["previous_review_sha256"] + ".json")
    )
    initial_plan = OLD
    if defect == "marker_missing":
        marker.unlink()
    elif defect == "marker_changed":
        marker.write_bytes(b"changed")
    elif defect == "old_bytes":
        original.write_bytes(original.read_bytes() + b" ")
    elif defect == "prior_bytes":
        failed.write_bytes(failed.read_bytes() + b" ")
    elif defect == "prior_receipt":
        prior_path.unlink()
    elif defect == "prior_proof":
        prior = json.loads(prior_path.read_bytes())
        (
            root / "reviewed-retries" / (prior["independent_review_sha256"] + ".md")
        ).unlink()
    elif defect == "extra_journal":
        write_private(root / (REG + "-unexpected.jsonl"), b"")
    elif defect == "extra_marker":
        write_private(root / (REG + "-" + "f" * 64 + ".consumed"), b"")
    elif defect == "initial_plan":
        initial_plan = "a" * 64
    elif defect == "postwrite":
        rows = [json.loads(l) for l in failed.read_bytes().splitlines()]
        rows.insert(2, {"at": rows[1]["at"], "event": "write_admitted", "data": {}})
        review["previous_journal_sha256"] = write_private(
            failed, b"".join(encode(r) + b"\n" for r in rows)
        )
    elif defect == "wrong_previous_review":
        review["previous_review_sha256"] = "f" * 64
    elif defect == "prior_scope":
        review["previous_release"] = "a" * 40
    raw = encode(review)
    h = hashlib.sha256(raw).hexdigest()
    path = root / "reviewed-retries" / (h + ".json")
    if not path.exists():
        write_private(path, raw)
    before = {p: p.read_bytes() for p in root.iterdir() if p.is_file()}
    with (
        pytest.raises((RuntimeError, ValueError, OSError)),
        invoke_chain(
            (root, reports, original, failed, review, h), initial_plan=initial_plan
        ),
    ):
        pytest.fail("generation entered")
    assert before == {p: p.read_bytes() for p in root.iterdir() if p.is_file()}


def test_chain_ancestor_change_after_admission_blocks_event(chain_case):
    root, _, original, _, _, _ = chain_case
    with (
        pytest.raises(RuntimeError, match="ancestor recovery evidence changed"),
        invoke_chain(chain_case) as record,
    ):
        original.write_bytes(original.read_bytes() + b" ")
        record("analysis_started", {"verified_chunks": 235})
    assert len(list(root.glob("*.consumed"))) == 2
    with (
        pytest.raises(RuntimeError, match="already consumed"),
        invoke_chain(chain_case),
    ):
        pytest.fail("reused")


@pytest.mark.parametrize(
    "which", ["prior_receipt", "prior_proof", "current_receipt", "current_proof"]
)
@pytest.mark.parametrize("operation", ["delete", "change"])
def test_chain_review_evidence_loss_after_admission_blocks_write(
    chain_case, which, operation
):
    root, reports, original, failed, review, h = chain_case
    reviews = root / "reviewed-retries"
    prior = json.loads(
        (reviews / (review["previous_review_sha256"] + ".json")).read_bytes()
    )
    paths = {
        "prior_receipt": reviews / (review["previous_review_sha256"] + ".json"),
        "prior_proof": reviews / (prior["independent_review_sha256"] + ".md"),
        "current_receipt": reviews / (h + ".json"),
        "current_proof": reviews / (review["independent_review_sha256"] + ".md"),
    }
    old = {p: p.read_bytes() for p in (original, failed, *root.glob("*.consumed"))}
    with pytest.raises((RuntimeError, OSError)), invoke_chain(chain_case) as record:
        record("analysis_started", {"verified_chunks": 235})
        if operation == "delete":
            paths[which].unlink()
        else:
            paths[which].write_bytes(b"changed")
        record("generation_completed", {"sections": 1})
        record("write_admitted", {"prewrite": {}})
        pytest.fail("write admitted with missing or changed review evidence")
    assert all(p.read_bytes() == b for p, b in old.items())
    assert len(list(root.glob("*.consumed"))) == 2
    assert not list(reports.iterdir())
    events = [
        json.loads(l)["event"]
        for l in (root / (REG + "-" + h + ".jsonl")).read_bytes().splitlines()
    ]
    assert "write_admitted" not in events


def test_chain_reviews_directory_replacement_with_identical_bytes_blocks_write(
    chain_case,
):
    import shutil

    root, _, _, _, _, h = chain_case
    reviews = root / "reviewed-retries"
    displaced = root / "displaced-reviews"
    with (
        pytest.raises(RuntimeError, match="directory identity changed"),
        invoke_chain(chain_case) as record,
    ):
        record("analysis_started", {"verified_chunks": 235})
        reviews.rename(displaced)
        shutil.copytree(displaced, reviews)
        record("write_admitted", {"prewrite": {}})
        pytest.fail("replacement directory accepted")
    assert len(list(root.glob("*.consumed"))) == 2
    assert "write_admitted" not in (root / (REG + "-" + h + ".jsonl")).read_text()


@pytest.mark.parametrize("chained", [False, True])
@pytest.mark.parametrize("defect", ["competing_report", "replacement_directory"])
def test_report_scope_rechecked_at_write_admission(request, chained, defect):
    selected = request.getfixturevalue("chain_case" if chained else "case")
    root, reports, _, _, _, h = selected
    context = invoke_chain(selected) if chained else invoke(selected)
    with (
        pytest.raises((RuntimeError, OSError), match="report|directory"),
        context as record,
    ):
        record("analysis_started", {"verified_chunks": 235})
        record("generation_completed", {"sections": 1})
        if defect == "competing_report":
            (reports / ("analyze_tender_" + REG + "_recovery_other.md")).write_text(
                "fixture"
            )
        else:
            reports.rename(reports.with_name("displaced-reports"))
            reports.mkdir()
        record("write_admitted", {"prewrite": {}})
        pytest.fail("changed report scope admitted")
    events = [
        json.loads(line)["event"]
        for line in (root / (REG + "-" + h + ".jsonl")).read_text().splitlines()
    ]
    assert "write_admitted" not in events
