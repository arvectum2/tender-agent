from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from src.modules.owner_manual_register.chat_service import SCHEMA
from src.modules.owner_manual_register.result_watch import (
    OfficialObservation,
    WatchHold,
    archived_notice_rows,
    build_result_watch,
)

NOW = datetime(2026, 12, 30, 18, tzinfo=UTC)
PROC = "0000000000000000001"
PROC2 = "0000000000000000002"


def row(id="a", procedure=PROC, **kw):
    return {
        "deal_id": id,
        "revision": 1,
        "source": "OWNER_REPORTED",
        "law": "44",
        "submitted": True,
        "archived": False,
        "owner_outcome": "PENDING",
        "reported_procedure_id": procedure,
        "identity": {"native_id": None, "lot_confirmed": False, "lot_id": None},
        **kw,
    }


def page(rows, n=None, cursor=None):
    return {
        "schema": SCHEMA,
        "operation": "tender_list",
        "state": "READBACK_PASS",
        "data": {
            "scope": "OWNER_REGISTER_ONLY",
            "matched_count": len(rows) if n is None else n,
            "rows": rows,
            "next_after_deal_id": cursor,
        },
    }


def obs(proc=PROC, **kw):
    base = OfficialObservation(
        "44",
        proc,
        "a" * 64,
        "notice-v1",
        "CURRENT_VERIFIED",
        NOW - timedelta(minutes=5),
        deadline_utc=NOW + timedelta(days=1),
    )
    return replace(base, **kw)


def detail(r, **kw):
    return {
        "schema": SCHEMA,
        "operation": "tender_get",
        "state": "READBACK_PASS",
        "correlation_id": "get:" + r["deal_id"],
        "data": {"tender": {"reported_lot": None, **deepcopy(r), **kw}},
    }


def plan(rows, observations=()):
    return build_result_watch(
        [page(rows)],
        observations,
        now=NOW,
        exact_readbacks=[detail(r) for r in rows],
    )


def test_pending_submitted_distinguished_from_reviewed_archived_and_recorded():
    rows = [
        row(),
        row("b", PROC2, submitted=False),
        row("c", archived=True),
        row("d", owner_outcome="LOST"),
    ]
    result = plan(rows)
    assert [x["deal_id"] for x in result["rows"]] == ["a"]
    assert (
        result["rows"][0]["state"] == "IDENTITY_REVIEW"
    )  # duplicate archive/procedure hold
    assert result["counts"] == {
        "archived": 1,
        "outcome_recorded": 1,
        "pending_not_submitted": 1,
        "pending_submitted": 1,
    }
    assert result["official_market_absence_proven"] is False


def test_deadline_and_result_queue_priorities_and_stable_order():
    a = obs(PROC, stage="FINAL_PROTOCOL", result_id="official-protocol-17")
    b = obs(PROC2, deadline_utc=NOW - timedelta(days=2))
    result = plan([row("a", PROC2), row("b")], [a, b])
    items = result["rows"]
    assert [i["deal_id"] for i in items] == ["b", "a"]
    assert items[0]["state"] == "OFFICIAL_RESULT_REVIEW"
    assert items[0]["official_result_id"] == "official-protocol-17"
    assert items[0]["owner_participant_match"] == "NOT_ESTABLISHED"
    assert "owner_outcome" not in items[0]
    assert items[1]["state"] == "CHECK_OFFICIAL_RESULT"


def test_archived_deadline_and_stale_current_not_promoted():
    for source in (
        obs(source_scope="ARCHIVED_ONLY"),
        obs(observed_at=NOW - timedelta(hours=2)),
    ):
        item = plan([row()], [source])["rows"][0]
        assert item["state"] == "CHECK_CURRENT_REVISION"
        assert item["current_verified"] is False
        assert item["deadline_utc"] == source.deadline_utc.isoformat()
    result = plan(
        [row()],
        [
            obs(
                stage="FINAL_PROTOCOL",
                result_id="held-id",
                source_scope="ARCHIVED_ONLY",
            )
        ],
    )
    assert result["rows"][0]["official_result_id"] == "held-id"
    assert result["rows"][0]["state"] == "CHECK_CURRENT_REVISION"


def test_unique_fresh_notice_does_not_inherit_archived_result():
    stale = obs(
        stage="FINAL_PROTOCOL", result_id="old-id", source_scope="ARCHIVED_ONLY"
    )
    item = plan([row()], [stale, obs(notice_revision="notice-v2")])["rows"][0]
    assert item["notice_revision"] == "notice-v2"
    assert item["official_result_id"] is None
    assert item["state"] == "MONITOR_BEFORE_DEADLINE"


@pytest.mark.parametrize(
    "records",
    [
        [
            obs(stage="FINAL_PROTOCOL", result_id="a"),
            obs(stage="FINAL_PROTOCOL", result_id="b"),
        ],
        [obs(), obs(notice_revision="notice-v2")],
        [obs(), obs(deadline_utc=NOW)],
    ],
)
def test_disagreement_is_not_a_winner(records):
    item = plan([row()], records)["rows"][0]
    assert item["state"] == "SOURCE_CONFLICT" and item["official_result_id"] is None


