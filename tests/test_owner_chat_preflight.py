from copy import deepcopy

import pytest
import test_owner_chat_service as existing
from test_owner_chat_service import call, create_request

from src.modules.owner_manual_register.chat_preflight import (
    ReviewedOwnerTurn,
    plan_exact_read_batch,
    plan_exact_reads,
    plan_owner_lifecycle,
    plan_owner_read,
)
from src.modules.owner_manual_register.chat_service import SCHEMA, _sha
from src.modules.owner_manual_register.submission_reconcile import ReconciliationHold

service_fixture = existing.fixture

P = "0372200119126000028"
Q = "0372200119126000029"


def args(deal="DL-FIXTURE", proc=P, suffix="1"):
    return {
        "procedure_id": proc,
        "deal_id": deal,
        "search_correlation_id": f"search:{suffix}",
        "get_correlation_id": f"get:{suffix}",
    }


def turn(utterance, row):
    return ReviewedOwnerTurn(
        organization_id=row["organization_id"],
        law=row["law"],
        procedure_id=row["reported_procedure_id"],
        deal_id=row["deal_id"],
        registry_revision=row["revision"],
        evidence_ref="owner-chat:fixture",
        evidence_sha256="a" * 64,
        reason="Explicit owner utterance",
        utterance=utterance,
        utterance_sha256=_sha(utterance),
    )


def envelope(op, correlation_id, **data):
    return {
        "schema": SCHEMA,
        "operation": op,
        "correlation_id": correlation_id,
        "state": "READBACK_PASS",
        "data": data,
    }


def data(utterance, **changes):
    r = {
        "deal_id": "DL-FIXTURE",
        "organization_id": "arvectum",
        "revision": 1,
        "identity": {"native_id": None, "lot_confirmed": False, "lot_id": None},
        "reported_procedure_id": P,
        "reported_lot": None,
        "law": "44",
        "source": "OWNER_REPORTED",
        "archived": False,
        "submitted": False,
        "owner_outcome": "PENDING",
        "owner_decision": "UNDECIDED",
        "handoffs": [],
        "offer_kopecks": None,
        "award_kopecks": None,
        "submitted_date": None,
        "submitted_at_utc": None,
        "outcome_date": None,
        "outcome_at_utc": None,
        "reported_contract_state": None,
        "reported_contract_kopecks": None,
        "owner_place": None,
        "competitor_winner_kopecks": None,
        **changes,
    }
    rr = deepcopy(r)
    for k in ("organization_id", "reported_lot", "handoffs"):
        rr.pop(k)
    reads = plan_exact_reads(**args())
    search = envelope(
        "tender_search",
        "search:1",
        scope="OWNER_REGISTER_ONLY",
        rows=[rr],
        matched_count=1,
        next_after_deal_id=None,
    )
    readback = envelope("tender_get", "get:1", tender=r)
    return (
        search,
        readback,
        turn(utterance, r),
        {
            "search_request": reads[0]["args"],
            "get_request": reads[1]["args"],
            "correlation_id": "update:1",
        },
    )


def plan(utterance, **changes):
    s, g, t, kw = data(utterance, **changes)
    return plan_owner_lifecycle(s, g, t, **kw)


@pytest.mark.parametrize(
    "utterance,changes,operation,payload",
    [
        (
            "Подался за 36 000 рублей",
            {},
            "RECORD_SUBMITTED",
            {"submit": {"offer_kopecks": 3600000}},
        ),
        ("Подал заявку", {}, "RECORD_SUBMITTED", {"submit": {}}),
        (
            "По закупке №" + P + ": подался за 36000 ₽",
            {},
            "RECORD_SUBMITTED",
            {"submit": {"offer_kopecks": 3600000}},
        ),
        (
            "По этой закупке NO GO",
            {},
            "RECORD_DECISION",
            {"decision": {"owner_decision": "NO_GO"}},
        ),
        (
            "Мы выиграли закупку",
            {"submitted": True},
            "RECORD_OUTCOME",
            {"outcome": {"owner_outcome": "WON"}},
        ),
        (
            "Мы проиграли",
            {"submitted": True},
            "RECORD_OUTCOME",
            {"outcome": {"owner_outcome": "LOST"}},
        ),
        (
            "Мы заняли второе место",
            {"submitted": True},
            "RECORD_OUTCOME",
            {"outcome": {"owner_outcome": "SECOND_PLACE"}},
        ),
    ],
)
def test_narrow_explicit_command_mapping(utterance, changes, operation, payload):
    draft = plan(utterance, **changes)
    assert draft["tool"] == "tender_update" and draft["native_gate"] == "REQUIRED"
    c = draft["args"]["command"]
    assert c["operation"] == operation and c["expected_revision"] == 1
    assert all(c[k] == v for k, v in payload.items())
    assert draft["request_sha256"] == _sha(draft["args"])
    assert "edit" not in c and "ranking" not in c
    assert "organization_id" not in draft["args"]
    assert draft == plan(utterance, **changes)


@pytest.mark.parametrize(
    "x",
    [
        "думаю, NO GO",
        "не подался",
        "подался за 36000 или 72000 рублей",
        "рекомендация NO GO",
        "«Мы выиграли»",
        "мы выиграли?",
        "Контракт подписан",
        "подался за 36 тысяч рублей",
        "подался за 36000,01 рубля",
        "подался за 36 000 рублей; мы выиграли",
        "по закупке №" + Q + ": подался",
        "по закупке " + P + " и " + Q + " подался",
        "подался\nза 36000 рублей",
        "подался за 36 00 рублей",
    ],
)
def test_adversarial_or_not_exact_owner_phrase_holds(x):
    with pytest.raises(ReconciliationHold):
        plan(x)


