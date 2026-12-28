from src.modules.owner_manual_register import analysis_service as analysis
from src.modules.owner_manual_register.analysis_coverage import Coverage, TrustedReview
from src.modules.owner_manual_register.analysis_schemas import AnalysisCommand
from src.modules.owner_manual_register.coverage_query import (
    CoverageFilterQuery,
    coverage_view_sha256,
    search_analysis_with_coverage,
)
from src.modules.owner_manual_register.coverage_service import (
    CoverageCommand,
    _field_target,
    get_analysis_with_coverage,
)
from tests.test_owner_analysis_coverage import REF
from tests.test_owner_chat_service import NOW, call, create_request
from tests.test_owner_chat_service import fixture as chat_fixture  # noqa: F401
from tests.test_owner_coverage_stream import OWNER
from tests.test_owner_coverage_stream import stream as coverage_fixture  # noqa: F401


def query(stream, criteria, **opts):
    base, sessions, _deal, receipts, flags, *_ = stream
    with sessions() as se:
        return search_analysis_with_coverage(
            se,
            OWNER,
            CoverageFilterQuery.model_validate({"criteria": criteria, **opts}),
            catalog=base.catalog,
            now=NOW,
            resolve_review=lambda o, t, h, n: receipts[h],
            verify_receipt=lambda r: receipts.get(r.receipt_sha256) == r,
            qualify_refs=lambda t, rev, refs: refs == (REF,),
            source_current=lambda *_: flags["source"],
        )


def cov(field, state):
    return {"field_id": field, "operator": "COVERAGE", "value": state}


def pred(field, op, value):
    return {"field_id": field, "operator": op, "value": value}


def test_full_cohort_scalar_and_revoked_source(request):
    stream = request.getfixturevalue("coverage_fixture")
    base, _sessions, deal, _receipts, flags, _current, command, write = stream
    second = call(base, "tender_create", create_request("second", "67890"))
    assert second["state"] == "COMMITTED_READBACK_PASS"
    write(command())
    result = query(
        stream,
        [
            cov("domain.required", "REVIEWED_NOT_FOUND"),
            pred("domain.required", "STATE", "UNKNOWN"),
        ],
        limit=1,
    )
    assert result["matched_count"] == 1 and result["rows"][0]["deal_id"] == deal
    assert result["rows"][0]["coverage_revision"] == 1
    assert query(stream, [cov("domain.required", "UNRECORDED")])["matched_count"] == 1
    assert query(stream, [cov("domain.required", "NOT_REVIEWED")])["matched_count"] == 0
    flags["source"] = False
    assert (
        query(stream, [cov("domain.required", "REVIEWED_NOT_FOUND")])["matched_count"]
        == 0
    )
    assert query(stream, [cov("domain.required", "UNRECORDED")])["matched_count"] == 2
    assert query(stream, [cov("domain.required", "UNRECORDED")], limit=1)[
        "next_after_deal_id"
    ]


def test_same_repeat_occurrence_mixed_filter(request):
    stream = request.getfixturevalue("coverage_fixture")
    base, sessions, deal, receipts, _flags, _current, _command, write = stream
    rev = 0
    for item, kind in (
        ("manual:00000000-0000-0000-0000-000000000001", "TECHNICAL"),
        ("manual:00000000-0000-0000-0000-000000000002", "LEGAL"),
    ):
        for fid, value in (
            ("requirement_item.kind", kind),
            ("requirement_item.description", "fixture"),
        ):
            with sessions.begin() as se:
                analysis.apply_analysis_command(
                    se,
                    OWNER,
                    AnalysisCommand(
                        deal_id=deal,
                        expected_revision=rev,
                        expected_registry_revision=1,
                        idempotency_key=f"edit-{rev}",
                        operation="SET_OVERRIDE",
                        field_id=fid,
                        item_id=item,
                        fact={"state": "KNOWN", "value": value},
                        reason="fixture",
                    ),
                    catalog=base.catalog,
                    clock=NOW,
                )
            rev += 1
    with sessions() as se:
        snap = analysis.get_analysis(se, OWNER, deal, catalog=base.catalog)
        field = next(
            f
            for f in snap["fields"]
            if f["field_id"] == "requirement_item.description"
            and f["item_id"] == "manual:00000000-0000-0000-0000-000000000002"
        )
        target, _ = _field_target(OWNER, snap, field)
    proof = TrustedReview(
        target=target,
        coverage=Coverage(
            state="REVIEWED_FOUND",
            source_revision=REF.source_revision,
            reviewed_at_utc=NOW.isoformat(),
            evidence_refs=[REF],
            scope="QUALIFIED_DOCUMENT_PACKET",
        ),
        reviewed_at=NOW,
        receipt_sha256="c" * 64,
        field_search_plan_sha256="d" * 64,
        field_search_completed=True,
        provenance="SOURCE_LINKED_UNCLASSIFIED",
    )
    receipts[proof.receipt_sha256] = proof
    write(
        CoverageCommand(
            target=target,
            expected_coverage_revision=0,
            idempotency_key="one-item",
            review_receipt_sha256=proof.receipt_sha256,
        )
    )
    criterion = cov("requirement_item.description", "REVIEWED_FOUND")
    assert (
        query(stream, [criterion, pred("requirement_item.kind", "EQ", "TECHNICAL")])[
            "matched_count"
        ]
        == 0
    )
    assert (
        query(stream, [criterion, pred("requirement_item.kind", "EQ", "LEGAL")])[
            "matched_count"
        ]
        == 1
    )
    # No phantom item: a second deal with no repeated group must not match.
    call(base, "tender_create", create_request("second", "67890"))
    assert (
        query(stream, [cov("requirement_item.description", "UNRECORDED")])[
            "matched_count"
        ]
        == 1
    )


