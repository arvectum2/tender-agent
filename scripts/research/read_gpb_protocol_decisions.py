"""Read explicit best-bid decisions from bounded ZIP/DOCX source protocols."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import zipfile
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree

from scripts.research.technical_document_evidence import (
    read_verified_bytes,
    safe_zip,
    xml_part,
)

NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
MONEY = r"([0-9][0-9 \u00a0]*,[0-9]{2})"
DECISION = re.compile(
    r"(?:определить лучшей заявку|выбрать наиболее выгодные условия (?:выполнения работ|оказания услуг|поставки товара) в заявке)"
    r"\s+(?:участника с идентификационным номером\s+(?P<participant>\d+)|"
    r"Группы лиц\s*\(ID\s+Лидера\s*[-–]\s*(?P<leader>\d+)(?:\)|(?=, которой присвоен первый порядковый номер)))",
    re.IGNORECASE,
)
BID_PRICE = re.compile(r"на (?:общую )?сумму\s+" + MONEY + r"\s*руб\.", re.IGNORECASE)
INITIAL = re.compile(r"Начальная \(максимальная\) цена договора:\s*" + MONEY + r"\s*руб\.", re.IGNORECASE)


def explicit_clause(line, match):
    """Only an affirmative operative clause, optionally numbered."""
    prefix = line[:match.start()]
    return re.fullmatch(r"\s*(?:(?:[0-9]+[.)]|[0-9]+(?:\.[0-9]+)+\.?)\s*)?(?:(?:Решили|Решение|Комиссия решила|Комиссия приняла решение)\s*:\s*)?", prefix, re.IGNORECASE) is not None


def explicit_price_bridge(text):
    return re.fullmatch(r"\s*,?\s*(?:которой присвоен первый порядковый номер\s*,\s*)?",text,re.IGNORECASE) is not None


_TAX_BASIS = re.compile(
    r"\b(?:(?P<excludes>без\s+(?:уч[её]та\s+)?НДС)|"
    r"(?P<includes>с\s+(?:уч[её]том\s+)?НДС)|"
    r"(?P<all_taxes>включая\s+все\s+налоги\s+и\s+платежи))\b",
    re.IGNORECASE,
)


def tax_basis(text):
    """Require consistent tax evidence within the same amount's scope."""
    bases = {m.lastgroup for m in _TAX_BASIS.finditer(text)}
    if len(bases) > 1:
        raise ValueError("ambiguous tax basis")
    return {"excludes": "excludes_vat", "includes": "includes_vat",
            "all_taxes": "includes_all_taxes_and_payments"}.get(next(iter(bases), None))


# Conservative source-level guard: additional monetary evidence outside
# admitted paragraphs is not silently discarded. This is not full legal
# interpretation of arbitrary multi-paragraph protocols.
_EXTRA_MONEY = re.compile(
    r"[0-9][0-9 \u00a0\u202f.,]*\s*(?:руб(?:\.|\b)|рубл(?:ь|я|ей|ю|[её]м|е|и|ям|ями|ях)\b|₽|RUB\b)|"
    r"\b(?:на\s+(?:общую\s+)?сумму|НДС)\b",
    re.IGNORECASE,
)


def reject_unbound_monetary_paragraphs(lines, bound):
    if any(index not in bound and (_EXTRA_MONEY.search(line) or _TAX_BASIS.search(line))
           for index,line in enumerate(lines)):
        raise ValueError("unbound monetary paragraph; review required")


def _read_docx_root(raw):
    with safe_zip(raw, office_ext=".docx") as z:
        infos = z.infolist()
        if len(infos) > 2000 or sum(i.file_size for i in infos) > 10_000_000:
            raise ValueError("OOXML bounds")
        if any(i.flag_bits & 1 for i in infos):
            raise ValueError("encrypted member")
        return xml_part(z, "word/document.xml")


def _paragraph_text(p):
    return "".join(t.text or "" for t in p.findall(".//w:t", NS))


