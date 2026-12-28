"""Disposable database proof of independent coverage stream and exact review pins."""

import pytest
from sqlalchemy import select

from src.modules.owner_manual_register import analysis_service as analysis
from src.modules.owner_manual_register.analysis_coverage import Coverage, TrustedReview
from src.modules.owner_manual_register.analysis_models import OwnerTenderAnalysisEvent
from src.modules.owner_manual_register.analysis_schemas import AnalysisCommand
from src.modules.owner_manual_register.coverage_models import OwnerCoverageReceipt
from src.modules.owner_manual_register.coverage_service import (
    CoverageCommand,
    _field_target,
    apply_coverage_review,
    get_analysis_with_coverage,
)
from src.modules.owner_manual_register.models import (
    OwnerContractHandoff,
    OwnerManualTenderEvent,
)
from src.modules.owner_manual_register.service import OwnerPrincipal, RegisterConflict
from tests.test_owner_analysis_coverage import REF
from tests.test_owner_chat_service import NOW, count, create
from tests.test_owner_chat_service import fixture as chat_fixture  # noqa: F401

OWNER = OwnerPrincipal("arvectum", "owner-fixture", "owner")


@pytest.fixture
def stream(request):
    base, sessions = request.getfixturevalue("chat_fixture")
    OwnerCoverageReceipt.__table__.create(sessions.kw["bind"])
    deal = create(base)["deal_id"]
    receipts = {}
    flags = {"source": True, "auth": True}

    def resolver(owner, target, digest, now):
        return receipts[digest]

    args = {
        "catalog": base.catalog,
        "now": NOW,
        "resolve_review": resolver,
        "verify_receipt": lambda r: receipts.get(r.receipt_sha256) == r,
        "qualify_refs": lambda target, rev, refs: (
            rev == REF.source_revision and refs == (REF,)
        ),
        "source_current": lambda *args: flags["source"],
    }

    def current():
        with sessions() as se:
            return get_analysis_with_coverage(se, OWNER, deal, **args)

    def command(field="domain.required", key="review-1", rev=0, marker="a"):
        with sessions() as se:
            snap = analysis.get_analysis(se, OWNER, deal, catalog=base.catalog)
            target, _ = _field_target(
                OWNER, snap, next(f for f in snap["fields"] if f["field_id"] == field)
            )
        receipt = TrustedReview(
            target=target,
            coverage=Coverage(
                state="REVIEWED_NOT_FOUND",
                source_revision=REF.source_revision,
                reviewed_at_utc=NOW.isoformat(),
                evidence_refs=[REF],
                scope="QUALIFIED_DOCUMENT_PACKET",
            ),
            reviewed_at=NOW,
            receipt_sha256=marker * 64,
            field_search_plan_sha256="b" * 64,
            packet_inventory_complete=True,
            all_originals_complete=True,
            required_packet_complete=True,
            extraction_complete_for_search=True,
            field_search_completed=True,
        )
        receipts[receipt.receipt_sha256] = receipt
        return CoverageCommand(
            target=target,
            expected_coverage_revision=rev,
            idempotency_key=key,
            review_receipt_sha256=receipt.receipt_sha256,
        )

    def write(cmd, **kw):
        with sessions.begin() as se:
            return apply_coverage_review(
                se,
                OWNER,
                cmd,
                **{**args, "authorize_review": lambda *args: flags["auth"], **kw},
            )

    return base, sessions, deal, receipts, flags, current, command, write


def field(snap, name="domain.required"):
    return next(f for f in snap["fields"] if f["field_id"] == name)


def test_independent_stream_noop_and_exact_history(stream):
    _base, sessions, _deal, _receipts, _flags, current, command, write = stream
    assert field(current())["coverage"]["state"] == "UNRECORDED"
    cmd = command()
    first = write(cmd)
    assert first["current_coverage_revision"] == 1 and not first["replayed"]
    assert field(current())["coverage"]["state"] == "REVIEWED_NOT_FOUND"
    assert field(current())["effective"]["state"] == "UNKNOWN"
    again = write(cmd)
    assert again["replayed"] and again["receipt"] == first["receipt"]
    noop = cmd.model_copy(
        update={"expected_coverage_revision": 1, "idempotency_key": "noop"}
    )
    n = write(noop)
    assert (
        n["receipt"]["change_kind"] == "NO_CHANGE"
        and n["current_coverage_revision"] == 1
    )
    assert write(noop)["receipt"] == n["receipt"]
    changed = noop.model_copy(update={"review_receipt_sha256": "c" * 64})
    with pytest.raises(RegisterConflict):
        write(changed)
    assert count(sessions, OwnerCoverageReceipt) == 2
    assert count(sessions, OwnerTenderAnalysisEvent) == 0
    assert count(sessions, OwnerManualTenderEvent) == 1
    assert count(sessions, OwnerContractHandoff) == 0
    assert current()["analysis_revision"] == 0 and current()["registry_revision"] == 1


def test_scope_stale_cas_and_source_revocation(stream):
    _base, sessions, _deal, _receipts, flags, current, command, write = stream
    cmd = command()
    flags["auth"] = False
    with pytest.raises(PermissionError):
        write(cmd)
    flags["auth"] = True
    flags["source"] = False
    with pytest.raises(RegisterConflict):
        write(cmd)
    flags["source"] = True
    write(cmd)
    with pytest.raises(RegisterConflict):
        write(command(field="hosting.required", key="stale", marker="d"))
    flags["source"] = False
    assert field(current())["coverage"]["state"] == "UNRECORDED"
    assert write(cmd)["replayed"]
    assert count(sessions, OwnerCoverageReceipt) == 1


def test_field_change_not_relabelled_and_unrelated_field_preserves(stream):
    base, sessions, deal, _receipts, _flags, current, command, write = stream
    cmd = command()
    first = write(cmd)

    def edit(field_id, rev):
        with sessions.begin() as se:
            analysis.apply_analysis_command(
                se,
                OWNER,
                AnalysisCommand(
                    deal_id=deal,
                    expected_revision=rev,
                    expected_registry_revision=1,
                    idempotency_key="edit-" + str(rev),
                    operation="SET_OVERRIDE",
                    field_id=field_id,
                    fact={"state": "KNOWN", "value": False},
                    reason="fixture",
                ),
                catalog=base.catalog,
                clock=NOW,
            )

    edit("hosting.required", 0)
    assert field(current())["coverage"]["state"] == "REVIEWED_NOT_FOUND"
    edit("domain.required", 1)
    assert field(current())["coverage"]["state"] == "UNRECORDED"
    assert field(current())["effective"]["value"] is False
    assert write(cmd)["receipt"] == first["receipt"]
    with pytest.raises(RegisterConflict):
        write(
            cmd.model_copy(
                update={"expected_coverage_revision": 1, "idempotency_key": "old"}
            )
        )
    assert count(sessions, OwnerCoverageReceipt) == 1
    assert count(sessions, OwnerTenderAnalysisEvent) == 2


def test_corrupt_chain_no_new_effect(stream):
    _base, sessions, _deal, _receipts, _flags, current, command, write = stream
    write(command())
    # Deliberate disposable-corruption injection, not an application mutation.
    with sessions.begin() as se:
        row = se.scalar(select(OwnerCoverageReceipt))
        row.receipt_sha256 = "f" * 64
    with pytest.raises(RegisterConflict):
        current()
    with pytest.raises(RegisterConflict):
        write(command(key="next", rev=1, marker="d"))
    assert count(sessions, OwnerCoverageReceipt) == 1
