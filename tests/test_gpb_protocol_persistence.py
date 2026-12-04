import pytest

from scripts.research.link_gpb_document_receipts import reconcile_capture_metadata
from scripts.research.persist_gpb_protocol_decisions import attach_decision


def valid_decision():
    from scripts.research.read_gpb_protocol_decisions import parse_decision_lines
    return {"external_id":"etp:1","protocol_sha256":"a"*64,"document_url":"u","parser_schema":"gpb_best_bid_v2",
            **parse_decision_lines(["Начальная (максимальная) цена договора: 100,00 руб.",
                                  "Определить лучшей заявку участника с идентификационным номером 123, на сумму 90,00 руб."],None,"a"*64)}


def test_source_bound_decision_is_preserved_on_recapture():
    rc = {"sha256": "a"*64, "document_url": "u", "external_id": "etp:1",
          "document_role": "published_protocol"}
    meta = {"source": "etp_gpb", "capture_status": "verified_private_original",
            "capture_receipts": [rc], "dp_index": None}
    decision = valid_decision()
    stored = attach_decision(meta, decision)
    assert attach_decision(stored, decision) == stored
    proposed = dict(meta)
    assert not reconcile_capture_metadata(stored, proposed)
    assert proposed["protocol_decision"] == decision
    with pytest.raises(ValueError, match="evidence mismatch"):
        attach_decision(meta, decision | {"protocol_sha256": "b"*64})
    with pytest.raises(ValueError, match="conflicts"):
        attach_decision(stored, decision | {"best_bid_rub": "99"})


def test_same_original_two_verified_publication_urls():
    rc = {"sha256": "a"*64, "document_url": "u", "external_id": "etp:1",
          "document_role": "published_protocol"}
    meta = {"source": "etp_gpb", "capture_receipts": [rc, rc | {"document_url": "v"}]}
    row = valid_decision()
    stored = attach_decision(meta, row)
    assert attach_decision(stored, row | {"document_url": "v"}) == stored
    with pytest.raises(ValueError, match="evidence mismatch"):
        attach_decision(stored, row | {"document_url": "unverified"})
    with pytest.raises(ValueError, match="conflicts"):
        attach_decision(stored, row | {"document_url": "v", "best_bid_rub": "99"})

@pytest.mark.parametrize("change", [{"participant_platform_id":None},{"best_bid_rub":"nan"},{"best_bid_rub":"91.00"},{"participant_platform_id":"124"},{"best_bid_paragraph":True},{"best_bid_evidence":""},{"member_sha256":"bad"},{"participant_role":"unknown"},{"contract_amount":"90.00"}])
def test_incomplete_or_invalid_decision_rejected(change):
    row=valid_decision()
    meta={"source":"etp_gpb","capture_receipts":[{"sha256":row["protocol_sha256"],"document_url":"u","external_id":"etp:1","document_role":"published_protocol"}]}
    with pytest.raises(ValueError):attach_decision(meta,row|change)

def test_ordinal_and_unsuccessful_evidence_shapes():
    from scripts.research.persist_gpb_protocol_decisions import validate_decision
    from scripts.research.read_gpb_protocol_decisions import parse_decision_lines
    for lines in [
        ["Признать открытый конкурентный отбор несостоявшимся."],
        ["Начальная (максимальная) цена договора:", "100,00 без НДС;", "122,00 с НДС.",
         "Комиссия приняла решение о выборе наиболее выгодных условий поставки товара в заявке Участника №2 с ценовым предложением:",
         "90,00 руб. без НДС;", "109,80 руб. с НДС."],
    ]:
        row=valid_decision()
        identity={k:row[k] for k in ("external_id","protocol_sha256","document_url")}
        validate_decision(identity|parse_decision_lines(lines,None,"a"*64))