def test_known_sort_complete_cohort_cursor_and_coverage_shape(request):
    import pytest

    stream = request.getfixturevalue("coverage_fixture")
    base, *_ = stream
    for key, number, price in (
        ("second", "67890", 1_000_000),
        ("third", "99999", 9_000_000),
    ):
        body = create_request(key, number)
        body["facts"]["nmc_kopecks"] = price
        assert call(base, "tender_create", body)["state"] == "COMMITTED_READBACK_PASS"
    criteria = [cov("domain.required", "UNRECORDED")]
    options = {
        "sort_field_id": "economics.nmc",
        "sort_currency": "RUB",
        "sort_descending": True,
    }
    full = query(stream, criteria, **options)
    assert full["matched_count"] == 3
    p1 = query(stream, criteria, limit=1, **options)
    p2 = query(
        stream, criteria, limit=2, after_deal_id=p1["next_after_deal_id"], **options
    )
    assert p1["rows"] + p2["rows"] == full["rows"]
    for bad in (
        {**criteria[0], "include_inferred": True},
        {**criteria[0], "unit": "days"},
        {**criteria[0], "value": "UNKNOWN"},
    ):
        with pytest.raises(ValueError):
            CoverageFilterQuery.model_validate({"criteria": [bad]})


def test_missing_repeat_sibling_does_not_create_coverage_address(request):
    stream = request.getfixturevalue("coverage_fixture")
    base, sessions, deal, *_ = stream
    with sessions.begin() as se:
        analysis.apply_analysis_command(
            se,
            OWNER,
            AnalysisCommand(
                deal_id=deal,
                expected_revision=0,
                expected_registry_revision=1,
                idempotency_key="only-kind",
                operation="SET_OVERRIDE",
                field_id="requirement_item.kind",
                item_id="manual:00000000-0000-0000-0000-000000000003",
                fact={"state": "KNOWN", "value": "EXPERIENCE"},
                reason="fixture",
            ),
            catalog=base.catalog,
            clock=NOW,
        )
    kind = pred("requirement_item.kind", "EQ", "EXPERIENCE")
    assert (
        query(stream, [kind, cov("requirement_item.description", "UNRECORDED")])[
            "matched_count"
        ]
        == 0
    )
    # Existing typed state filter still treats absent semantic value as UNKNOWN.
    assert (
        query(stream, [kind, pred("requirement_item.description", "STATE", "UNKNOWN")])[
            "matched_count"
        ]
        == 1
    )


def test_page_digest_detects_source_revocation_without_revision_change(request):
    stream = request.getfixturevalue("coverage_fixture")
    base, sessions, deal, receipts, flags, _current, command, write = stream
    write(command())
    row = query(stream, [cov("domain.required", "REVIEWED_NOT_FOUND")])["rows"][0]

    def card():
        with sessions() as se:
            return get_analysis_with_coverage(
                se,
                OWNER,
                deal,
                catalog=base.catalog,
                now=NOW,
                resolve_review=lambda o, t, h, n: receipts[h],
                verify_receipt=lambda r: receipts.get(r.receipt_sha256) == r,
                qualify_refs=lambda t, rev, refs: refs == (REF,),
                source_current=lambda *_: flags["source"],
            )

    first = card()
    assert coverage_view_sha256(first) == row["coverage_view_sha256"]
    assert (
        coverage_view_sha256({**first, "fields": list(reversed(first["fields"]))})
        == row["coverage_view_sha256"]
    )
    flags["source"] = False
    revoked = card()
    assert all(
        revoked[k] == row[k]
        for k in ("analysis_revision", "registry_revision", "coverage_revision")
    )
    assert coverage_view_sha256(revoked) != row["coverage_view_sha256"]


def test_page_does_not_publish_match_revoked_during_materialization(
    request, monkeypatch
):
    import pytest

    from src.modules.owner_manual_register import coverage_query
    from src.modules.owner_manual_register.service import RegisterConflict

    stream = request.getfixturevalue("coverage_fixture")
    _, _, _, _, flags, _, command, write = stream
    write(command())
    original = coverage_query.get_analysis_with_coverage

    def revoked_before_read(*args, **kwargs):
        flags["source"] = False
        return original(*args, **kwargs)

    monkeypatch.setattr(
        coverage_query, "get_analysis_with_coverage", revoked_before_read
    )
    with pytest.raises(RegisterConflict, match="coverage view changed"):
        query(stream, [cov("domain.required", "REVIEWED_NOT_FOUND")])
