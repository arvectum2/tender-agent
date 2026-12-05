import pytest

from src.modules.tender_connectors.mos_portal.public_auction import (
    detail_row,
    list_row,
    query,
)


def listing():
    return {"auctionId": 123, "tradeType": 1, "id": "Auction123", "number": "123",
            "name": "Товар", "stateId": 19000004, "stateName": "Проведена",
            "customers": [{"name": "Заказчик", "inn": "1234567890"}],
            "winner": {"name": "Поставщик", "inn": "123456789012"},
            "startPrice": 100, "auctionCurrentPrice": 80, "offerCount": 3}


def test_finished_status_and_aggregate_only():
    row = list_row(listing())
    assert row["state"] == "finished"
    result = detail_row({"id": 123, "name": "Товар", "state": {"id": 19000004},
                         "startCost": 100, "lastBetCost": 80, "contractCost": None,
                         "items": [{"id": 2, "skuId": 3, "name": "Товар", "currentValue": 2,
                                    "costPerUnit": 50}]}, row)
    assert result["initial_position_sum_matches"]
    assert result["items"][0]["winning_unit_price_rub"] is None
    assert result["signed_contract_amount"] is None


def test_conflicts_and_no_wrong_state_mapping():
    assert list_row(listing() | {"stateId": 19000005})["state"] == "canceled"
    with pytest.raises(ValueError):
        list_row(listing() | {"id": "Auction124"})
    with pytest.raises(ValueError, match="status"):
        detail_row({"id": 123, "state": {"id": 19000005}}, list_row(listing()))
    assert query()["filter"]["auctionSpecificFilter"]["stateIdIn"] == [19000004, 19000008]

@pytest.mark.parametrize("variant", ["invalid-json", "wrong-state", "boolean-skip", "float-take",
                                     "extra-filter", "duplicate-query", "too-many-rows", "valid"])
def test_list_receipt_query_provenance(tmp_path,variant):
    import hashlib
    import json
    from urllib.parse import urlencode

    from scripts.research.replay_mos_paper_economics import load
    from src.modules.tender_connectors.mos_portal.public_auction import LIST

    q=query(0,1)
    if variant=="wrong-state":
        q["filter"]["auctionSpecificFilter"]["stateIdIn"]=[19000002]
    elif variant=="boolean-skip":
        q["skip"]=False
    elif variant=="float-take":
        q["take"]=1.0
    elif variant=="extra-filter":
        q["filter"]["extra"]="unexpected"
    value="invalid-json" if variant=="invalid-json" else json.dumps(q)
    params=[("queryDto",value)]
    if variant=="duplicate-query":
        params.append(("queryDto",value))
    raw=json.dumps({"items":[listing()]*(2 if variant=="too-many-rows" else 1)}).encode()
    sha=hashlib.sha256(raw).hexdigest()
    path=tmp_path/("list-"+sha+".json")
    path.write_bytes(raw)
    receipt={"url":LIST+"?"+urlencode(params),"file":path.name,"sha256":sha,"status":200}
    if variant=="valid":
        assert load(tmp_path,receipt,LIST,"queryDto")["items"]==[listing()]
    else:
        with pytest.raises(ValueError,match="query|list"):
            load(tmp_path,receipt,LIST,"queryDto")


@pytest.mark.parametrize("variant", ["bool-trade", "float-trade", "reversed-dates"])
def test_list_rejects_noninteger_trade_type_and_reversed_dates(variant):
    raw = listing() | {"beginDate": "13.11.2026 10:00:00", "endDate": "13.11.2026 12:00:00"}
    assert list_row(raw)["begin_raw"] == raw["beginDate"]
    if variant == "bool-trade":
        raw["tradeType"] = True
    elif variant == "float-trade":
        raw["tradeType"] = 1.0
    else:
        raw["endDate"] = "12.11.2026 12:00:00"
    with pytest.raises(ValueError):
        list_row(raw)