@pytest.mark.parametrize(
    "identity",
    [
        {"native_id": None, "lot_confirmed": True, "lot_id": "lot2"},
        {"native_id": PROC2, "lot_confirmed": False, "lot_id": None},
    ],
)
def test_no_lot_nor_second_identity_inference(identity):
    rs = row(identity=identity)
    item = plan([rs], [obs(stage="FINAL_PROTOCOL", result_id="result")])["rows"][0]
    assert item["state"] == "IDENTITY_REVIEW" and item["official_result_id"] is None


def test_missing_or_law_not_supported_cannot_map_official_result():
    rows = [row(procedure=None), row("b", law="OTHER")]
    assert all(x["state"] == "IDENTITY_REVIEW" for x in plan(rows, [obs()])["rows"])


def test_lot_observation_does_not_map_to_procedure_only_record():
    item = plan([row()], [obs(lot_id="lot-2", stage="FINAL_PROTOCOL", result_id="r")])[
        "rows"
    ][0]
    assert item["state"] == "IDENTITY_REVIEW" and item["official_result_id"] is None


def test_wrong_procedure_never_joins_by_price():
    item = plan(
        [row(offer_kopecks=123)], [obs(PROC2, stage="FINAL_PROTOCOL", result_id="r")]
    )["rows"][0]
    assert item["state"] == "CHECK_DEADLINE" and item["official_result_id"] is None


def test_paginated_cursor_and_complete_census():
    a, b = row(), row("b", PROC2)
    good = build_result_watch([page([a], 2, "a"), page([b], 2)], [], now=NOW)
    assert good["counts"]["pending_submitted"] == 2
    assert good["snapshot_consistency"] == "PAGINATED_READBACK_NOT_ATOMIC"
    for bad in (
        [page([a], 2)],
        [page([a], 2, "a"), page([a], 2)],
        [page([a], 2, "wrong"), page([b], 2)],
        [page([a], 2, "a"), page([b], 3)],
    ):
        with pytest.raises(WatchHold):
            build_result_watch(bad, [], now=NOW)


def test_admitted_dtr_adapter_validated_archive_without_current_inference():
    response = {
        "schema": SCHEMA,
        "operation": "tender_market_candidates",
        "state": "READBACK_PASS",
        "data": {
            "scope": "ADMITTED_DTR_ONLY",
            "source_state": "DATED_ARCHIVE_ONLY",
            "current_market_complete": False,
            "market_absence_proven": False,
            "truncated": False,
            "source_report_sha256": "f" * 64,
            "observed_at_utc": NOW.isoformat(),
            "rows": [
                {
                    "law": "44",
                    "procedure_id": PROC,
                    "lot_confirmed": False,
                    "official_live_status": "UNVERIFIED",
                    "source_revision": "c" * 64,
                    "deadline_utc": (NOW + timedelta(days=1)).isoformat(),
                    "official_url": "https://zakupki.gov.ru/epz/order/notice/ea20/view/common-info.html?regNumber="
                    + PROC,
                }
            ],
        },
    }
    observations = archived_notice_rows(response)
    assert plan([row()], observations)["rows"][0]["state"] == "CHECK_CURRENT_REVISION"
    invalid = deepcopy(response)
    invalid["data"]["rows"][0]["official_url"] = (
        "https://lookalike.example/epz/order/?regNumber=" + PROC
    )
    with pytest.raises(WatchHold):
        archived_notice_rows(invalid)


@pytest.mark.parametrize("case", ["absent", "lot", "missing", "stale", "other"])
def test_official_attachment_requires_exact_detail_with_explicit_no_reported_lot(case):
    r = row()
    d = detail(r)
    if case == "lot":
        d["data"]["tender"]["reported_lot"] = "lot-2"
    elif case == "missing":
        del d["data"]["tender"]["reported_lot"]
    elif case == "stale":
        d["data"]["tender"]["revision"] = 2
    elif case == "other":
        d["data"]["tender"]["deal_id"] = "b"
    result = build_result_watch(
        [page([r])],
        [obs(stage="FINAL_PROTOCOL", result_id="official-id")],
        now=NOW,
        exact_readbacks=[] if case == "absent" else [d],
    )
    item = result["rows"][0]
    assert item["state"] == "IDENTITY_REVIEW"
    assert not item["current_verified"] and item["official_result_id"] is None
    assert result["counts"]["pending_submitted"] == 1


def test_summary_explicit_reported_lot_never_maps():
    r = row(reported_lot="lot-2")
    item = plan([r], [obs(stage="FINAL_PROTOCOL", result_id="official-id")])["rows"][0]
    assert item["state"] == "IDENTITY_REVIEW" and item["official_result_id"] is None
