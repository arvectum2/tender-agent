"""Store immutable source-bound protocol decisions on existing document records."""
from __future__ import annotations

import json
import os
import re
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from xml.etree import ElementTree


def prepare(root, *, verified_receipts=None):
    from scripts.research.capture_gpb_priority_details import Visible
    from scripts.research.link_gpb_document_receipts import prepare as prepare_originals
    from scripts.research.read_gpb_named_decisions import parse_named_protocol
    from scripts.research.read_gpb_protocol_decisions import parse_protocol
    from scripts.research.technical_document_evidence import read_verified_bytes

    rows = []
    for receipt in (prepare_originals(root) if verified_receipts is None else verified_receipts):
        if receipt.get("document_role") != "published_protocol":
            continue
        path = root / "originals" / receipt["file"]
        if path.parent != root / "originals" or path.stem != receipt["sha256"]:
            raise ValueError("protocol path mismatch")
        raw = read_verified_bytes(path, receipt["sha256"])
        try:
            decision = parse_protocol(raw)
        except (ValueError, KeyError, zipfile.BadZipFile, ElementTree.ParseError):
            try:
                detail_raw = read_verified_bytes(root / (receipt["external_id"].replace(":", "-") + ".html"), receipt["detail_sha256"])
                visible = Visible()
                visible.feed(detail_raw.decode("utf8"))
                decision = parse_named_protocol(raw, visible.tokens[0])
            except (ValueError, KeyError, IndexError, zipfile.BadZipFile, ElementTree.ParseError):
                continue
        rows.append({"external_id": receipt["external_id"], "protocol_sha256": receipt["sha256"],
                     "document_url": receipt["document_url"], "parser_schema": "gpb_best_bid_v2",
                     **decision})
    return rows


def replay_decision_evidence(row):
    """Re-derive semantic fields from the quoted evidence with the source parsers."""
    from scripts.research.read_gpb_named_decisions import named_lines
    from scripts.research.read_gpb_protocol_decisions import parse_decision_lines

    schema=row["parser_schema"]
    member=row["member"];sha=row["member_sha256"]
    if member is None and sha!=row["protocol_sha256"]:
        raise ValueError("direct DOCX member identity mismatch")
    if row["decision"]=="PROCEDURE_DECLARED_UNSUCCESSFUL":
        derived=parse_decision_lines([row["decision_evidence"]],member,sha)
    elif schema=="gpb_outcome_v3":
        if not row["initial_price_paragraph"]<row["best_bid_paragraph"]:
            raise ValueError("ordinal evidence order mismatch")
        # v3 stores the gross amount, not its heading. Only replay the
        # operative clause and gross-amount semantics, not an absent heading.
        derived=parse_decision_lines(["Начальная (максимальная) цена договора:",
                                     row["initial_price_evidence"], "", "", "", row["best_bid_evidence"],
                                     row["best_bid_price_evidence"]],member,sha)
    else:
        prefixes=["initial_price","best_bid"]
        if schema=="gpb_named_outcome_v4":
            prefixes.append("protocol_reference")
        evidence={}
        for prefix in prefixes:
            index=row[prefix+"_paragraph"];text=row[prefix+"_evidence"]
            if index in evidence and evidence[index]!=text:
                raise ValueError("conflicting paragraph evidence")
            evidence[index]=text
        lines=[evidence[k] for k in sorted(evidence)]
        if schema=="gpb_named_outcome_v4":
            derived=named_lines(lines,member,sha,row["detail_title_evidence"])
        else:
            derived=parse_decision_lines(lines,member,sha)
    expected={k:v for k,v in row.items() if k not in {"external_id","protocol_sha256","document_url"} and not k.endswith("_paragraph")}
    observed={k:v for k,v in derived.items() if not k.endswith("_paragraph")}
    if schema=="gpb_best_bid_v2":
        observed.setdefault("parser_schema","gpb_best_bid_v2")
    if expected!=observed:
        raise ValueError("decision semantic evidence mismatch")


