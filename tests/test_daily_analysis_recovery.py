import hashlib
import json
from dataclasses import replace

import pytest
from sqlalchemy import select

from src.modules.daily_tender_run.analysis_recovery import (
    complete_indexed_analysis,
    profile_for_target,
)
from src.modules.daily_tender_run.manager_synthesis import ManagerSynthesis
from src.modules.daily_tender_run.models import DailyTenderRun, DailyTenderRunItem
from src.modules.daily_tender_run.recovery_plan import RecoveryTarget
from src.modules.daily_tender_run.schemas import DailyTenderProfile
from src.modules.deal_registry.models import Deal
from src.tender_research.models import (
    ProcurementTender,
    ProcurementTenderDocument,
    TenderAnalysisRun,
)
from src.tender_research.rag.schemas import TenderAnalysisResult, TenderAnalysisSection

N = "0123456789012345678"


@pytest.fixture
def setup_case(session, tmp_path):
    profile = DailyTenderProfile(
        profile_id="fixture", version="1", queries=["fixture"], analysis_use_llm=True
    )
    session.add_all(
        [
            DailyTenderRun(
                run_id="run1",
                profile_id="fixture",
                profile_version="1",
                profile_snapshot_json=profile.model_dump(mode="json"),
                status="WAITING_HUMAN",
                current_stage="DONE",
                error_summary="discovery gap",
            ),
            Deal(
                deal_id="DL-test",
                title="Fixture",
                procurement_number=N,
                initial_source_type="PORTAL_INGEST",
                direction_type="SERVICE",
                domain_type="test",
                current_status="NEW",
            ),
            ProcurementTender(
                source="eis",
                external_id=N,
                registry_number=N,
                law_type="44fz",
                title="Fixture",
            ),
        ]
    )
    session.flush()
    session.add(
        DailyTenderRunItem(
            run_id="run1",
            registry_number=N,
            source="public_eis_html_44fz",
            law="44fz",
            title="Fixture",
            source_fingerprint="a" * 64,
            status="FAILED",
            deal_id="DL-test",
            stage="INDEX_DATA_PLATFORM",
            error="previous timeout",
        )
    )
    original = tmp_path / "original.txt"
    original.write_bytes(b"source fixture")
    tender = session.scalars(select(ProcurementTender)).one()
    session.add(
        ProcurementTenderDocument(
            tender_id=tender.id,
            file_name="original.txt",
            file_url="https://example.invalid/original.txt",
            local_path=str(original),
            size_bytes=original.stat().st_size,
            sha256=hashlib.sha256(original.read_bytes()).hexdigest(),
            download_status="downloaded",
            text_extraction_status="extracted",
        )
    )
    session.commit()
    report = tmp_path / "report.md"
    report.write_text("source-grounded fixture", encoding="utf-8")
    analysis = TenderAnalysisResult(
        status="completed",
        registry_number=N,
        sections=[TenderAnalysisSection("subject", "Subject", "question", "fixture")],
        sections_count=1,
        sources_count=1,
        used_llm=True,
        report_markdown=report.read_text(),
    )
    return {
        "target": RecoveryTarget("run1", N, "DL-test", "a" * 64),
        "analysis": analysis,
        "synthesis": ManagerSynthesis(
            recommendation="NEEDS_REVIEW", rationale="fixture"
        ),
        "report": report,
        "expected_profile": profile,
        "index_identity_sha256": "b" * 64,
        "report_sha256": hashlib.sha256(report.read_bytes()).hexdigest(),
    }


