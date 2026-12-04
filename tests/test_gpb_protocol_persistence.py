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

def test_mixed_historical_receipts_find_singleton_evidence():
    row=valid_decision()
    receipt={"external_id":row["external_id"],"sha256":row["protocol_sha256"],
             "document_url":row["document_url"],"document_role":"published_protocol"}
    meta={"source":"etp_gpb","capture_receipts":[receipt|{"document_url":"other"}],
          "capture_receipt":receipt}
    assert attach_decision(meta,row)["protocol_decision"]==row
    with pytest.raises(ValueError,match="evidence mismatch"):
        attach_decision(meta,row|{"document_url":"unverified"})

@pytest.mark.parametrize("change",[
    {"best_bid_evidence":"Не определить лучшей заявку участника с идентификационным номером 123, на сумму 90,00 руб."},
    {"best_bid_evidence":"Определить лучшей заявку участника с идентификационным номером 123, штраф на сумму 90,00 руб."},
    {"best_bid_evidence":"Определить лучшей заявку участника с идентификационным номером 123, на сумму 90,00 руб., без учета НДС.","best_bid_tax_basis":"includes_vat"},
    {"initial_price_evidence":"Штраф: 100,00 руб."},
    {"member_sha256":"b"*64},
])
def test_semantic_bid_evidence_not_just_matching_digits(change):
    from scripts.research.persist_gpb_protocol_decisions import validate_decision
    with pytest.raises(ValueError):
        validate_decision(valid_decision()|change)


@pytest.mark.parametrize("field", ["protocol_procedure_reference","detail_title_evidence","protocol_reference_evidence"])
def test_named_reference_replayed(field):
    from scripts.research.persist_gpb_protocol_decisions import validate_decision
    from scripts.research.read_gpb_named_decisions import named_lines
    from tests.test_gpb_named_decisions import HEADER, INITIAL, TITLE, WIN
    row=valid_decision()|named_lines([HEADER,INITIAL,WIN],"protocol.docx","b"*64,TITLE)
    validate_decision(row)
    with pytest.raises(ValueError):
        validate_decision(row|{field:row[field].replace("2133/КО","9999/КО")})


def test_negative_unsuccessful_clause_not_outcome():
    from scripts.research.persist_gpb_protocol_decisions import validate_decision
    from scripts.research.read_gpb_protocol_decisions import parse_decision_lines
    row={k:v for k,v in valid_decision().items() if k in {"external_id","protocol_sha256","document_url"}}
    row.update(parse_decision_lines(["Признать открытый конкурентный отбор несостоявшимся."],None,"a"*64))
    with pytest.raises(ValueError):
        validate_decision(row|{"decision_evidence":"Не признать открытый конкурентный отбор несостоявшимся."})

@pytest.mark.parametrize("kind",["initial_v2","bid_v2","named","ordinal"])
def test_conflicting_tax_basis_never_verified(kind):
    from scripts.research.persist_gpb_protocol_decisions import validate_decision
    from scripts.research.read_gpb_named_decisions import named_lines
    from scripts.research.read_gpb_protocol_decisions import parse_decision_lines
    from tests.test_gpb_named_decisions import HEADER, INITIAL, TITLE, WIN
    row=valid_decision()
    if kind=="named":
        row|=named_lines([HEADER,INITIAL,WIN],"protocol.docx","b"*64,TITLE)
        row["best_bid_evidence"]+=" С учетом НДС."
    elif kind=="ordinal":
        row={k:row[k] for k in ("external_id","protocol_sha256","document_url")}
        row|=parse_decision_lines(["Начальная (максимальная) цена договора:",
            "100,00 без НДС;", "122,00 с НДС.",
            "Комиссия приняла решение о выборе наиболее выгодных условий поставки товара в заявке Участника №2 с ценовым предложением:",
            "90,00 руб. без НДС;", "109,80 руб. с НДС."],None,"a"*64)
        row["best_bid_price_evidence"]+=" Без учета НДС."
    else:
        field="initial_price" if kind=="initial_v2" else "best_bid"
        row[field+"_evidence"]+=", без учета НДС. С учетом НДС."
        row[field+"_tax_basis"]="excludes_vat"
    with pytest.raises(ValueError):
        validate_decision(row)


