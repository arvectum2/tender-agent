"""Regression witnesses for C01-T01 through T04, synthetic evidence only."""
import io
import zipfile

import pytest
from test_gpb_protocol_decisions import para
from test_gpb_single_bid_table import DECISION, INITIAL, table

from scripts.research.read_gpb_protocol_decisions import parse_protocol

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/package/2006/relationships"
O = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def package(body, styles=None):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                   + ('<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>' if styles is not None else '') + '</Types>')
        z.writestr("_rels/.rels", f'<Relationships xmlns="{R}"><Relationship Id="r1" Type="{O}/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>')
        if styles is not None:
            z.writestr("word/styles.xml", f'<w:styles xmlns:w="{W}">{styles}</w:styles>')
            z.writestr("word/_rels/document.xml.rels", f'<Relationships xmlns="{R}"><Relationship Id="r2" Type="{O}/styles" Target="styles.xml"/></Relationships>')
    return stream.getvalue()


def extra_table(*values):
    return "<w:tbl><w:tr>" + "".join("<w:tc>"+para(v)+"</w:tc>" for v in values)+"</w:tr></w:tbl>"


def styled_id(t, name="HiddenRun"):
    return t.replace("<w:t>123</w:t>", f'<w:rPr><w:rStyle w:val="{name}"/></w:rPr><w:t>123</w:t>')


@pytest.mark.parametrize("kind", ["count-cells", "count-table", "count-body", "outcome",
    "hidden-style", "hidden-decision", "hidden-paragraph-style", "hidden-default",
    "cell-del", "cell-del-related", "duplicate-grid", "hidden-style-related"])
def test_independent_witness_refused(kind):
    t=table(); decision=para(DECISION); tail=""; styles=None
    if kind=="count-cells":tail=extra_table("Количество поданных заявок","2")
    elif kind=="count-table":tail=extra_table("Количество поданных заявок: 2")
    elif kind=="count-body":tail=para("Количество поданных заявок: 2")
    elif kind=="outcome":tail=para("Признать открытый конкурентный отбор несостоявшимся.")
    elif kind in {"hidden-style","hidden-style-related"}:
        t=styled_id(t)
        styles='<w:style w:type="character" w:styleId="HiddenRun"><w:rPr><w:vanish/></w:rPr></w:style>'
    elif kind=="hidden-decision":decision=decision.replace("<w:r>","<w:r><w:rPr><w:vanish/></w:rPr>")
    elif kind=="hidden-paragraph-style":
        decision=decision.replace("<w:p>",'<w:p><w:pPr><w:pStyle w:val="HiddenP"/></w:pPr>')
        styles='<w:style w:type="paragraph" w:styleId="HiddenP"><w:rPr><w:vanish/></w:rPr></w:style>'
    elif kind=="hidden-default":styles='<w:docDefaults><w:rPrDefault><w:rPr><w:vanish/></w:rPr></w:rPrDefault></w:docDefaults>'
    elif kind in {"cell-del","cell-del-related"}:
        prop='<w:tcPr><w:cellDel w:id="1"'+(' w:author="Synthetic" w:date="2025-01-01T00:00:00Z"' if kind.endswith("related") else '')+'/></w:tcPr>'
        t=t.replace("<w:tc>"+para("123"),"<w:tc>"+prop+para("123"))
    elif kind=="duplicate-grid":t=t.replace("</w:tblGrid>","</w:tblGrid><w:tblGrid/>")
    with pytest.raises(ValueError):
        parse_protocol(package(para(INITIAL)+t+decision+tail,styles))


def test_normal_visible_style_control():
    styles='<w:style w:type="character" w:styleId="Visible"><w:rPr><w:b/></w:rPr></w:style>'
    result=parse_protocol(package(para(INITIAL)+styled_id(table(),"Visible")+para(DECISION),styles))
    assert result["best_bid_rub"]=="900.00"


@pytest.mark.parametrize("tail", [
    "Количество поданных заявок: 0.",
    "Количество поданных заявок: 2.",
    "Кол-во поданных заявок: 2.",
    "Число поданных заявок: 2.",
    "Поступило 2 заявки.",
    "Подано 2 заявки.",
    "Количество поданных заявок, отклоненных комиссией — 0 заявок.",
    "Договор не заключать.",
    "Отменить результаты процедуры.",
])
def test_unresolved_count_or_outcome_refused(tail):
    with pytest.raises(ValueError):
        parse_protocol(package(para(INITIAL)+table()+para(DECISION)+para(tail)))


def test_explicit_matching_total_accepted():
    result=parse_protocol(package(para(INITIAL)+table()+para(DECISION)+para("Количество поданных заявок: 1.")))
    assert result["best_bid_rub"]=="900.00"


def test_unadjudicated_auxiliary_table_is_review():
    with pytest.raises(ValueError):
        parse_protocol(package(para(INITIAL)+extra_table("Дата","12.01.2025")+table()+para(DECISION)))


@pytest.mark.parametrize("styles", [
    '<w:style w:type="character" w:styleId="Visible"><w:basedOn w:val="Hidden"/><w:rPr><w:b/></w:rPr></w:style><w:style w:type="character" w:styleId="Hidden"><w:rPr><w:vanish/></w:rPr></w:style>',
    '<w:style w:type="character" w:styleId="Visible"><w:basedOn w:val="Missing"/></w:style>',
    '<w:style w:type="paragraph" w:styleId="Visible"/>',
    '<w:style w:type="character" w:styleId="Visible"/><w:style w:type="character" w:styleId="Visible"/>',
    '<w:style w:type="character" w:styleId="Visible"><w:rPr><w:webHidden/></w:rPr></w:style>',
])
def test_unresolved_or_hidden_style_context_refused(styles):
    with pytest.raises(ValueError):
        parse_protocol(package(para(INITIAL)+styled_id(table(),"Visible")+para(DECISION),styles))


