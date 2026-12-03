"""Complete one exact existing daily analysis without preparation or discovery."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import runpy
import sys
from contextlib import ExitStack, nullcontext
from pathlib import Path
from uuid import uuid4

from scripts.ops.recover_daily_index import (
    LAUNCHER,
    SYSTEM_ID,
    identity_digest,
    journal,
    pending_journal,
    private_directory,
)
from scripts.ops.reviewed_analysis_retry import (
    _directory,
    _same_directory,
    load_review,
    require_empty_report_scope,
    require_owner_confirmation,
    reviewed_retry_journal,
)

JOURNAL_ROOT = Path(
    "/Volumes/ArvectumSSD/Arvectum/private/tender-agent/daily-analysis-recovery"
)


def verified_original_manifest(tender, *, repo, config):
    """Bind exact retained 44-FZ originals to the recovery plan.

    Historical plan digests lacking this inventory are intentionally not
    compatible. They require separate reconciliation, never silent replay.
    """
    from src.tender_research.document_store import source_originals_not_ready

    if tender.source != "eis" or tender.law_type != "44fz" or not tender.documents:
        raise RuntimeError("source originals unavailable")
    if any(doc.download_status != "downloaded" for doc in tender.documents):
        raise RuntimeError("source originals incomplete")
    if (
        source_originals_not_ready(
            tender,
            config.document_download_max_size_mb * 1024 * 1024,
            repo=repo,
            data_dir=config.data_dir,
        )
        is not None
    ):
        raise RuntimeError("source original integrity not verified")
    rows = []
    for doc in tender.documents:
        rows.append(
            {
                "id": str(doc.id),
                "tender_id": str(doc.tender_id),
                "source_document_id": doc.source_document_id,
                "identity_hash": doc.document_identity_hash,
                "file_name": doc.file_name,
                "file_url": doc.file_url,
                "local_path": doc.local_path,
                "size_bytes": doc.size_bytes,
                "sha256": doc.sha256,
                "download_status": doc.download_status,
            }
        )
    return sorted(rows, key=lambda row: row["id"])


def persist_report(
    root: Path, registry: str, markdown: str, *, report_directory_fd=None
):
    if len(registry) != 19 or not registry.isascii() or not registry.isdigit():
        raise ValueError("invalid report notice identity")
    if not markdown.strip():
        raise ValueError("empty analysis report")
    if report_directory_fd is None:
        root.mkdir(parents=True, exist_ok=True)
    if root.resolve() != root or root.is_symlink():
        raise ValueError("unsafe report directory")
    path = root / f"analyze_tender_{registry}_recovery_{uuid4().hex}.md"
    content = markdown.encode("utf-8")
    with (
        _directory(root, private=False)
        if report_directory_fd is None
        else nullcontext(report_directory_fd)
    ) as directory:
        if report_directory_fd is not None:
            require_empty_report_scope(root, directory, registry)
        fd = os.open(
            path.name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=directory,
        )
        with os.fdopen(fd, "wb") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.fsync(directory)
        _same_directory(root, directory, private=False)
    return path, hashlib.sha256(content).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for k in ("run", "registry", "deal", "fingerprint"):
        p.add_argument("--" + k, required=True)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--confirm-release")
    p.add_argument("--expected-identity-sha")
    p.add_argument("--reviewed-retry-sha")
    p.add_argument("--owner-approved-retry-sha")
    args = p.parse_args()
    require_owner_confirmation(args.reviewed_retry_sha, args.owner_approved_retry_sha)
    if args.reviewed_retry_sha and not args.apply:
        p.error("reviewed retry requires exact apply admission")
    daily = runpy.run_path(str(LAUNCHER))
    release = daily["RELEASE"]
    if (
        Path(__file__).resolve().parents[2] != release / "source"
        or Path(sys.prefix).resolve() != (release / "venv").resolve()
    ):
        raise RuntimeError("run from approved active release")
    if args.apply and (
        args.confirm_release != daily["SHA"] or not args.expected_identity_sha
    ):
        raise ValueError("exact release and plan confirmation required")
    fd = None
    try:
        if args.apply:
            fd = daily["acquire_daily_lock"]()
        env = daily["preflight"]()
        os.environ.clear()
        os.environ.update(env)
        os.chdir("/Users/master")
        return execute(args, daily["SHA"])
    finally:
        if fd is not None:
            os.close(fd)


def execute(args, release):
    require_owner_confirmation(args.reviewed_retry_sha, args.owner_approved_retry_sha)
    if args.reviewed_retry_sha and not args.apply:
        raise RuntimeError("reviewed retry requires exact apply admission")
    from dataclasses import asdict

    from sqlalchemy import create_engine, select, text

    from scripts.ops.daily_index_recovery_host import (
        admit_analysis_commit,
        admit_analysis_compute,
    )
    from src.modules.daily_tender_run.analysis_recovery import (
        complete_indexed_analysis,
        profile_for_target,
    )
    from src.modules.daily_tender_run.index_reconciliation import reconcile
    from src.modules.daily_tender_run.index_snapshot import PostgresIndexReader
    from src.modules.daily_tender_run.manager_synthesis import synthesize_manager_brief
    from src.modules.daily_tender_run.models import DailyTenderRunItem
    from src.modules.daily_tender_run.recovery_plan import RecoveryTarget, plan_target
    from src.modules.daily_tender_run.service import _run_execution_guard
    from src.shared.db import models as _models  # noqa: F401
    from src.shared.db.session import SessionLocal, engine
    from src.tender_research.config import load_config
    from src.tender_research.rag.analysis_service import analyze_tender
    from src.tender_research.repository import TenderRepository

    target = RecoveryTarget(args.run, args.registry, args.deal, args.fingerprint)
    platform = create_engine(engine.url.set(database="arvectum_data"))
    reader = PostgresIndexReader(platform, SYSTEM_ID)
    try:
        with SessionLocal() as session:
            repo = TenderRepository(session)

            def scope(*, source_release=release):
                session.expire_all()
                plan = plan_target(session, target)
                if (
                    plan["status"] != "candidate_for_reviewed_recovery"
                    or not plan["collection_id"]
                ):
                    raise RuntimeError("not an exact indexed recovery candidate")
                tender = repo.get_tender_by_registry_number(target.registry_number)
                if tender is None or str(tender.id) != plan["tender_id"]:
                    raise RuntimeError("source tender identity changed")
                config = load_config()
                originals = verified_original_manifest(tender, repo=repo, config=config)
                chunks = repo.list_chunks_by_tender(plan["tender_id"])
                snapshot = reader(plan["collection_id"])
                if not reconcile(chunks, list(snapshot.rows), snapshot.contract)[
                    "complete"
                ]:
                    raise RuntimeError("index not independently complete")
                profile = profile_for_target(session, target)
                item = session.scalars(
                    select(DailyTenderRunItem).where(
                        DailyTenderRunItem.run_id == target.run_id,
                        DailyTenderRunItem.registry_number == target.registry_number,
                    )
                ).one()
                attributes = {
                    "registry_number": item.registry_number,
                    "title": item.title,
                    "customer_name": item.customer_name,
                    "nmck_amount": item.nmck_amount,
                    "deadline_text": item.deadline_at.isoformat()
                    if item.deadline_at
                    else None,
                }
                payload = {
                    "release": source_release,
                    "target": asdict(target),
                    "collection_id": snapshot.collection_id,
                    "contract": asdict(snapshot.contract),
                    "profile": profile.model_dump(mode="json"),
                    "notice": attributes,
                    "source_manifest": originals,
                    "chunks": sorted(
                        (str(c.id), hashlib.sha256(c.text.encode()).hexdigest())
                        for c in chunks
                    ),
                }
                return profile, identity_digest(payload), len(chunks), attributes

            session.execute(text("SET TRANSACTION READ ONLY"))
            profile, digest, count, attributes = scope()
            session.rollback()
            if not args.apply:
                print(
                    json.dumps(
                        {
                            "status": "read_only",
                            "target": asdict(target),
                            "identity_sha256": digest,
                            "verified_chunks": count,
                            "analysis_mode": profile.analysis_mode,
                            "analysis_use_llm": profile.analysis_use_llm,
                            "synthesis_use_llm": profile.synthesis_use_llm,
                        }
                    )
                )
                return 0
            if digest != args.expected_identity_sha:
                raise RuntimeError("analysis plan identity changed")
            if JOURNAL_ROOT.exists() and not args.reviewed_retry_sha:
                private_directory(JOURNAL_ROOT)
                pending_journal(JOURNAL_ROOT, target.registry_number)
            with (
                _run_execution_guard(session, target.run_id),
                admit_analysis_compute(),
                ExitStack() as attempt,
            ):
                session.execute(text("SET TRANSACTION READ ONLY"))
                if scope()[1] != digest:
                    raise RuntimeError("analysis evidence changed after admission")
                reports = Path(load_config().data_dir).resolve() / "rag" / "reports"
                report_directory_fd = attempt.enter_context(
                    _directory(reports, private=False)
                )
                require_empty_report_scope(
                    reports, report_directory_fd, target.registry_number
                )
                if args.reviewed_retry_sha:
                    review = load_review(
                        JOURNAL_ROOT,
                        args.reviewed_retry_sha,
                        target=asdict(target),
                        release=release,
                        plan_sha=digest,
                        count=count,
                    )
                    previous_digest = scope(source_release=review["previous_release"])[
                        1
                    ]
                    initial_digest = (
                        scope(source_release=review["initial_release"])[1]
                        if review["schema"] == "reviewed_analysis_retry_v2"
                        else None
                    )
                    record = attempt.enter_context(
                        reviewed_retry_journal(
                            JOURNAL_ROOT,
                            target.registry_number,
                            review_sha=args.reviewed_retry_sha,
                            review=review,
                            previous_plan_sha=previous_digest,
                            initial_plan_sha=initial_digest,
                            reports=reports,
                            report_directory_fd=report_directory_fd,
                        )
                    )
                else:
                    record = attempt.enter_context(
                        journal(
                            JOURNAL_ROOT,
                            target.registry_number,
                            {
                                "identity_sha256": digest,
                                "phase": "read_only_generation",
                            },
                        )
                    )
                record("analysis_started", {"verified_chunks": count})
                result = analyze_tender(
                    registry_number=target.registry_number,
                    use_llm=profile.analysis_use_llm,
                    analysis_mode=profile.analysis_mode,
                    session=session,
                    save_report=False,
                    record_history=False,
                    recovery_search_timeout_seconds=120,
                )
                if (
                    result.status not in {"completed", "completed_with_warnings"}
                    or not result.sources_count
                    or result.errors
                    or (profile.analysis_use_llm and not result.used_llm)
                ):
                    raise RuntimeError("source-grounded analysis did not complete")
                synthesis = synthesize_manager_brief(
                    result,
                    **attributes,
                    selection_policy=profile.decision_policy.model_dump(mode="json"),
                    use_llm=profile.synthesis_use_llm,
                )
                if scope()[1] != digest:
                    raise RuntimeError("analysis evidence changed during generation")
                session.rollback()
                record("generation_completed", {"sections": result.sections_count})
                # The write lease and restore point are acquired only now.
                # Recheck the exact evidence in a fresh read-only transaction
                # while holding the mutation fence, before saving anything.
                with admit_analysis_commit() as (_, receipt):
                    session.execute(text("SET TRANSACTION READ ONLY"))
                    if scope()[1] != digest:
                        raise RuntimeError("analysis evidence changed before commit")
                    session.rollback()
                    require_empty_report_scope(
                        reports, report_directory_fd, target.registry_number
                    )
                    record("write_admitted", {"prewrite": receipt})
                    report, report_hash = persist_report(
                        reports,
                        target.registry_number,
                        result.report_markdown,
                        report_directory_fd=report_directory_fd,
                    )
                    record(
                        "report_persisted", {"path": str(report), "sha256": report_hash}
                    )
                    saved = complete_indexed_analysis(
                        session,
                        target=target,
                        analysis=result,
                        synthesis=synthesis,
                        report=report,
                        expected_profile=profile,
                        index_identity_sha256=digest,
                        report_sha256=report_hash,
                    )
                    session.commit()
                    session.expire_all()
                    row = session.scalars(
                        select(DailyTenderRunItem).where(
                            DailyTenderRunItem.run_id == target.run_id,
                            DailyTenderRunItem.registry_number
                            == target.registry_number,
                        )
                    ).one()
                    if (
                        row.analysis_run_id != saved["analysis_run_id"]
                        or row.status != "MANAGER_READY"
                    ):
                        raise RuntimeError("committed recovery could not be verified")
                    session.rollback()
                    record("verified_batch", saved)
                    print(json.dumps(saved))
                    return 0
    finally:
        platform.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