@pytest.mark.parametrize("clause",[
    "Признать открытый конкурентный отбор не несостоявшимся.",
    "Признать открытый конкурентный отбор не являющимся несостоявшимся.",
])
def test_internal_negation_unsuccessful_clause_not_outcome(clause):
    from scripts.research.persist_gpb_protocol_decisions import validate_decision
    from scripts.research.read_gpb_protocol_decisions import parse_decision_lines
    row={k:v for k,v in valid_decision().items() if k in {"external_id","protocol_sha256","document_url"}}
    row.update(parse_decision_lines(["Признать открытый конкурентный отбор несостоявшимся."],None,"a"*64))
    with pytest.raises(ValueError):
        validate_decision(row|{"decision_evidence":clause})

@pytest.mark.parametrize("price", [
    "1830,00 руб. с НДС; 1500,00 руб. без НДС.",
    "1830,00 руб. с НДС, 1500,00 руб. без НДС.",
    "1830,00 руб. с НДС.",
])
def test_ordinal_gross_distinct_net_amount(price):
    from scripts.research.persist_gpb_protocol_decisions import validate_decision
    from scripts.research.read_gpb_protocol_decisions import parse_decision_lines
    lines=["Начальная (максимальная) цена договора:",
           "2440,00 руб. с НДС; 2000,00 руб. без НДС.",
           "Комиссия приняла решение о выборе наиболее выгодных условий поставки товара в заявке Участника №2 с ценовым предложением:",
           price]
    row=parse_decision_lines(lines,None,"a"*64)
    assert row["best_bid_rub"]=="1830.00"
    assert row["best_bid_tax_basis"]=="includes_vat"
    identity={k:v for k,v in valid_decision().items() if k in {"external_id","protocol_sha256","document_url"}}
    validate_decision(identity|row)


@pytest.mark.parametrize("price", [
    "1830,00 руб. с НДС; без НДС.",
    "1830,00 руб. с НДС; 1500,00 руб. без НДС. С НДС.",
    "1830,00 руб. с НДС; 1500,00 руб. с НДС.",
    "1830,00 руб. с НДС; 1500,00 руб. без НДС; 1200,00 руб. без НДС.",
])
def test_ordinal_same_amount_contradiction_or_ambiguous_second_amount(price):
    from scripts.research.read_gpb_protocol_decisions import parse_decision_lines
    with pytest.raises(ValueError):
        parse_decision_lines(["Начальная (максимальная) цена договора:", "2440,00 руб. с НДС.",
            "Комиссия приняла решение о выборе наиболее выгодных условий поставки товара в заявке Участника №2 с ценовым предложением:",price],None,"a"*64)


@pytest.mark.parametrize("tail",[" не следует.", " НЕ НАДО.", " не решено.", " — не принято.", ". Не следует."])
def test_postpredicate_negation_requires_review(tail):
    from scripts.research.persist_gpb_protocol_decisions import validate_decision
    from scripts.research.read_gpb_protocol_decisions import parse_decision_lines
    affirmative="Признать открытый конкурентный отбор несостоявшимся"
    row=parse_decision_lines([affirmative+"."],None,"a"*64)
    identity={k:v for k,v in valid_decision().items() if k in {"external_id","protocol_sha256","document_url"}}
    with pytest.raises(ValueError):
        parse_decision_lines([affirmative+tail],None,"a"*64)
    with pytest.raises(ValueError):
        validate_decision(identity|row|{"decision_evidence":affirmative+tail})

@pytest.mark.parametrize("price", [
    "1830,00 руб. с НДС; 2000 руб. с НДС.",
    "1830,00 руб. с НДС; 2000 руб.",
    "1830,00 руб. с НДС; 2000 руб. с НДС; 1500,00 руб. без НДС.",
    "1830,00 руб. с НДС; 2 000 руб.",
    "1830,00 руб. с НДС; 2000 ₽.",
    "1830,00 руб. с НДС; 2000,0 руб.",
    "1830,00 руб. с НДС; 2000.00 руб.",
])
def test_r5_unsupported_additional_amount_is_not_ignored(price):
    from scripts.research.persist_gpb_protocol_decisions import validate_decision
    from scripts.research.read_gpb_protocol_decisions import parse_decision_lines
    lines=["Начальная (максимальная) цена договора:", "2440,00 руб. с НДС.",
           "Комиссия приняла решение о выборе наиболее выгодных условий поставки товара в заявке Участника №2 с ценовым предложением:",
           "1830,00 руб. с НДС; 1500,00 руб. без НДС."]
    row=parse_decision_lines(lines,None,"a"*64)
    identity={k:v for k,v in valid_decision().items() if k in {"external_id","protocol_sha256","document_url"}}
    with pytest.raises(ValueError):
        parse_decision_lines(lines[:-1]+[price],None,"a"*64)
    with pytest.raises(ValueError):
        validate_decision(identity|row|{"best_bid_price_evidence":price})


