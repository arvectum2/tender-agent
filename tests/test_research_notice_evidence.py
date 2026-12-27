from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from scripts.research.notice_evidence import (
    ClockStatus,
    DocumentBinding,
    Lifecycle,
    LifecycleEvidence,
    LotKind,
    MissingReason,
    NoticeIdentity,
    NoticeObservation,
    OfficialLocator,
    OriginalDisposition,
    PositionEvidence,
    PriceBasis,
    RecordedAliasEvidence,
    RevisionEvidence,
    RevisionRelation,
    SourceClock,
    SourceMode,
    SourcePrice,
    compare_revisions,
    source_clock,
)
from scripts.research.source_catalog import SourceIdentity

A = NoticeIdentity(
    "eis", SourceIdentity("eis", "44fz", "001"), LotKind.EXPLICIT_LOT, "1"
)
B = NoticeIdentity(
    "eis", SourceIdentity("eis", "223fz", "001"), LotKind.EXPLICIT_LOT, "1"
)
REV = RevisionEvidence(A, "1" * 64, "r1")
DOC = DocumentBinding(REV, "doc-1", OriginalDisposition.ACQUIRED, "2" * 64, "3" * 64)


def test_exact_keys_and_unconfirmed_lot():
    assert A.dedup_key != B.dedup_key
    assert A.dedup_key != replace(A, lot_id="2").dedup_key
    assert A.dedup_key != replace(A, authority_id="other").dedup_key
    assert replace(A, lot_kind=LotKind.UNCONFIRMED, lot_id=None).dedup_key is None
    assert (
        replace(A, lot_kind=LotKind.NOTICE_ONLY, lot_id=None).dedup_key != A.dedup_key
    )
    with pytest.raises(ValueError):
        replace(A, lot_id=None)
    with pytest.raises(ValueError):
        replace(A, lot_kind=LotKind.NOTICE_ONLY)
    with pytest.raises(ValueError):
        replace(A, lot_id=" 1")
    with pytest.raises(ValueError):
        replace(A, lot_id="x" + chr(0x202E))
    with pytest.raises(ValueError):
        replace(A, source_identity=SourceIdentity("eis", "44fz", "x" + chr(0x202E)))


@pytest.mark.parametrize(
    "raw", ["2026-12-27", "2026-12-27T13:00:00", "2026-12-27 13:00:00"]
)
def test_naive_time_not_utc(raw):
    result = source_clock(raw)
    assert result.raw == raw and result.status is ClockStatus.NAIVE_UNCONFIRMED
    assert result.utc is None
    with pytest.raises(ValueError):
        SourceClock(
            raw, ClockStatus.EXPLICIT_OFFSET, datetime(2026, 12, 27, tzinfo=UTC)
        )


def test_explicit_offset_and_missing_time():
    x = source_clock("2026-12-27T13:00:00+03:00")
    assert x.utc == datetime(2026, 12, 27, 10, tzinfo=UTC)
    assert x.status is ClockStatus.EXPLICIT_OFFSET
    assert (
        source_clock("2026-12-27T13:00:00-00:00").status
        is ClockStatus.OFFSET_UNCONFIRMED
    )
    assert source_clock("2026-12-27T13:00:00-00:00").utc is None
    assert source_clock(None).status is ClockStatus.ABSENT
    with pytest.raises(ValueError):
        SourceClock(
            x.raw,
            x.status,
            datetime(2026, 12, 27, 13, tzinfo=timezone(timedelta(hours=3))),
        )


@pytest.mark.parametrize(
    "raw",
    [
        "not date",
        "2026-02-31T00:00:00Z",
        "2026-02-31T00:00:00-00:00",
        "2026-12-27T25:00:00-00:00",
        "2026-12-27X13:00:00Z",
        "2026-12-27T13:00:00.1234567Z",
        "2026-12-27T13:00:00+03:00:01",
        "2026-12-27T13:00:00+03:60",
        "2026-12-27T13:00:00+24:00",
        "0001-01-01T00:00:00+03:00",
    ],
)
def test_invalid_or_precision_not_silently_retained(raw):
    assert source_clock(raw).status is ClockStatus.INVALID
    assert source_clock(raw).utc is None