def test_atomic_completion_preserves_original_failure_and_run_gap(session, setup_case):
    result = complete_indexed_analysis(session, **setup_case)
    session.commit()
    history = session.get(TenderAnalysisRun, result["analysis_run_id"])
    item = session.scalars(select(DailyTenderRunItem)).one()
    run = session.scalars(select(DailyTenderRun)).one()
    assert history.id == item.analysis_run_id
    assert item.status == "MANAGER_READY" and item.human_decision is None
    assert (
        json.loads(history.metadata_json)["daily_recovery"]["prior_error"]
        == "previous timeout"
    )
    assert run.counts_json["failed"] == 0 and run.counts_json["deep_analyzed"] == 1
    assert (
        run.digest_json["discovery_incomplete"] and run.error_summary == "discovery gap"
    )
    assert run.digest_json["human_control"]["external_submission_allowed"] is False
    with pytest.raises(ValueError, match="pending recovery"):
        complete_indexed_analysis(session, **setup_case)
    session.rollback()
    assert len(session.scalars(select(TenderAnalysisRun)).all()) == 1


def test_rollback_does_not_keep_orphan_history(session, setup_case):
    complete_indexed_analysis(session, **setup_case)
    session.rollback()
    assert not session.scalars(select(TenderAnalysisRun)).all()
    assert session.scalars(select(DailyTenderRunItem)).one().status == "FAILED"


@pytest.mark.parametrize(
    "defect",
    [
        "bad_report",
        "non_llm",
        "wrong_notice",
        "human_control",
        "wrong_profile",
        "no_sources",
    ],
)
def test_recovery_rejects_incomplete_evidence(session, setup_case, defect):
    args = setup_case.copy()
    if defect == "bad_report":
        args["report"].write_text("changed")
    elif defect == "non_llm":
        args["analysis"] = replace(args["analysis"], used_llm=False)
    elif defect == "wrong_notice":
        args["analysis"] = replace(args["analysis"], registry_number="9" * 19)
    elif defect == "human_control":
        args["synthesis"] = args["synthesis"].model_copy(
            update={"human_control_required": False}
        )
    elif defect == "no_sources":
        args["analysis"] = replace(args["analysis"], sources_count=0)
    else:
        args["expected_profile"] = profile_for_target(
            session, args["target"]
        ).model_copy(update={"analysis_mode": "fast"})
    with pytest.raises(ValueError):
        complete_indexed_analysis(session, **args)
    session.rollback()
    assert not session.scalars(select(TenderAnalysisRun)).all()


def test_report_preservation(tmp_path):
    from scripts.ops.recover_daily_analysis import persist_report

    root = tmp_path.resolve() / "reports"
    first, digest = persist_report(root, N, "test report")
    second, repeated = persist_report(root, N, "test report")
    assert first != second
    assert first.read_bytes() == second.read_bytes() == b"test report"
    assert digest == repeated == hashlib.sha256(b"test report").hexdigest()
    assert first.stat().st_mode & 0o077 == 0
    with pytest.raises(ValueError):
        persist_report(root, "../escape", "report")
    with pytest.raises(ValueError):
        persist_report(root, N, "")