@pytest.mark.parametrize("tail", [" запрещено.", " невозможно.", " отклонено.", " отменено.", " нельзя."])
def test_r5_requires_complete_affirmative_predicate(tail):
    from scripts.research.persist_gpb_protocol_decisions import validate_decision
    from scripts.research.read_gpb_protocol_decisions import parse_decision_lines
    clause="Признать открытый конкурентный отбор несостоявшимся"
    row=parse_decision_lines([clause+"."],None,"a"*64)
    identity={k:v for k,v in valid_decision().items() if k in {"external_id","protocol_sha256","document_url"}}
    with pytest.raises(ValueError):
        parse_decision_lines([clause+tail],None,"a"*64)
    with pytest.raises(ValueError):
        validate_decision(identity|row|{"decision_evidence":clause+tail})


@pytest.mark.parametrize("clause",[
    "Признать открытый конкурентный отбор несостоявшимся. Договор не заключать.",
    "1. Признать открытый конкурентный отбор несостоявшимся.",
    "Решили: Признать открытый конкурентный отбор несостоявшимся.",
    "Признать открытый конкурентный отбор несостоявшимся",
])
def test_r5_preserves_affirmative_decision(clause):
    from scripts.research.persist_gpb_protocol_decisions import validate_decision
    from scripts.research.read_gpb_protocol_decisions import parse_decision_lines
    row=parse_decision_lines([clause],None,"a"*64)
    assert row["decision"]=="PROCEDURE_DECLARED_UNSUCCESSFUL"
    identity={k:v for k,v in valid_decision().items() if k in {"external_id","protocol_sha256","document_url"}}
    validate_decision(identity|row)


@pytest.mark.parametrize("price",[
    "1830,00 руб. с НДС; 1500,00 руб. без НДС.",
    "1830,00 руб. с НДС. С учетом НДС.",
    "1830,00 руб. с НДС, 1500,00 руб. без учёта НДС.",
    "1\u00a0830,00 руб. с НДС;",
])
def test_r5_preserves_supported_price_grammar(price):
    from scripts.research.persist_gpb_protocol_decisions import validate_decision
    from scripts.research.read_gpb_protocol_decisions import parse_decision_lines
    row=parse_decision_lines(["Начальная (максимальная) цена договора:", "2440,00 руб. с НДС.",
           "Комиссия приняла решение о выборе наиболее выгодных условий поставки товара в заявке Участника №2 с ценовым предложением:",
           price],None,"a"*64)
    assert row["best_bid_rub"]=="1830.00"
    identity={k:v for k,v in valid_decision().items() if k in {"external_id","protocol_sha256","document_url"}}
    validate_decision(identity|row)

@pytest.mark.parametrize("tail",["2000 руб. с НДС.", "2000 ₽.", "Сумма 2000,00 руб.",
                                 "Без НДС.", "2000,00 с НДС."])
@pytest.mark.parametrize("schema",["ordinal","explicit","named"])
def test_unbound_monetary_paragraph_requires_review(tail,schema):
    from scripts.research.read_gpb_named_decisions import named_lines
    from scripts.research.read_gpb_protocol_decisions import parse_decision_lines
    from tests.test_gpb_named_decisions import HEADER, INITIAL, TITLE, WIN
    if schema=="ordinal":
        lines=["Начальная (максимальная) цена договора:", "2440,00 руб. с НДС.",
               "Комиссия приняла решение о выборе наиболее выгодных условий поставки товара в заявке Участника №2 с ценовым предложением:",
               "1830,00 руб. с НДС."]
    else:
        lines=[INITIAL,"Определить лучшей заявку участника с идентификационным номером 123, на сумму 900,00 руб."]
    if schema=="named":
        with pytest.raises(ValueError,match="paragraph"):
            named_lines([HEADER,INITIAL,WIN,"","","","","",tail],None,"a"*64,TITLE)
    else:
        with pytest.raises(ValueError,match="paragraph"):
            parse_decision_lines(lines+["","","","","",tail],None,"a"*64)