def test_revision_identity_and_conflict():
    assert compare_revisions(REV, REV) is RevisionRelation.SAME_BYTES
    assert (
        compare_revisions(REV, replace(REV, identity=B))
        is RevisionRelation.INCOMPARABLE
    )
    assert (
        compare_revisions(REV, replace(REV, original_sha256="2" * 64))
        is RevisionRelation.CONFLICT
    )
    assert (
        compare_revisions(REV, replace(REV, native_revision_id="r2"))
        is RevisionRelation.CONFLICT
    )
    assert (
        compare_revisions(
            REV, replace(REV, native_revision_id="r2", original_sha256="2" * 64)
        )
        is RevisionRelation.INCOMPARABLE
    )
    unknown = replace(
        REV, identity=replace(A, lot_kind=LotKind.UNCONFIRMED, lot_id=None)
    )
    assert compare_revisions(unknown, unknown) is RevisionRelation.INCOMPARABLE


def test_recorded_order_only_same_policy():
    a = replace(REV, source_order=1, ordering_policy_sha256="a" * 64)
    b = replace(a, original_sha256="4" * 64, native_revision_id="r2", source_order=2)
    assert compare_revisions(a, b) is RevisionRelation.OLDER
    assert compare_revisions(b, a) is RevisionRelation.NEWER
    assert compare_revisions(a, replace(b, source_order=1)) is RevisionRelation.CONFLICT
    assert (
        compare_revisions(a, replace(b, ordering_policy_sha256="b" * 64))
        is RevisionRelation.INCOMPARABLE
    )
    assert compare_revisions(a, replace(a, source_order=2)) is RevisionRelation.CONFLICT
    with pytest.raises(ValueError):
        replace(a, source_order=True)
    with pytest.raises(ValueError):
        replace(a, ordering_policy_sha256=None)


def test_original_derivative_and_missing_binding():
    p = PositionEvidence(DOC, "page 2 row 4", "2" * 64, "3" * 64)
    assert p.document.revision == REV
    missing = DocumentBinding(REV, "doc-2", OriginalDisposition.RESTRICTED)
    assert missing.original_sha256 is None
    with pytest.raises(ValueError):
        replace(missing, original_sha256="2" * 64)
    with pytest.raises(ValueError):
        replace(DOC, original_sha256=None)
    with pytest.raises(ValueError):
        PositionEvidence(missing, "row 1", "2" * 64, "3" * 64)
    with pytest.raises(ValueError):
        replace(p, derived_sha256="4" * 64)
    with pytest.raises(ValueError):
        replace(p, original_sha256="4" * 64)
    with pytest.raises(ValueError):
        PositionEvidence(replace(DOC, derived_sha256=None), "row 1", "2" * 64, "3" * 64)


def test_alias_not_heuristic_dedup():
    x = RecordedAliasEvidence(A, B, "5" * 64, "6" * 64)
    assert x.left.dedup_key != x.right.dedup_key
    with pytest.raises(ValueError):
        replace(x, official_mapping_sha256="")
    with pytest.raises(ValueError):
        replace(x, right=A)
    with pytest.raises(ValueError):
        replace(x, right=replace(B, lot_kind=LotKind.UNCONFIRMED, lot_id=None))
    with pytest.raises(ValueError):
        replace(x, right=replace(B, lot_kind=LotKind.NOTICE_ONLY, lot_id=None))


def test_quarantined_captured_bytes_are_not_accepted():
    q = DocumentBinding(
        REV, "doc-q", OriginalDisposition.QUARANTINE, captured_sha256="a" * 64
    )
    assert q.original_sha256 is None and q.captured_sha256 == "a" * 64
    with pytest.raises(ValueError):
        PositionEvidence(q, "row 1", "a" * 64, "b" * 64)
    with pytest.raises(ValueError):
        replace(DOC, captured_sha256="9" * 64)