def validate_decision(row):
    """Require the complete evidence structure of the corresponding parser."""
    def nonempty(k):
        v=row.get(k)
        return isinstance(v,str) and bool(v.strip()) and len(v)<=1_000_000
    def paragraph(prefix):
        v=row.get(prefix+"_paragraph")
        return type(v) is int and 0<=v<=1_000_000 and nonempty(prefix+"_evidence")
    def pattern(k,regex):
        return isinstance(row.get(k),str) and bool(re.fullmatch(regex,row[k]))
    base={"external_id","protocol_sha256","document_url","parser_schema","decision","member","member_sha256",
          "participant_platform_id","participant_legal_identity","contract_amount"}
    schema=row.get("parser_schema");decision=row.get("decision");role=row.get("participant_role")
    member=row.get("member")
    if (not base<=set(row) or not all(pattern(k,r"[0-9a-f]{64}") for k in ("protocol_sha256","member_sha256"))
            or not nonempty("external_id") or not nonempty("document_url")
            or (member is not None and (not nonempty("member") or not member.lower().endswith(".docx")))
            or row["participant_legal_identity"] is not None or row["contract_amount"] is not None):
        raise ValueError("invalid decision evidence structure")
    if decision=="PROCEDURE_DECLARED_UNSUCCESSFUL":
        if (schema!="gpb_outcome_v3" or set(row)!=base|{"decision_paragraph","decision_evidence"}
                or row["participant_platform_id"] is not None or not paragraph("decision")
                or not re.search(r"признать.{0,180}несостоявш(?:имся|имися)",row["decision_evidence"],re.IGNORECASE)):
            raise ValueError("invalid unsuccessful decision evidence")
        replay_decision_evidence(row)
        return
    common=base|{"participant_role","initial_price_rub","best_bid_rub","initial_price_tax_basis","best_bid_tax_basis",
                 "best_bid_paragraph","best_bid_evidence","initial_price_paragraph","initial_price_evidence"}
    tax=(None,"excludes_vat","includes_vat","includes_all_taxes_and_payments")
    if (decision!="BEST_BID_SELECTED_NOT_SIGNED_CONTRACT" or not common<=set(row)
            or not all(pattern(k,r"[0-9]{1,30}[.][0-9]{2}") for k in ("initial_price_rub","best_bid_rub"))
            or not paragraph("initial_price") or not paragraph("best_bid")
            or any(row[k] not in tax for k in ("initial_price_tax_basis","best_bid_tax_basis"))):
        raise ValueError("invalid best bid evidence structure")
    if schema=="gpb_best_bid_v2":
        valid=set(row)==common and role in ("participant","group_leader") and pattern("participant_platform_id",r"[0-9]{1,40}")
    elif schema=="gpb_outcome_v3":
        valid=(set(row)==common|{"participant_local_ordinal","best_bid_price_paragraph","best_bid_price_evidence"}
               and role=="procedure_local_ordinal" and row["participant_platform_id"] is None
               and pattern("participant_local_ordinal",r"[0-9]{1,40}") and paragraph("best_bid_price")
               and row["best_bid_paragraph"]<row["best_bid_price_paragraph"]<=row["best_bid_paragraph"]+4
               and row["initial_price_tax_basis"]==row["best_bid_tax_basis"]=="includes_vat")
    elif schema=="gpb_named_outcome_v4":
        extra={"participant_name_as_published","participant_address_as_published","participant_identity_verification",
               "protocol_procedure_reference","protocol_reference_paragraph","protocol_reference_evidence","detail_title_evidence"}
        valid=(set(row)==common|extra and role=="participant_named_in_protocol" and row["participant_platform_id"] is None
               and row.get("participant_identity_verification")=="PUBLISHED_NAME_AND_ADDRESS_IN_EXPLICIT_DECISION_NOT_INN_VERIFIED"
               and all(nonempty(k) for k in extra-{"protocol_reference_paragraph"}) and paragraph("protocol_reference")
               and row["protocol_reference_paragraph"]<25 and row["initial_price_paragraph"]<row["best_bid_paragraph"])
    else:
        valid=False
    if not valid:
        raise ValueError("invalid decision evidence structure")
    replay_decision_evidence(row)


