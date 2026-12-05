"""Only explicit, corroborated single-bid table evidence can discharge its guard."""
import pytest
from test_gpb_protocol_decisions import para, protocol

from scripts.research.read_gpb_protocol_decisions import parse_protocol

HEADERS = ("Кол-во поданных заявок",
           "Идентификационный номер участника (ID), присвоенный оператором электронной площадки",
           "Цена предложения (без НДС), руб.",
           "Дата и время регистрации заявки")
ROW = ("1", "123", "900,00", "01.01.2025 12:00:00 (МСК)")
INITIAL = "Начальная (максимальная) цена договора: 1 000,00 руб., без НДС."
DECISION = "Определить лучшей заявку участника с идентификационным номером 123, на сумму 900,00 руб., без НДС."


def table(headers=HEADERS, rows=(ROW,), *, cell_property="", extra=""):
    def row(values):
        return "<w:tr>" + "".join("<w:tc>"+cell_property+para(v)+"</w:tc>" for v in values)+"</w:tr>"
    return ('<w:tbl><w:tblGrid>'+ '<w:gridCol/>'*4 +'</w:tblGrid>'
            +row(headers)+''.join(row(r) for r in rows)+extra+"</w:tbl>")


def test_exact_single_bid_table_corroborates_explicit_decision():
    result = parse_protocol(protocol(para(INITIAL)+table()+para(DECISION)))
    assert result["participant_platform_id"] == "123"
    assert result["best_bid_rub"] == "900.00"
    assert result["best_bid_tax_basis"] == "excludes_vat"
    assert result["contract_amount"] is None


@pytest.mark.parametrize("kind", [
    "wrong-id", "wrong-price", "wrong-tax", "unknown-tax", "two-rows", "count",
    "bad-date", "different-header", "merged", "extra-money", "after-decision",
    "negated", "group", "no-grid", "hidden-extra", "duplicate-table", "empty-id",
    "extra-cell", "extra-amount", "no-table",
])
def test_unbound_or_ambiguous_evidence_stays_review(kind):
    headers=list(HEADERS); row=list(ROW); rows=None; tail=""; decision=DECISION
    prop=""; extra=""
    if kind=="wrong-id":row[1]="124"
    elif kind=="wrong-price":row[2]="800,00"
    elif kind=="wrong-tax":headers[2]="Цена предложения (с НДС), руб."
    elif kind=="unknown-tax":headers[2]="Цена предложения, руб."
    elif kind=="two-rows":rows=(ROW,("1","124","800,00",ROW[3]))
    elif kind=="count":row[0]="2"
    elif kind=="bad-date":row[3]="31.02.2025 12:00:00 (МСК)"
    elif kind=="different-header":headers[1]="Номер заявки"
    elif kind=="merged":prop='<w:tcPr><w:gridSpan w:val="2"/></w:tcPr>'
    elif kind=="extra-money":tail=para("Дополнительная сумма 80,00 руб.")
    elif kind=="negated":decision="Не "+decision
    elif kind=="group":decision=decision.replace("участника с идентификационным номером 123","Группы лиц (ID Лидера - 123)")
    elif kind=="hidden-extra":extra='<w:tr><w:tc>'+para("100,00 руб.")+'</w:tc></w:tr>'
    elif kind=="empty-id":row[1]=""
    elif kind=="extra-cell":row.append("дополнительный столбец")
    elif kind=="extra-amount":row[2]="900,00; 100,00"
    t=table(headers,rows or (row,),cell_property=prop,extra=extra)
    if kind=="no-grid":t=t.replace("<w:gridCol/>","")
    if kind=="duplicate-table":t+=t
    if kind=="no-table":t=para(HEADERS[2])
    body=para(INITIAL)+t+para(decision)+tail
    if kind=="after-decision":body=para(INITIAL)+para(decision)+t
    if kind=="unknown-tax":
        # Missing tax label alone does not trigger the old monetary guard.
        # Keep a separate explicit VAT claim so the proposed exception cannot fire.
        body+=para("НДС")
    with pytest.raises(ValueError):
        parse_protocol(protocol(body))


def test_alternate_id_label_and_empty_rendered_page_break():
    headers=list(HEADERS)
    headers[1]="Идентификационный номер (ID) участника, присвоенный оператором электронной площадки"
    markup=table(headers).replace("<w:t>123</w:t>", "<w:lastRenderedPageBreak/><w:t>123</w:t>")
    result=parse_protocol(protocol(para(INITIAL)+markup+para(DECISION)))
    assert result["participant_platform_id"] == "123"
    assert result["best_bid_rub"] == "900.00"


@pytest.mark.parametrize("marker", [
    '<w:lastRenderedPageBreak><w:t>124</w:t></w:lastRenderedPageBreak>',
    '<w:rPr><w:t>124</w:t></w:rPr>',
    '<w:lastRenderedPageBreak w:val="1"/>',
])
def test_hidden_content_in_rendering_metadata_refused(marker):
    markup=table().replace("<w:t>123</w:t>", marker+"<w:t>123</w:t>")
    with pytest.raises(ValueError):
        parse_protocol(protocol(para(INITIAL)+markup+para(DECISION)))


@pytest.mark.parametrize("hour", ["0","9","09","23"])
def test_valid_registration_hour_padding(hour):
    row=ROW[:3]+(f"01.01.2025 {hour}:00:00 (МСК)",)
    result=parse_protocol(protocol(para(INITIAL)+table(rows=(row,))+para(DECISION)))
    assert result["best_bid_rub"] == "900.00"


@pytest.mark.parametrize("hour", ["24","-1","009","99"])
def test_invalid_registration_hour(hour):
    row=ROW[:3]+(f"01.01.2025 {hour}:00:00 (МСК)",)
    with pytest.raises(ValueError):
        parse_protocol(protocol(para(INITIAL)+table(rows=(row,))+para(DECISION)))