def test_official_locator_exact_host_and_query_contract():
    """Canonical registry link may have its documented stable ID parameter."""
    u = OfficialLocator(
        "https://official.invalid/card?regNumber=123",
        "official.invalid",
        ("regNumber",),
    )
    assert u.authority_host == "official.invalid"
    for bad in (
        "http://official.invalid/card",
        "https://foreign.invalid/card",
        "https://user@official.invalid/card",
        "https://official.invalid/card#x",
        "https://official.invalid/card?regNumber=1&regNumber=2",
        "https://official.invalid/card?token=secret",
        "https://official.invalid/card?regNumber=%00",
        "https://official.invalid/a/../card",
        "https://official.invalid/a/%2e%2e/card",
        "https://official.invalid/a/%252e%252e/card",
        "https://official.invalid/%E2%80%AEcard",
        "https://official.invalid/%C2%85card",
        "https://official.invalid/card?regNumber=%252F",
    ):
        with pytest.raises(ValueError):
            replace(u, url=bad)
    with pytest.raises(ValueError):
        OfficialLocator(
            "https://official.invalid/card?sessionToken=abc",
            "official.invalid",
            ("sessionToken",),
        )


def test_source_price_and_lifecycle_no_invented_fields():
    p = SourcePrice("2000000.00", Decimal("2000000.00"), "RUB", PriceBasis.LOT)
    assert p.amount == Decimal(2000000)
    assert SourcePrice("12 000,00", None, "RUB", PriceBasis.UNKNOWN).amount is None
    for bad in (Decimal("NaN"), Decimal(-1), Decimal("2000000.01"), 2000000):
        with pytest.raises(ValueError):
            replace(p, amount=bad)
    with pytest.raises(ValueError):
        replace(p, currency=None)
    unknown = LifecycleEvidence(
        "19000005", SourceMode.UNKNOWN, "19000008", Lifecycle.UNKNOWN
    )
    assert unknown.status is Lifecycle.UNKNOWN
    with pytest.raises(ValueError):
        replace(unknown, status=Lifecycle.CANCELLED)
    with pytest.raises(ValueError):
        LifecycleEvidence(
            None, SourceMode.OPEN_COMPETITIVE, "active", Lifecycle.OPEN, "5" * 64
        )
    observed = LifecycleEvidence(
        "open session", SourceMode.OPEN_COMPETITIVE, "active", Lifecycle.OPEN, "5" * 64
    )
    assert observed.status is Lifecycle.OPEN


def test_notice_missing_reasons_and_distinct_organizer():
    obs = NoticeObservation(
        revision=REV,
        observed_utc=datetime(2026, 12, 27, tzinfo=UTC),
        source_receipt_sha256="7" * 64,
        parser_revision="candidate/1",
        title="Synthetic title",
        buyer=None,
        organizer="Synthetic organizer",
        locator=None,
        publication=source_clock("2026-12-26T10:00:00"),
        deadline=source_clock(None),
        price=SourcePrice(None, None, None, PriceBasis.UNKNOWN),
        lifecycle=LifecycleEvidence(None, SourceMode.UNKNOWN, None, Lifecycle.UNKNOWN),
        missing_fields=tuple(
            (key, MissingReason.SOURCE_UNKNOWN)
            for key in (
                "buyer",
                "locator",
                "publication",
                "deadline",
                "price",
                "mode",
                "status",
            )
        ),
    )
    assert obs.buyer is None and obs.organizer == "Synthetic organizer"
    with pytest.raises(ValueError):
        replace(obs, missing_fields=obs.missing_fields[:-1])
    with pytest.raises(ValueError):
        replace(obs, buyer=obs.organizer)
    with pytest.raises(ValueError):
        replace(
            obs, missing_fields=obs.missing_fields + (("title", MissingReason.ABSENT),)
        )