@pytest.mark.parametrize(
    "utterance,changes",
    [
        ("подался", {"owner_decision": "NO_GO"}),
        ("подался", {"owner_outcome": "WON"}),
        ("подался за 36000 рублей", {"offer_kopecks": 7200000}),
        ("подался за 36000 рублей", {"submitted": True, "offer_kopecks": None}),
        ("no go", {"submitted": True}),
        ("no go", {"owner_decision": "GO"}),
        ("no go", {"reported_contract_state": "SIGNED"}),
        ("мы выиграли", {}),
        ("мы выиграли", {"submitted": True, "owner_outcome": "LOST"}),
        ("мы проиграли", {"submitted": True, "reported_contract_state": "SIGNED"}),
        ("мы выиграли", {"submitted": True, "owner_place": 1}),
        ("подался", {"reported_lot": "LOT-2"}),
        ("подался", {"handoffs": [{"state": "PENDING"}]}),
    ],
)
def test_state_conflict_requires_review(utterance, changes):
    with pytest.raises(ReconciliationHold):
        plan(utterance, **changes)


def test_same_recorded_fact_is_noop():
    assert plan("подался", submitted=True) is None
    assert (
        plan("подался за 36000 рублей", submitted=True, offer_kopecks=3600000) is None
    )
    assert plan("no go", owner_decision="NO_GO") is None
    assert plan("мы выиграли", submitted=True, owner_outcome="WON") is None


@pytest.mark.parametrize(
    "case",
    [
        "cursor",
        "multiple",
        "foreign",
        "lot",
        "missinglot",
        "query",
        "request",
        "source",
        "correlation",
        "utterance",
    ],
)
def test_identity_readback_and_owner_turn_binding(case):
    s, g, t, kw = data("подался")
    if case == "cursor":
        s["data"]["next_after_deal_id"] = "DL-OTHER"
    elif case == "multiple":
        s["data"]["matched_count"] = 2
    elif case == "foreign":
        g["data"]["tender"]["organization_id"] = "other-org"
    elif case == "lot":
        g["data"]["tender"]["reported_lot"] = "lot-2"
    elif case == "missinglot":
        del g["data"]["tender"]["reported_lot"]
    elif case == "query":
        kw["search_request"]["include_archived"] = False
    elif case == "request":
        kw["search_request"]["law"] = "44"
    elif case == "source":
        s["data"]["scope"] = "ADMITTED_DTR_ONLY"
    elif case == "correlation":
        g["correlation_id"] = "other-get"
    else:
        t = t.model_copy(update={"utterance": "no go"})
    with pytest.raises(ReconciliationHold):
        plan_owner_lifecycle(s, g, t, **kw)


def test_read_mapping_correct_waiting_filter_and_explicit_registry():
    pending = plan_owner_read(
        "Покажи все закупки, по которым ожидаются результаты", correlation_id="list:1"
    )
    assert pending["tool"] == "tender_search"
    assert (
        pending["args"]["submitted"] is True
        and pending["args"]["owner_outcome"] == "PENDING"
    )
    assert pending["args"]["include_archived"] is False
    assert (
        plan_owner_read("Покажи реестр закупок", correlation_id="list:2")["tool"]
        == "tender_list"
    )
    exact = plan_owner_read("Найди закупку №" + P, correlation_id="find:1")
    assert (
        exact["args"]["procedure_id"] == P and exact["args"]["include_archived"] is True
    )
    with pytest.raises(ReconciliationHold):
        plan_owner_read("Найди подходящие закупки", correlation_id="find:2")


def test_batch_bounded_read_only_and_distinct():
    plans = plan_exact_read_batch([args(), args("DL-OTHER", Q, "2")])
    assert [p["tool"] for p in plans] == ["tender_search", "tender_get"] * 2
    for bad in ([], [args()] * 2, [args(), args("DL-OTHER", Q, "1")], [args()] * 5):
        with pytest.raises(ReconciliationHold):
            plan_exact_read_batch(bad)


def test_real_service_readbacks_denied_without_grant_then_protected_fixture(
    service_fixture,
):
    svc, _ = service_fixture
    created = call(svc, "tender_create", create_request(number=P))["data"]["tender"]
    read = plan_exact_reads(**args(created["deal_id"]))
    search, before = [call(svc, x["tool"], x["args"]) for x in read]
    draft = plan_owner_lifecycle(
        search,
        before,
        turn("Подался за 36 000 рублей", created),
        search_request=read[0]["args"],
        get_request=read[1]["args"],
        correlation_id="update:1",
    )
    assert call(svc, draft["tool"], draft["args"], grant=False)["state"] == "DENIED"
    committed = call(svc, draft["tool"], draft["args"])
    assert committed["state"] == "COMMITTED_READBACK_PASS"
    after = call(
        svc,
        "tender_get",
        {"correlation_id": "get:after", "deal_id": created["deal_id"]},
    )["data"]["tender"]
    assert after["submitted"] is True and after["offer_kopecks"] == 3600000
    assert after["revision"] == created["revision"] + 1
    assert (
        after["owner_decision"] == "UNDECIDED" and after["owner_outcome"] == "PENDING"
    )
    assert after["submitted_date"] is None and after["handoffs"] == []
