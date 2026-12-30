"""Disposable canonical coverage stream readback; no production integration."""

from dataclasses import replace

import pytest
from sqlalchemy import select

from src.modules.owner_manual_register.coverage_models import OwnerCoverageReceipt
from src.modules.owner_manual_register.coverage_receipt_readback import (
    CoverageReceiptExpectation,
    CoverageReceiptReadback,
    CoverageReceiptReadRequest,
    get_coverage_receipt_readback,
    ordered_coverage_receipt_digest,
)
from src.modules.owner_manual_register.coverage_service import apply_coverage_review
from src.modules.owner_manual_register.service import RegisterConflict
from tests.test_owner_analysis_coverage import REF
from tests.test_owner_chat_service import NOW, count
from tests.test_owner_chat_service import fixture as chat_fixture  # noqa: F401
from tests.test_owner_coverage_stream import OWNER
from tests.test_owner_coverage_stream import stream as coverage_fixture  # noqa: F401


@pytest.fixture
def stream(request):
    return request.getfixturevalue("coverage_fixture")


def readback(stream, expected=None, owner=OWNER, deal=None):
    base, sessions, actual_deal, *_ = stream
    req = CoverageReceiptReadRequest(
        correlation_id="coverage-read-fixture",
        deal_id=deal or actual_deal,
        expectation=expected,
    )
    with sessions() as se:
        return get_coverage_receipt_readback(
            se, owner, req, catalog=base.catalog, now=NOW
        )


def expectation(deal, hashes, *, registry=1, analysis=0, revision=None):
    return CoverageReceiptExpectation(
        registry_revision=registry,
        analysis_revision=analysis,
        coverage_revision=len(hashes) if revision is None else revision,
        receipt_count=len(hashes),
        ordered_receipt_chain_sha256=ordered_coverage_receipt_digest(deal, hashes),
    )


def test_empty_is_readback_not_actor_proof(stream):
    _, sessions, deal, *_ = stream
    out = readback(stream, expectation(deal, []))
    assert out["coverage_revision"] == out["receipt_count"] == 0
    assert (
        out["actor_binding"] == "NO_RECEIPTS"
        and out["expectation_state"] == "ACTOR_UNPROVEN"
    )
    assert out["first_receipt_sha256"] is None and out["tail_receipt_sha256"] is None
    assert (
        out["expected_revision_match"]
        and out["expected_count_match"]
        and out["expected_chain_match"]
    )
    assert out["read_only"] and not out["write_authorized"]
    assert count(sessions, OwnerCoverageReceipt) == 0


def test_exact_ordered_stream_and_actor_match_no_raw_receipt(stream):
    _, sessions, deal, _receipts, _flags, _current, command, write = stream
    first = write(command())["receipt"]["receipt_sha256"]
    second = write(command(field="hosting.required", key="two", rev=1, marker="d"))[
        "receipt"
    ]["receipt_sha256"]
    out = readback(stream, expectation(deal, [first, second]))
    assert out["expectation_state"] == "EXACT_MATCH"
    assert out["actor_binding"] == "ALL_RECEIPTS_MATCH_CURRENT_OWNER"
    assert out["coverage_revision"] == out["receipt_count"] == 2
    assert out["first_receipt_sha256"] == first and out["tail_receipt_sha256"] == second
    assert out["ordered_receipt_chain_sha256"] == ordered_coverage_receipt_digest(
        deal, [first, second]
    )
    assert all(
        k not in out
        for k in (
            "actor_id",
            "actor_sha256",
            "request",
            "projection",
            "receipt_sha256s",
        )
    )
    assert OWNER.actor_id not in str(out)
    assert (
        readback(stream, expectation(deal, [second, first]))["expected_chain_match"]
        is False
    )
    assert (
        readback(stream, expectation(deal, [second, first]))["expectation_state"]
        == "MISMATCH"
    )
    assert readback(stream, expectation(deal, [first]))["expected_count_match"] is False
    assert (
        readback(stream, expectation(deal, [first, second], registry=2))[
            "expected_revision_match"
        ]
        is False
    )
    assert count(sessions, OwnerCoverageReceipt) == 2


def test_noop_receipt_count_not_coverage_revision(stream):
    _, sessions, deal, _receipts, _flags, _current, command, write = stream
    cmd = command()
    first = write(cmd)["receipt"]["receipt_sha256"]
    second = write(
        cmd.model_copy(
            update={"expected_coverage_revision": 1, "idempotency_key": "noop-new"}
        )
    )["receipt"]["receipt_sha256"]
    out = readback(stream, expectation(deal, [first, second], revision=1))
    assert (
        out["coverage_revision"] == 1
        and out["receipt_count"] == 2
        and out["expectation_state"] == "EXACT_MATCH"
    )
    stale = readback(stream, expectation(deal, [first], revision=1))
    assert (
        stale["expected_revision_match"] is True
        and stale["expected_count_match"] is False
    )
    assert (
        stale["expectation_state"] == "MISMATCH"
        and count(sessions, OwnerCoverageReceipt) == 2
    )


def test_actor_mismatch_does_not_leak_actor(stream):
    _, sessions, deal, _, _, _, command, write = stream
    pin = write(command())["receipt"]["receipt_sha256"]
    out = readback(
        stream, expectation(deal, [pin]), owner=replace(OWNER, actor_id="other-owner")
    )
    assert out["expected_chain_match"] and out["expectation_state"] == "MISMATCH"
    assert out["actor_binding"] == "ACTOR_MISMATCH" and OWNER.actor_id not in str(out)
    assert count(sessions, OwnerCoverageReceipt) == 1