def read_docx_member(raw):
    return [_paragraph_text(p) for p in _read_docx_root(raw).findall(".//w:p", NS)]


def _normalized_cell(cell):
    return " ".join(" ".join(_paragraph_text(p).lower().replace("ё", "е").split())
                    for p in cell.findall("w:p", NS) if _paragraph_text(p).strip())


_W = "{" + NS["w"] + "}"
# Narrow evidence admission, not an arbitrary Word renderer.
_UNSAFE_EVIDENCE_MARKUP = frozenset((
    "vanish", "webHidden", "specVanish", "del", "ins", "moveFrom", "moveTo",
    "moveFromRangeStart", "moveFromRangeEnd", "moveToRangeStart", "moveToRangeEnd",
    "cellDel", "cellIns", "cellMerge", "tblPrChange", "trPrChange", "tcPrChange",
    "pPrChange", "rPrChange", "tblGridChange", "sectPrChange", "numberingChange",
    "delText", "delInstrText", "fldSimple", "fldChar", "instrText",
    "altChunk", "subDoc", "AlternateContent", "sdt", "customXml", "attachedTemplate",
))
_EXACT_SINGLE_BID_COUNT = re.compile(
    r"(?:количество|кол\s*[-–]\s*во|число) поданных заявок\s*:\s*1\s*\.?",
    re.IGNORECASE,
)
# Complete tax suffix, not a lexical hit somewhere in an unparsed clause.
_EXACT_TAX_SUFFIX = re.compile(
    r"\s*,?\s*(?:(?:без\s+(?:уч[её]та\s+)?НДС|с\s+(?:уч[её]том\s+)?НДС)"
    r"|\((?:без\s+(?:уч[её]та\s+)?НДС|с\s+(?:уч[её]том\s+)?НДС)\))\s*[.;]?\s*",
    re.IGNORECASE,
)


def _visibility_context_safe(root, raw):
    if raw is None:
        return False

    def unsafe(xml):
        return any(el.tag.rsplit("}", 1)[-1] in _UNSAFE_EVIDENCE_MARKUP for el in xml.iter())

    if unsafe(root):
        return False
    try:
        with safe_zip(raw, office_ext=".docx") as z:
            names = set(z.namelist())
            allowed = {"word/styles.xml", "word/stylesWithEffects.xml"}
            if any(n.startswith("word/styles") and n.endswith(".xml") and n not in allowed for n in names):
                return False
            linked = set()
            if "word/_rels/document.xml.rels" in names:
                rels = xml_part(z, "word/_rels/document.xml.rels")
                for rel in rels:
                    kind = rel.get("Type", "").rsplit("/", 1)[-1]
                    if kind not in {"styles", "stylesWithEffects"}:
                        continue
                    target = "word/" + kind + ".xml"
                    if (rel.get("TargetMode", "Internal") != "Internal"
                            or rel.get("Target") != kind + ".xml"
                            or target not in names or target in linked):
                        return False
                    linked.add(target)
            if names & allowed != linked:
                return False
            # Inspect every definition, including defaults and unused styles.
            # Do not attempt to interpret hiding toggles or overrides.
            style_ids = {}
            for name in sorted(linked):
                xml = xml_part(z, name)
                if xml.tag != _W+"styles" or unsafe(xml):
                    return False
                ids = {}
                for style in xml.findall("w:style", NS):
                    sid = style.get(_W+"styleId")
                    if not sid or sid in ids:
                        return False
                    ids[sid] = style.get(_W+"type")
                parents = {}
                for style in xml.findall("w:style", NS):
                    refs = style.findall("w:basedOn", NS)
                    if len(refs) > 1:
                        return False
                    if refs:
                        parent = refs[0].get(_W+"val")
                        sid = style.get(_W+"styleId")
                        if parent not in ids or ids[parent] != ids[sid]:
                            return False
                        parents[sid] = parent
                resolved = set()
                for start in list(parents):
                    sid = start
                    seen = set()
                    while sid in parents and sid not in resolved:
                        if sid in seen:
                            return False
                        seen.add(sid)
                        sid = parents[sid]
                    resolved.update(seen)
                if name == "word/styles.xml":
                    style_ids = ids
            for tag, kind in (("rStyle", "character"), ("pStyle", "paragraph"), ("tblStyle", "table")):
                if any(style_ids.get(e.get(_W+"val")) != kind for e in root.findall(".//w:"+tag, NS)):
                    return False
            if "word/settings.xml" in names and unsafe(xml_part(z, "word/settings.xml")):
                return False
    except (ValueError, KeyError, zipfile.BadZipFile, ElementTree.ParseError):
        return False
    return True