def attach_decision(meta, row):
    if not meta or meta.get("source") != "etp_gpb":
        raise ValueError("unexpected source metadata")
    refs = meta.get("capture_receipts", [])
    if not isinstance(refs, list):
        raise TypeError("invalid capture receipts")
    refs = [*refs]
    if "capture_receipt" in meta:
        refs.append(meta["capture_receipt"])
    if any(not isinstance(r, dict) for r in refs):
        raise ValueError("invalid capture receipts")
    if not any(r and r.get("sha256") == row["protocol_sha256"]
               and r.get("document_url") == row["document_url"]
               and r.get("external_id") == row["external_id"]
               and r.get("document_role") == "published_protocol" for r in refs):
        raise ValueError("protocol capture evidence mismatch")
    if (row.get("decision") not in {"BEST_BID_SELECTED_NOT_SIGNED_CONTRACT", "PROCEDURE_DECLARED_UNSUCCESSFUL"}
            or row.get("parser_schema") not in {"gpb_best_bid_v2", "gpb_outcome_v3", "gpb_named_outcome_v4"}
            or row.get("participant_legal_identity") is not None
            or row.get("contract_amount") is not None):
        raise ValueError("unsupported or unverified decision")
    if row["parser_schema"] == "gpb_named_outcome_v4" and (
        row.get("decision") != "BEST_BID_SELECTED_NOT_SIGNED_CONTRACT"
        or row.get("participant_platform_id") is not None
        or row.get("participant_identity_verification") != "PUBLISHED_NAME_AND_ADDRESS_IN_EXPLICIT_DECISION_NOT_INN_VERIFIED"
        or not all(row.get(k) for k in ("participant_name_as_published", "participant_address_as_published",
                                        "protocol_procedure_reference", "detail_title_evidence", "protocol_reference_evidence"))
    ):
        raise ValueError("unverified named participant")
    if "protocol_decision" in meta:
        prior = meta["protocol_decision"]
        # The same immutable original may have several publication URLs.
        # Validate the incoming receipt above, keep the first verified decision,
        # and never allow any semantic field to change.
        if {k: v for k, v in prior.items() if k != "document_url"} != {
            k: v for k, v in row.items() if k != "document_url"
        }:
            raise ValueError("prior decision conflicts")
        validate_decision(row)
        return meta
    validate_decision(row)
    return {**meta, "protocol_decision": row}


def persist(session, rows):
    from sqlalchemy import select, update

    from src.tender_research.models import ProcurementTender, ProcurementTenderDocument

    t, d = ProcurementTender.__table__, ProcurementTenderDocument.__table__
    changed = 0
    for row in rows:
        actual = session.execute(select(d.c.id, d.c.raw_meta)
            .join(t, t.c.id == d.c.tender_id)
            .where(t.c.source == "etp_gpb", t.c.external_id == row["external_id"],
                   d.c.sha256 == row["protocol_sha256"])).one()
        meta = attach_decision(actual.raw_meta, row)
        if meta != actual.raw_meta:
            session.execute(update(d).where(d.c.id == actual.id).values(
                raw_meta=meta, updated_at=datetime.now(UTC)))
            changed += 1
    return {"updated": changed, "verified": len(rows)}


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--prepare":
        print(json.dumps(prepare(Path(sys.argv[2])), ensure_ascii=False))
        return
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session

    engine = create_engine(os.environ["AI_CORP_DATABASE_URL"])
    with Session(engine) as session, session.begin():
        if session.execute(text("select current_database()")).scalar_one() != "arvectum_local":
            raise ValueError("unexpected database")
        result = persist(session, json.load(sys.stdin))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