@pytest.mark.parametrize("location",["prefix","heading","heading_prefix"])
def test_v3_unbound_money_outside_price_sections(location):
    from scripts.research.persist_gpb_protocol_decisions import validate_decision
    from scripts.research.read_gpb_protocol_decisions import parse_decision_lines

    heading="Комиссия приняла решение о выборе наиболее выгодных условий поставки товара в заявке Участника №2 с ценовым предложением:"
    lines=["Начальная (максимальная) цена договора:","2440,00 руб. с НДС.",heading,"1830,00 руб. с НДС."]
    if location=="prefix":
        lines.insert(0,"2000 руб. с НДС.")
    elif location=="heading":
        lines[2]+=" 2000 руб."
    else:
        lines[0]="2000 руб. "+lines[0]
    with pytest.raises(ValueError,match="paragraph"):
        parse_decision_lines(lines,None,"a"*64)
    if location=="heading":
        row=parse_decision_lines(["Начальная (максимальная) цена договора:","2440,00 руб. с НДС.",heading,"1830,00 руб. с НДС."],None,"a"*64)
        identity={k:v for k,v in valid_decision().items() if k in {"external_id","protocol_sha256","document_url"}}
        with pytest.raises(ValueError,match="paragraph"):
            validate_decision(identity|row|{"best_bid_evidence":lines[2]})


@pytest.mark.parametrize("initial_net_first",[True,False])
@pytest.mark.parametrize("bid_net_first",[True,False])
def test_v3_separate_gross_net_both_orders(initial_net_first,bid_net_first):
    from scripts.research.persist_gpb_protocol_decisions import validate_decision
    from scripts.research.read_gpb_protocol_decisions import parse_decision_lines

    initial=["2000,00 руб. без НДС.","2440,00 руб. с НДС."]
    bid=["1500,00 руб. без НДС.","1830,00 руб. с НДС."]
    if not initial_net_first:
        initial.reverse()
    if not bid_net_first:
        bid.reverse()
    row=parse_decision_lines(["Начальная (максимальная) цена договора:",*initial,
        "Комиссия приняла решение о выборе наиболее выгодных условий поставки товара в заявке Участника №2 с ценовым предложением:",*bid],None,"a"*64)
    assert row["initial_price_rub"]=="2440.00" and row["best_bid_rub"]=="1830.00"
    identity={k:v for k,v in valid_decision().items() if k in {"external_id","protocol_sha256","document_url"}}
    validate_decision(identity|row)

@pytest.mark.parametrize("extra",[
    "2000 рублей.", "1 рубль.", "2 рубля.", "2000,00 РУБЛЕЙ.",
    "включая все налоги и платежи.", "ВКЛЮЧАЯ ВСЕ\u00a0НАЛОГИ И ПЛАТЕЖИ.",
])
def test_v3_unbound_full_money_and_tax_lexicon(extra):
    from scripts.research.persist_gpb_protocol_decisions import validate_decision
    from scripts.research.read_gpb_protocol_decisions import parse_decision_lines

    heading="Комиссия приняла решение о выборе наиболее выгодных условий поставки товара в заявке Участника №2 с ценовым предложением:"
    lines=["Начальная (максимальная) цена договора:","2440,00 руб. с НДС.",heading,"1830,00 руб. с НДС."]
    row=parse_decision_lines(lines,None,"a"*64)
    identity={k:v for k,v in valid_decision().items() if k in {"external_id","protocol_sha256","document_url"}}
    for altered in ([extra,*lines], [*lines[:2],heading+" "+extra,lines[3]], [*lines,extra]):
        with pytest.raises(ValueError,match="paragraph"):
            parse_decision_lines(altered,None,"a"*64)
    with pytest.raises(ValueError,match="paragraph"):
        validate_decision(identity|row|{"best_bid_evidence":heading+" "+extra})
    validate_decision(identity|row)


@pytest.mark.parametrize("text",[
    "Документ 2000, редакция 2.",
    "Участник 2, рубрика протокола.",
    "2000 рубежей.",
    "Сведения о налоговом учете.",
])
def test_unbound_money_lexicon_does_not_match_unrelated_words(text):
    from scripts.research.read_gpb_protocol_decisions import (
        reject_unbound_monetary_paragraphs,
    )
    reject_unbound_monetary_paragraphs([text],set())