def _single_bid_context_safe(root, body, table, paragraphs, lines, decision_index, initial_index, raw):
    # Unknown auxiliary tables cannot be silently excluded from the
    # single-bid assertion. They require their own evidence binding.
    if root.findall(".//w:tbl", NS) != [table]:
        return False
    table_paragraphs = set(table.findall(".//w:p", NS))
    direct_paragraphs = set(body.findall("w:p", NS))
    if set(paragraphs) != direct_paragraphs | table_paragraphs:
        return False
    if not _visibility_context_safe(root, raw):
        return False
    # Positive, closed context grammar for this exception only. Extra
    # prose is not evidence that a one-row table describes the whole award.
    # The existing parser still handles non-table decisions as before.
    for i, p in enumerate(paragraphs):
        if p in table_paragraphs:
            continue
        context = lines[i]
        if i == decision_index:
            hit = DECISION.search(context)
            bids = list(BID_PRICE.finditer(context, hit.end())) if hit else []
            if (not hit or not explicit_clause(context, hit) or len(bids) != 1
                    or not explicit_price_bridge(context[hit.end():bids[0].start()])
                    or not _EXACT_TAX_SUFFIX.fullmatch(context[bids[0].end():])):
                return False
        elif i == initial_index:
            hit = INITIAL.match(context.lstrip())
            normalized = context.lstrip()
            if not hit:
                return False
            tail = normalized[hit.end():]
            if tail.strip() and not _EXACT_TAX_SUFFIX.fullmatch(tail):
                return False
        else:
            line = " ".join(context.split())
            if line and not _EXACT_SINGLE_BID_COUNT.fullmatch(line):
                return False
    if any(child.tag not in {_W+"p", _W+"tbl", _W+"sectPr"} for child in body):
        return False
    if any(el.attrib or len(el) or (el.text or "").strip()
           for el in root.findall(".//w:lastRenderedPageBreak", NS)):
        return False
    for p in direct_paragraphs:
        if any(child.tag not in {_W+"pPr", _W+"r"} for child in p):
            return False
        if any(child.tag not in {_W+"rPr", _W+"t", _W+"lastRenderedPageBreak"}
               for run in p.findall("w:r", NS) for child in run):
            return False
        text_nodes = p.findall("w:r/w:t", NS)
        if set(p.findall(".//w:t", NS)) != set(text_nodes) or any(len(t) for t in text_nodes):
            return False
    return True