def test_mixed_actor_stream_never_claims_all_owner(stream):
    base, sessions, deal, receipts, _, _, command, write = stream
    first = write(command())["receipt"]["receipt_sha256"]
    cmd = command(field="hosting.required", key="other", rev=1, marker="d")
    other = replace(OWNER, actor_id="other-owner")
    other_target = cmd.target.model_copy(update={"actor_id": other.actor_id})
    p = receipts[cmd.review_receipt_sha256]
    receipts[cmd.review_receipt_sha256] = replace(p, target=other_target)
    cmd = cmd.model_copy(update={"target": other_target})
    with sessions.begin() as se:
        second = apply_coverage_review(
            se,
            other,
            cmd,
            catalog=base.catalog,
            now=NOW,
            authorize_review=lambda *_: True,
            resolve_review=lambda _o, _t, d, _n: receipts[d],
            verify_receipt=lambda r: receipts.get(r.receipt_sha256) == r,
            qualify_refs=lambda _t, _rev, refs: refs == (REF,),
            source_current=lambda *_: True,
        )["receipt"]["receipt_sha256"]
    for actor in (OWNER, other):
        out = readback(stream, expectation(deal, [first, second]), owner=actor)
        assert (
            out["actor_binding"] == "ACTOR_MISMATCH"
            and out["expectation_state"] == "MISMATCH"
        )
    assert count(sessions, OwnerCoverageReceipt) == 2


def test_unauthorized_and_cross_owner_card_fail_closed(stream):
    for other in (
        replace(OWNER, role="viewer"),
        replace(OWNER, organization_id="sionika"),
    ):
        with pytest.raises(PermissionError):
            readback(stream, owner=other)
    with pytest.raises(LookupError):
        readback(stream, deal="DL-M-nonexistent")
    with pytest.raises(ValueError):
        CoverageReceiptReadRequest(
            correlation_id="r", deal_id=stream[2], actor_id="attacker"
        )


def test_dirty_session_no_autoflush_and_corrupt_chain_held(stream):
    base, sessions, deal, _, _, _, command, write = stream
    pin = write(command())["receipt"]["receipt_sha256"]
    req = CoverageReceiptReadRequest(correlation_id="r", deal_id=deal)
    with sessions() as se:
        row = se.scalar(select(OwnerCoverageReceipt))
        row.receipt_sha256 = "f" * 64
        with pytest.raises(RegisterConflict, match="clean read transaction"):
            get_coverage_receipt_readback(se, OWNER, req, catalog=base.catalog, now=NOW)
        se.rollback()
    assert readback(stream)["tail_receipt_sha256"] == pin
    # Deliberate corruption of the disposable test DB only.
    with sessions.begin() as se:
        se.scalar(select(OwnerCoverageReceipt)).receipt_sha256 = "f" * 64
    with pytest.raises(RegisterConflict):
        readback(stream)
    assert count(sessions, OwnerCoverageReceipt) == 1


def test_stream_changed_between_reads_held(stream, monkeypatch):
    from src.modules.owner_manual_register import coverage_receipt_readback as module

    _, sessions, _deal, _, _, _, command, write = stream
    write(command())
    actual = module._observation
    calls = []

    def change(*args):
        observed = actual(*args)
        calls.append(1)
        return observed if len(calls) == 1 else (observed[0] + 1, *observed[1:])

    monkeypatch.setattr(module, "_observation", change)
    with pytest.raises(RegisterConflict, match="stream changed"):
        readback(stream)
    assert count(sessions, OwnerCoverageReceipt) == 1


def test_digest_domain_order_duplicate_and_shape():
    pins = ["a" * 64, "b" * 64]
    assert ordered_coverage_receipt_digest(
        "DL-M-1", pins
    ) != ordered_coverage_receipt_digest("DL-M-1", pins[::-1])
    assert ordered_coverage_receipt_digest(
        "DL-M-1", pins
    ) != ordered_coverage_receipt_digest("DL-M-2", pins)
    for bad in (["a" * 64, "a" * 64], ["x"], [{}], "a" * 64):
        with pytest.raises(ValueError):
            ordered_coverage_receipt_digest("DL-M-1", bad)
    with pytest.raises(ValueError):
        CoverageReceiptExpectation(
            registry_revision=1,
            analysis_revision=0,
            coverage_revision=2,
            receipt_count=1,
            ordered_receipt_chain_sha256="a" * 64,
        )


def test_typed_response_rejects_inconsistent_positive_claim(stream):
    out = readback(stream)
    with pytest.raises(ValueError):
        CoverageReceiptReadback.model_validate(
            {
                **out,
                "expectation_state": "EXACT_MATCH",
                "expected_revision_match": True,
                "expected_count_match": True,
                "expected_chain_match": True,
            }
        )


def test_registry_revision_change_at_final_read_held(stream, monkeypatch):
    from types import SimpleNamespace

    from src.modules.owner_manual_register import coverage_receipt_readback as module

    _, sessions, _, _, _, _, command, write = stream
    write(command())
    real = module.analysis._anchor
    calls = []

    def changed(*args, **kwargs):
        original = real(*args, **kwargs)
        calls.append(1)
        return (
            SimpleNamespace(
                revision=original.revision + 1, archived_at=original.archived_at
            )
            if len(calls) == 4
            else original
        )

    monkeypatch.setattr(module.analysis, "_anchor", changed)
    with pytest.raises(RegisterConflict, match="changed during observation"):
        readback(stream)
    assert count(sessions, OwnerCoverageReceipt) == 1