@pytest.mark.parametrize(
    "failure",
    [
        "none",
        "generation",
        "write_gate",
        "after_report",
        "after_commit",
        "missing_owner",
        "review_lost_at_write_gate",
        "review_lost_during_final_scope",
        "original_changed_at_write_gate",
        "original_missing_at_write_gate",
        "original_inventory_changed_at_write_gate",
    ],
)
@pytest.mark.parametrize("chained", [False, True])
def test_reviewed_retry_operator_execution(
    session, setup_case, tmp_path, monkeypatch, capsys, failure, chained
):
    from argparse import Namespace
    from contextlib import contextmanager
    from dataclasses import asdict, dataclass
    from types import SimpleNamespace as NS

    import sqlalchemy

    from scripts.ops import daily_index_recovery_host as host
    from scripts.ops import recover_daily_analysis as op
    from scripts.ops.recover_daily_index import identity_digest
    from src.modules.daily_tender_run import (
        analysis_recovery,
        index_reconciliation,
        index_snapshot,
        manager_synthesis,
        recovery_plan,
        service,
    )
    from src.shared.db import session as db
    from src.tender_research import config, repository
    from src.tender_research.rag import analysis_service

    root = tmp_path.resolve() / "attempts"
    root.mkdir(mode=0o700)
    reviews = root / "reviewed-retries"
    reviews.mkdir(mode=0o700)
    reports = tmp_path.resolve() / "rag" / "reports"
    reports.mkdir(parents=True)
    monkeypatch.setattr(op, "JOURNAL_ROOT", root)
    monkeypatch.setattr(
        config,
        "load_config",
        lambda: NS(data_dir=str(tmp_path.resolve()), document_download_max_size_mb=10),
    )
    monkeypatch.setattr(db, "SessionLocal", lambda: session)
    monkeypatch.setattr(db, "engine", session.get_bind())
    monkeypatch.setattr(
        sqlalchemy, "create_engine", lambda *a, **k: NS(dispose=lambda: None)
    )
    original_execute = session.execute

    def execute_sql(statement, *args, **kwargs):
        if str(statement) == "SET TRANSACTION READ ONLY":
            return None  # SQLite fixture, not a test of PostgreSQL fences.
        return original_execute(statement, *args, **kwargs)

    monkeypatch.setattr(session, "execute", execute_sql)

    @dataclass
    class Contract:
        dimension: int = 2560

    monkeypatch.setattr(
        index_snapshot,
        "PostgresIndexReader",
        lambda *a: lambda cid: NS(collection_id=cid, contract=Contract(), rows=[]),
    )
    monkeypatch.setattr(
        index_reconciliation, "reconcile", lambda *a: {"complete": True}
    )

    def lose_review_proof():
        # Both v1 and v2 must preserve authority evidence. For v2 lose
        # the prior proof, rather than only the current review.
        evidence = receipt
        if chained:
            evidence = json.loads(
                (reviews / (receipt["previous_review_sha256"] + ".json")).read_bytes()
            )
        path = reviews / (evidence["independent_review_sha256"] + ".md")
        if path.exists():
            path.unlink()

    def list_chunks(*args):
        if (
            failure == "review_lost_during_final_scope"
            and calls
            and calls[-1] == "write_gate"
        ):
            lose_review_proof()
        return [NS(id="fixture-chunk", text="fixture")]

    monkeypatch.setattr(
        repository.TenderRepository, "list_chunks_by_tender", list_chunks
    )
    monkeypatch.setattr(
        recovery_plan, "build_tender_collection_id", lambda *a: "fixture-collection"
    )
    calls = []

    @contextmanager
    def guard(*args):
        calls.append("run")
        yield

    @contextmanager
    def compute():
        calls.append("compute")
        yield

    @contextmanager
    def commit_gate():
        calls.append("write_gate")
        if failure == "write_gate":
            raise InterruptedError("write gate")
        if failure == "review_lost_at_write_gate":
            lose_review_proof()
        original = tmp_path / "original.txt"
        if failure == "original_changed_at_write_gate":
            original.write_bytes(b"other bytes")
        elif failure == "original_missing_at_write_gate":
            original.unlink()
        elif failure == "original_inventory_changed_at_write_gate":
            doc = session.scalars(select(ProcurementTenderDocument)).one()
            doc.file_name = "different.txt"
            session.commit()
        yield 10, {"fixture": True}

    monkeypatch.setattr(service, "_run_execution_guard", guard)
    monkeypatch.setattr(host, "admit_analysis_compute", compute)
    monkeypatch.setattr(host, "admit_analysis_commit", commit_gate)

    def generate(**kwargs):
        calls.append("generate")
        assert kwargs["save_report"] is False and kwargs["record_history"] is False
        assert kwargs["recovery_search_timeout_seconds"] == 120
        if failure == "generation":
            raise InterruptedError("generation")
        return setup_case["analysis"]

    monkeypatch.setattr(analysis_service, "analyze_tender", generate)
    monkeypatch.setattr(
        manager_synthesis,
        "synthesize_manager_brief",
        lambda *a, **k: setup_case["synthesis"],
    )
    actual_complete = analysis_recovery.complete_indexed_analysis

    def complete(*a, **k):
        calls.append("complete")
        if failure == "after_report":
            raise InterruptedError("report exists, no DB write")
        return actual_complete(*a, **k)

    monkeypatch.setattr(analysis_recovery, "complete_indexed_analysis", complete)
    actual_commit = session.commit

    def commit():
        actual_commit()
        if failure == "after_commit":
            raise InterruptedError("DB committed, journal not verified")

    monkeypatch.setattr(session, "commit", commit)
    target = setup_case["target"]
    args = Namespace(
        run=target.run_id,
        registry=N,
        deal=target.expected_deal_id,
        fingerprint=target.expected_source_fingerprint,
        apply=False,
        expected_identity_sha=None,
        reviewed_retry_sha=None,
        owner_approved_retry_sha=None,
    )
    old_release, new_release = "a" * 40, "b" * 40
    assert op.execute(args, old_release) == 0
    old = json.loads(capsys.readouterr().out)["identity_sha256"]
    assert op.execute(args, new_release) == 0
    new = json.loads(capsys.readouterr().out)["identity_sha256"]
    previous = root / (N + "-old.jsonl")
    events = [
        ("admitted", {"identity_sha256": old, "phase": "read_only_generation"}),
        ("analysis_started", {"verified_chunks": 1}),
        ("requires_review", {"reason": "attempt_not_verified"}),
    ]
    raw = b"".join(
        (
            json.dumps({"at": "2000-01-01T00:00:00+00:00", "event": e, "data": d})
            + "\n"
        ).encode()
        for e, d in events
    )
    previous.write_bytes(raw)
    previous.chmod(0o600)
    proof = b"synthetic independent no-write fixture"
    proof_sha = hashlib.sha256(proof).hexdigest()
    p = reviews / (proof_sha + ".md")
    p.write_bytes(proof)
    p.chmod(0o600)
    receipt = {
        "schema": "reviewed_analysis_retry_v1",
        "verdict": "NO_WRITE_CONFIRMED",
        "target_sha256": identity_digest(asdict(target)),
        "previous_release": old_release,
        "previous_plan_sha256": old,
        "previous_journal_sha256": hashlib.sha256(raw).hexdigest(),
        "release": new_release,
        "plan_sha256": new,
        "verified_chunks": 1,
        "independent_review_sha256": proof_sha,
    }
    data = json.dumps(receipt).encode()
    h = hashlib.sha256(data).hexdigest()
    p = reviews / (h + ".json")
    p.write_bytes(data)
    p.chmod(0o600)
    prior_files = {}
    if chained:
        # Use the actual operator to create the prior failed attempt; no
        # hand-crafted replacement of its marker or journal.
        def prior_failure(**kwargs):
            assert kwargs["record_history"] is False
            assert kwargs["save_report"] is False
            raise InterruptedError("synthetic pre-write retrieval failure")

        monkeypatch.setattr(analysis_service, "analyze_tender", prior_failure)
        args.apply = True
        args.expected_identity_sha = new
        args.reviewed_retry_sha = h
        args.owner_approved_retry_sha = h
        with pytest.raises(InterruptedError):
            op.execute(args, new_release)
        prior = root / (N + "-" + h + ".jsonl")
        prior_files = {
            path: path.read_bytes()
            for path in (previous, prior, *root.glob("*.consumed"))
        }
        args.apply = False
        args.reviewed_retry_sha = None
        args.owner_approved_retry_sha = None
        third_release = "c" * 40
        assert op.execute(args, third_release) == 0
        third = json.loads(capsys.readouterr().out)["identity_sha256"]
        next_proof = b"synthetic independent second no-write fixture"
        next_proof_sha = hashlib.sha256(next_proof).hexdigest()
        path = reviews / (next_proof_sha + ".md")
        path.write_bytes(next_proof)
        path.chmod(0o600)
        receipt = dict(
            receipt,
            schema="reviewed_analysis_retry_v2",
            initial_release=old_release,
            initial_plan_sha256=old,
            initial_journal_sha256=hashlib.sha256(raw).hexdigest(),
            previous_review_sha256=h,
            previous_release=new_release,
            previous_plan_sha256=new,
            previous_journal_sha256=hashlib.sha256(prior.read_bytes()).hexdigest(),
            release=third_release,
            plan_sha256=third,
            independent_review_sha256=next_proof_sha,
        )
        data = json.dumps(receipt).encode()
        h = hashlib.sha256(data).hexdigest()
        path = reviews / (h + ".json")
        path.write_bytes(data)
        path.chmod(0o600)
        new, new_release = third, third_release
        calls.clear()
        monkeypatch.setattr(analysis_service, "analyze_tender", generate)
    args.apply = True
    args.expected_identity_sha = new
    args.reviewed_retry_sha = h
    args.owner_approved_retry_sha = None if failure == "missing_owner" else h
    if failure == "none":
        assert op.execute(args, new_release) == 0
    elif failure.startswith(("review_lost_", "original_")):
        with pytest.raises((RuntimeError, FileNotFoundError)):
            op.execute(args, new_release)
    else:
        with pytest.raises((InterruptedError, ValueError)):
            op.execute(args, new_release)
    assert previous.read_bytes() == raw
    assert all(path.read_bytes() == data for path, data in prior_files.items())
    saved = failure in ("none", "after_commit")
    session.expire_all()
    item = session.scalars(select(DailyTenderRunItem)).one()
    assert (
        item.status == ("MANAGER_READY" if saved else "FAILED")
        and item.human_decision is None
    )
    assert len(session.scalars(select(TenderAnalysisRun)).all()) == int(saved)
    if failure == "missing_owner":
        assert not calls and len(list(root.glob("*.consumed"))) == int(chained)
        return
    assert calls[:3] == ["run", "compute", "generate"]
    rows = [
        json.loads(l)
        for l in (root / (N + "-" + h + ".jsonl")).read_text().splitlines()
    ]
    assert rows[0]["data"]["owner_confirmed_receipt_sha256"] == h
    assert len(list(root.glob("*.consumed"))) == 1 + int(chained)
    assert len(list(root.glob("*.jsonl"))) == 2 + int(chained)
    if chained:
        assert (
            rows[0]["data"]["initial_journal_sha256"]
            == receipt["initial_journal_sha256"]
        )
        assert (
            rows[0]["data"]["previous_review_sha256"]
            == receipt["previous_review_sha256"]
        )
    if failure.startswith("review_lost_"):
        # A missing mandatory proof also prevents appending requires_review.
        # The consumed marker survives and the incomplete journal is HOLD.
        assert rows[-1]["event"] == "generation_completed"
        assert "write_admitted" not in [r["event"] for r in rows]
        assert "complete" not in calls
    elif failure.startswith("original_"):
        assert "write_admitted" not in [r["event"] for r in rows]
        assert "complete" not in calls
        assert rows[-1]["event"] == "requires_review"
    else:
        assert rows[-1]["event"] == (
            "verified_batch" if failure == "none" else "requires_review"
        )
    assert len(list(reports.glob("*.md"))) == int(
        failure in ("none", "after_report", "after_commit")
    )
    before = list(calls)
    with pytest.raises((RuntimeError, FileNotFoundError)):
        op.execute(args, new_release)
    assert calls.count("generate") == before.count("generate")


@pytest.mark.parametrize("defect", ["competing_report", "replacement_directory"])
def test_pinned_report_write_refuses_changed_scope(tmp_path, defect):
    from scripts.ops.recover_daily_analysis import persist_report
    from scripts.ops.reviewed_analysis_retry import _directory

    reports = tmp_path.resolve() / "reports"
    reports.mkdir()
    with _directory(reports, private=False) as directory:
        if defect == "competing_report":
            (reports / f"analyze_tender_{N}_recovery_other.md").write_text("other")
        else:
            reports.rename(reports.with_name("displaced"))
            reports.mkdir()
        with pytest.raises((RuntimeError, OSError)):
            persist_report(reports, N, "fixture", report_directory_fd=directory)
    assert len(list(reports.iterdir())) == int(defect == "competing_report")