def _corroborated_single_bid_table(root, lines, decision_index, initial_index, participant, amount, basis, *, raw=None):
    """Bind a narrow, plain single-bid table to an already admitted decision.

    Never infer a decision from a table, select between bids, or drop other
    monetary evidence. Only the actual table paragraph indexes may be bound.
    Unknown structure, extra fields, mismatches and multiple tables fail closed.
    """
    if root is None or participant is None or basis not in {"includes_vat", "excludes_vat"}:
        return set()
    paragraphs = root.findall(".//w:p", NS)
    positions = {p: i for i, p in enumerate(paragraphs)}
    body = root.find("w:body", NS)
    if body is None:
        return set()
    direct = body.findall("w:p", NS)
    if paragraphs[decision_index] not in direct or paragraphs[initial_index] not in direct:
        return set()
    flagged = {i for i, line in enumerate(lines) if i not in {decision_index, initial_index}
               and (_EXTRA_MONEY.search(line) or _TAX_BASIS.search(line))}
    if not flagged:
        return set()
    candidates = []
    for table in body.findall("w:tbl", NS):
        indexes = {positions[p] for p in table.findall(".//w:p", NS)}
        if flagged <= indexes and indexes and max(indexes) < decision_index:
            candidates.append((table, indexes))
    if len(candidates) != 1:
        return set()
    table, indexes = candidates[0]
    if not _single_bid_context_safe(root, body, table, paragraphs, lines, decision_index, initial_index, raw):
        return set()
    # Only a plain 2x4 table, no alternate or hidden content, no merges.
    forbidden = ("tbl", "gridBefore", "gridAfter", "gridSpan", "vMerge", "hMerge",
                 "ins", "del", "moveFrom", "moveTo", "fldSimple", "fldChar", "instrText",
                 "hyperlink", "sdt", "vanish", "webHidden", "specVanish", "br", "tab",
                 "drawing", "object", "pict", "footnoteReference", "endnoteReference")
    if any(table.findall(".//w:" + name, NS) for name in forbidden):
        return set()
    w = "{" + NS["w"] + "}"
    if any(not el.tag.startswith(w) for el in table.iter()):
        return set()
    rows = table.findall("w:tr", NS)
    if (len(rows) != 2 or len(table.findall("w:tblGrid", NS)) != 1
            or len(table.findall("w:tblGrid/w:gridCol", NS)) != 4
            or any(child.tag != w+"gridCol" for child in table.find("w:tblGrid", NS))):
        return set()
    if any(child.tag not in {w+"tblPr", w+"tblGrid", w+"tr"} for child in table):
        return set()
    cells = [row.findall("w:tc", NS) for row in rows]
    if any(len(row) != 4 for row in cells):
        return set()
    if any(child.tag not in {w+"trPr", w+"tc"} for row in rows for child in row):
        return set()
    if any(child.tag not in {w+"tcPr", w+"p"} for row in cells for cell in row for child in cell):
        return set()
    if any(child.tag not in {w+"pPr", w+"r"} for row in cells for cell in row
           for p in cell.findall("w:p", NS) for child in p):
        return set()
    if any(child.tag not in {w+"rPr", w+"t", w+"lastRenderedPageBreak"}
           for row in cells for cell in row
           for run in cell.findall("w:p/w:r", NS) for child in run):
        return set()
    # Rendering metadata must not contain text or nested content. In particular,
    # hidden paragraphs/text in table or run properties cannot become evidence.
    if any(el.attrib or len(el) or (el.text or "").strip()
           for el in table.findall(".//w:lastRenderedPageBreak", NS)):
        return set()
    plain_paragraphs = {p for row in cells for cell in row for p in cell.findall("w:p", NS)}
    plain_text = {t for p in plain_paragraphs for t in p.findall("w:r/w:t", NS)}
    if set(table.findall(".//w:p", NS)) != plain_paragraphs or set(table.findall(".//w:t", NS)) != plain_text:
        return set()
    if any(len(t) for t in plain_text):
        return set()
    allowed_properties = {
        "tblPr": {"tblStyle", "tblW", "jc", "tblLayout", "tblBorders", "tblCellMar", "tblLook", "tblInd", "shd"},
        "trPr": {"trHeight", "cantSplit", "tblHeader", "jc"},
        "tcPr": {"tcW", "tcBorders", "shd", "noWrap", "tcMar", "textDirection", "tcFitText", "vAlign"},
    }
    for prop, allowed in allowed_properties.items():
        for el in table.findall(".//w:"+prop, NS):
            if any(child.tag not in {w+name for name in allowed} for child in el):
                return set()
            tags = [child.tag for child in el]
            if len(tags) != len(set(tags)):
                return set()
            # A nested formatting property must not contain competing
            # definitions either. No repeated child in this narrow grammar.
            for child in el.iter():
                names = [item.tag for item in child]
                if len(names) != len(set(names)):
                    return set()
    if any(len(el.findall("w:"+prop, NS)) > 1
           for el, prop in [(table, "tblPr"), *((r, "trPr") for r in rows),
                            *((c, "tcPr") for row in cells for c in row)]):
        return set()
    headers, data = [[_normalized_cell(c) for c in row] for row in cells]
    count, identity, money, registration = headers
    if not re.fullmatch(r"кол\s*[-–]\s*во поданных заявок", count):
        return set()
    if not re.fullmatch(
        r"идентификационный номер(?:\s*\(id\)\s*участника| участника\s*\(id\))"
        r"\s*,\s*присвоенный оператором электронной площадки", identity
    ):
        return set()
    if not re.fullmatch(
        r"цена(?: заявки| предложения)?\s*,?\s*(?:руб\.?\s*,?\s*)?"
        r"\(?\s*(?:без(?: учета)?|с(?: учетом)?)\s+ндс\s*\)?(?:,?\s*руб\.?)?", money
    ) or tax_basis(money) != basis:
        return set()
    if registration != "дата и время регистрации заявки" or data[0] != "1" or data[1] != participant:
        return set()
    if not re.fullmatch(r"[0-9]{1,30}", data[1]):
        return set()
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?: [0-9]{3})+)(?:,[0-9]{2})?", data[2]):
        return set()
    if Decimal(data[2].replace(" ", "").replace(",", ".")) != amount:
        return set()
    if not re.fullmatch(r"[0-9]{2}\.[0-9]{2}\.[0-9]{4} [0-9]{1,2}:[0-9]{2}:[0-9]{2} \(мск\)", data[3]):
        return set()
    try:
        datetime.strptime(data[3], "%d.%m.%Y %H:%M:%S (мск)")  # noqa: DTZ007 - validate source wall time
    except ValueError:
        return set()
    # All flagged lines must be the exact admitted header, never the data row
    # or a hidden/additional monetary paragraph in another cell.
    money_indexes = {positions[p] for p in cells[0][2].findall("w:p", NS)}
    return money_indexes if flagged <= money_indexes else set()