def test_missing_style_definition_refused():
    with pytest.raises(ValueError):
        parse_protocol(package(para(INITIAL)+styled_id(table(),"Missing")+para(DECISION)))


@pytest.mark.parametrize("property_markup", [
    '<w:tcPr><w:cellIns w:id="1"/></w:tcPr>',
    '<w:tcPr><w:cellMerge w:id="1"/></w:tcPr>',
    '<w:tcPr><w:tcPrChange w:id="1"/></w:tcPr>',
    '<w:tcPr><w:unknown/></w:tcPr>',
    '<w:tcPr/><w:tcPr/>',
])
def test_ambiguous_cell_properties_refused(property_markup):
    t=table().replace("<w:tc>"+para("123"),"<w:tc>"+property_markup+para("123"))
    with pytest.raises(ValueError):
        parse_protocol(package(para(INITIAL)+t+para(DECISION)))


def test_visible_inherited_style_accepted():
    styles=('<w:style w:type="character" w:styleId="Base"><w:rPr><w:b/></w:rPr></w:style>'
            '<w:style w:type="character" w:styleId="Visible"><w:basedOn w:val="Base"/></w:style>')
    result=parse_protocol(package(para(INITIAL)+styled_id(table(),"Visible")+para(DECISION),styles))
    assert result["best_bid_rub"]=="900.00"


def test_reversed_total_count_conflict_refused():
    with pytest.raises(ValueError):
        parse_protocol(package(para(INITIAL)+table()+para(DECISION)+para("2 заявки поступили.")))


def test_cyclic_style_inheritance_refused():
    styles=('<w:style w:type="character" w:styleId="A"><w:basedOn w:val="B"/></w:style>'
            '<w:style w:type="character" w:styleId="B"><w:basedOn w:val="A"/></w:style>')
    with pytest.raises(ValueError):
        parse_protocol(package(para(INITIAL)+styled_id(table(),"A")+para(DECISION),styles))


def test_hidden_decision_rendering_marker_refused():
    decision=para(DECISION).replace("<w:r>","<w:r><w:lastRenderedPageBreak w:val=\"1\"/>")
    with pytest.raises(ValueError):
        parse_protocol(package(para(INITIAL)+table()+decision))


@pytest.mark.parametrize("statement", [
    "Подано две заявки", "Заявок подано: 2", "Поступило: 2 заявки", "Подано заявок — 2",
    "Победителем признать участника 43.", "Закупку признать не состоявшейся.",
    "Решение о выборе лучшей заявки отменено.",
])
def test_r1_independent_context_witness(statement):
    with pytest.raises(ValueError):
        parse_protocol(package(para(statement)+para(INITIAL)+table()+para(DECISION)))


def test_r1_duplicate_width_witness():
    prop='<w:tcPr><w:tcW w:w="500" w:type="dxa"/><w:tcW w:w="600" w:type="dxa"/></w:tcPr>'
    t=table().replace("<w:tc>"+para("123"),"<w:tc>"+prop+para("123"))
    with pytest.raises(ValueError):
        parse_protocol(package(para(INITIAL)+t+para(DECISION)))


@pytest.mark.parametrize("statement", [
    "Заявки: две.", "Решение комиссии подлежит пересмотру.",
    "Заявок больше одной.", "Результат не утвержден.",
    "Иные сведения без установленной семантики.",
])
def test_unknown_context_not_silently_ignored(statement):
    with pytest.raises(ValueError):
        parse_protocol(package(para(INITIAL)+table()+para(DECISION)+para(statement)))


@pytest.mark.parametrize("suffix", [
    " Решение отменено.", " Признать победителем другого участника.",
    " При условии последующего согласования.", " 2 заявки поступило.",
])
def test_operative_suffix_must_be_complete(suffix):
    with pytest.raises(ValueError):
        parse_protocol(package(para(INITIAL)+table()+para(DECISION+suffix)))


def test_initial_suffix_must_be_complete():
    with pytest.raises(ValueError):
        parse_protocol(package(para(INITIAL+" Закупка отменена.")+table()+para(DECISION)))


def test_empty_context_and_matching_total_accepted():
    result=parse_protocol(package(para("")+para("Число поданных заявок: 1.")+para(INITIAL)+table()+para(DECISION)+para(" ")))
    assert result["best_bid_rub"]=="900.00"


def test_single_width_property_accepted():
    t=table().replace("<w:tc>"+para("123"),'<w:tc><w:tcPr><w:tcW w:w="500" w:type="dxa"/></w:tcPr>'+para("123"))
    assert parse_protocol(package(para(INITIAL)+t+para(DECISION)))["best_bid_rub"]=="900.00"


def test_duplicate_nested_border_refused():
    prop='<w:tcPr><w:tcBorders><w:top w:val="single"/><w:top w:val="nil"/></w:tcBorders></w:tcPr>'
    t=table().replace("<w:tc>"+para("123"),"<w:tc>"+prop+para("123"))
    with pytest.raises(ValueError):
        parse_protocol(package(para(INITIAL)+t+para(DECISION)))