def _parse_docx(raw, member, sha):
    root = _read_docx_root(raw)
    return parse_decision_lines([_paragraph_text(p) for p in root.findall(".//w:p", NS)],
                                member, sha, root=root, raw=raw)


def parse_protocol(raw):
    if raw.startswith(b"%PDF-"):
        raise ValueError("PDF protocol requires separate text-layer or OCR review")
    with safe_zip(raw, office_ext=".docx") as z:
        infos = z.infolist()
        if "word/document.xml" in z.namelist():
            return _parse_docx(raw, None, hashlib.sha256(raw).hexdigest())
        if len(infos) > 20 or sum(i.file_size for i in infos) > 20_000_000:
            raise ValueError("archive bounds")
        members = [i for i in infos if i.filename.lower().endswith(".docx")]
        if len(members) != 1 or members[0].file_size > 1_000_000 or members[0].flag_bits & 1:
            raise ValueError("expected one bounded DOCX protocol")
        member = members[0]
        content = z.read(member)
    return _parse_docx(content, member.filename, hashlib.sha256(content).hexdigest())


def parse_decision_lines(lines, member, member_sha256, *, root=None, raw=None):
    best = [(i, DECISION.search(line)) for i, line in enumerate(lines) if DECISION.search(line)]
    initial = [(i, INITIAL.search(line)) for i, line in enumerate(lines) if INITIAL.search(line)]
    if len(best) != 1 or len(initial) != 1:
        return alternate_decision(lines, member, member_sha256)
    i, m = best[0]
    j, n = initial[0]
    if not explicit_clause(lines[i],m):
        raise ValueError("non-affirmative best bid decision")
    prices = list(BID_PRICE.finditer(lines[i], m.end()))
    if len(prices) == 1:
        bid = prices[0]
        tax_tail = lines[i][bid.end():]
    elif len(prices) == 2 and prices[0].group().lower().startswith("на общую сумму") and re.search(
        r"с учетом единичных расценок\s*$", lines[i][prices[0].end():prices[1].start()], re.IGNORECASE
    ):
        bid = prices[0]
        tax_tail = lines[i][bid.end():prices[1].start()]
    else:
        raise ValueError("ambiguous or absent explicit bid price")
    if not explicit_price_bridge(lines[i][m.end():bid.start()]):
        raise ValueError("bid price not directly bound to decision")
    def price(s):
        return str(Decimal(s.replace(" ", "").replace("\u00a0", "").replace(",", ".")))

    basis = tax_basis(tax_tail)
    table_bound = _corroborated_single_bid_table(root, lines, i, j, m["participant"],
                                               Decimal(price(bid[1])), basis, raw=raw)
    reject_unbound_monetary_paragraphs(lines, {i,j} | table_bound)
    return {"member": member, "member_sha256": member_sha256,
            "decision": "BEST_BID_SELECTED_NOT_SIGNED_CONTRACT",
            "participant_platform_id": m["participant"] or m["leader"],
            "participant_role": "group_leader" if m["leader"] else "participant",
            "participant_legal_identity": None,
            "initial_price_rub": price(n[1]), "best_bid_rub": price(bid[1]),
            "initial_price_tax_basis": tax_basis(lines[j]),
            "best_bid_tax_basis": basis,
            "contract_amount": None, "best_bid_paragraph": i, "best_bid_evidence": lines[i],
            "initial_price_paragraph": j, "initial_price_evidence": lines[j]}


def alternate_decision(lines, member, member_sha256):
    base = {"member": member, "member_sha256": member_sha256,
            "participant_platform_id": None, "participant_legal_identity": None,
            "contract_amount": None, "parser_schema": "gpb_outcome_v3"}
    # Admit only a complete affirmative decision; unsupported trailing
    # qualifiers require review. A separate, explicit no-contract directive
    # does not negate the decision.
    unsuccessful = re.compile(
        r"признать\s+(?:(?:открытый|закрытый)\s+)?"
        r"(?:конкурентный\s+отбор|конкурс|аукцион)\s+несостоявшимся"
        r"\s*(?:\.\s*(?:договор\s+не\s+заключать\s*\.?)?)?\s*$",
        re.IGNORECASE,
    )
    failed = [(i,line) for i,line in enumerate(lines)
              if (match:=unsuccessful.search(line)) and explicit_clause(line,match)]
    if len(failed) == 1:
        i, evidence = failed[0]
        return {**base, "decision": "PROCEDURE_DECLARED_UNSUCCESSFUL",
                "decision_paragraph": i, "decision_evidence": evidence}
    winner = [(i, re.search(r"Комиссия приняла решение (?:о выборе наиболее выгодных условий.{0,220}в заявке|определить лучшей заявкой по Конкурентному отбору заявку) Участника №\s*(\d+)(?: \(далее [–-] Победитель\))? с ценовым предложением", line, re.IGNORECASE))
              for i, line in enumerate(lines)]
    winner = [(i, m) for i, m in winner if m and explicit_clause(lines[i],m)]
    headers = [i for i, line in enumerate(lines) if re.search(
        r"Начальная \(максимальная\) цена договора:\s*$", line, re.IGNORECASE)]
    if len(winner) != 1 or len(headers) != 1:
        raise ValueError("ambiguous or absent explicit decision")
    i, m = winner[0]
    j = headers[0]
    gross = re.compile(r"^\s*-?\s*" + MONEY + r"\s*(?:руб\.\s*)?с НДС(?:[.;,\s]|$)", re.IGNORECASE)
    def unique_amount(start, stop):
        matches = [(k, gross.search(lines[k])) for k in range(start+1, min(start+5,stop,len(lines)))]
        matches = [(k, v) for k, v in matches if v]
        if len(matches) != 1:
            raise ValueError("ambiguous gross price")
        k, v = matches[0]
        # Accept only a complete monetary line. No unparsed suffix may
        # hide extra integer, decimal or differently formatted amounts.
        included = r"с\s+(?:уч[её]том\s+)?НДС"
        excluded = r"без\s+(?:уч[её]та\s+)?НДС"
        rub = r"\s*(?:руб\.\s*)?"
        repeated = rf"(?:\s*[,.;]\s*{included})*"
        net = rf"(?:\s*[;,]\s*{MONEY}{rub}{excluded})?"
        supported = rf"\s*-?\s*{MONEY}{rub}{included}{repeated}{net}\s*[.;]?\s*"
        if re.fullmatch(supported, lines[k], re.IGNORECASE) is None:
            raise ValueError("ambiguous gross price tax basis")
        # A separately stated net amount is supported once, in either order.
        # Other money or tax evidence throughout this section requires review.
        separate_net = re.compile(rf"\s*-?\s*{MONEY}{rub}{excluded}\s*[.;]?\s*",re.IGNORECASE)
        net_rows=[index for index in range(start+1,stop)
                  if index!=k and separate_net.fullmatch(lines[index])]
        inline_net = bool(re.search(excluded,lines[k],re.IGNORECASE))
        if len(net_rows)>1 or (net_rows and inline_net):
            raise ValueError("ambiguous monetary paragraph")
        bound={k,*net_rows}
        reject_unbound_monetary_paragraphs(lines[start+1:stop],{index-start-1 for index in bound})
        return k, str(Decimal(v[1].replace(" ", "").replace("\u00a0", "").replace(",", "."))), bound
    if j >= i:
        raise ValueError("ambiguous gross price order")
    a, initial, initial_bound = unique_amount(j, i)
    b, bid, bid_bound = unique_amount(i, len(lines))
    # Price-bearing paragraphs alone may carry monetary evidence. Heading
    # tails and the preamble must not introduce unbound monetary claims.
    reject_unbound_monetary_paragraphs(lines,initial_bound|bid_bound)
    return {**base, "decision": "BEST_BID_SELECTED_NOT_SIGNED_CONTRACT",
            "participant_role": "procedure_local_ordinal", "participant_local_ordinal": m[1],
            "initial_price_rub": initial, "best_bid_rub": bid,
            "initial_price_tax_basis": "includes_vat", "best_bid_tax_basis": "includes_vat",
            "initial_price_paragraph": a, "initial_price_evidence": lines[a],
            "best_bid_paragraph": i, "best_bid_evidence": lines[i],
            "best_bid_price_paragraph": b, "best_bid_price_evidence": lines[b]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    os.umask(0o077)
    rows = []
    for r in json.loads((a.root / "document-pilot-receipts.json").read_text()):
        if r.get("document_role") != "published_protocol" or r["capture_status"] != "captured":
            continue
        f = a.root / "originals" / r["file"]
        if f.parent != a.root / "originals" or f.stem != r["sha256"]:
            raise ValueError("protocol source path mismatch")
        raw = read_verified_bytes(f, r["sha256"])
        try:
            result = parse_protocol(raw)
        except (ValueError, zipfile.BadZipFile, KeyError, ElementTree.ParseError) as exc:
            result = {"decision": "REVIEW_REQUIRED", "error": str(exc)}
        rows.append({"external_id": r["external_id"], "protocol_sha256": r["sha256"],
                     "document_url": r["document_url"], **result})
    with a.output.open("x") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
    print("protocols", len(rows), "explicit decisions", sum(r["decision"] == "BEST_BID_SELECTED_NOT_SIGNED_CONTRACT" for r in rows))


if __name__ == "__main__":
    main()
