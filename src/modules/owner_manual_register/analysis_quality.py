"""Read-only diagnostics, not legal currentness, fact admission, or a mutation."""

import hashlib
import re
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, localcontext

from pydantic import TypeAdapter

from src.modules.tender_operator_agent_demo.operator_notice_revision import (
    matched_archived_eis_notification,
)

from .analysis_catalog import Catalog
from .analysis_coverage import Coverage, Provenance
from .analysis_prefill import _money_rub, _utc
from .analysis_prefill_notice import (
    ARCHIVED_NOTICE_PATHS,
    OFFICIAL_NAMESPACES,
    _local,
    _namespace,
    _nodes,
)
from .analysis_schemas import ITEM_ID, FactValue
from .analysis_service import _effective

MAX_XML = 4 * 1024 * 1024
MAX_FIELDS = 5000
_SHA = re.compile(r"[a-f0-9]{64}\Z")
_ITEM = TypeAdapter(ITEM_ID)
_CRITICAL = {
    "economics.nmc": ARCHIVED_NOTICE_PATHS["nmck"],
    "procedure.published_at": {"/commonInfo/publishDTInEIS"},
    "procedure.deadline_at": ARCHIVED_NOTICE_PATHS["application_deadline"],
}


def _need(ok):
    if not ok:
        raise ValueError("analysis quality input is not bound to exact case scope")


def _pin(value):
    return type(value) is str and _SHA.fullmatch(value) is not None


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _clock(value):
    _need(type(value) is datetime and value.utcoffset() is not None)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class ArchivedNotice:
    """Exact archived 44-FZ original from existing admitted custody."""

    xml: bytes
    procedure_id: str
    source_revision: str
    notice_version: int
    acquired_at: datetime


def _leaves(tender, original, now):
    _need(
        type(original) is ArchivedNotice
        and type(original.xml) is bytes
        and 0 < len(original.xml) <= MAX_XML
        and _pin(original.source_revision)
        and _sha(original.xml) == original.source_revision
        and type(original.procedure_id) is str
        and re.fullmatch(r"[0-9]{19}", original.procedure_id) is not None
        and type(original.notice_version) is int
        and 1 <= original.notice_version <= 9999
        and tender["law"] == "44"
        and type(tender["identity"]) is dict
    )
    _clock(original.acquired_at)
    _need(original.acquired_at <= now)
    numbers = {
        n
        for n in (
            tender["identity"].get("native_id"),
            tender.get("reported_procedure_id"),
        )
        if n is not None
    }
    _need(numbers == {original.procedure_id})
    text = original.xml.decode("utf-8-sig", errors="strict")
    _need(
        "<!DOCTYPE" not in text.upper()
        and "<!ENTITY" not in text.upper()
        and "\x00" not in text
    )
    parsed = matched_archived_eis_notification(text, original.procedure_id)
    _need(parsed is not None and parsed["version"] == original.notice_version)
    nodes = list(_nodes(ET.fromstring(text)))
    _need(all(_namespace(n.tag) in OFFICIAL_NAMESPACES for n, _ in nodes))
    notices = [
        (n, path) for n, path in nodes if _local(n.tag).startswith("epNotification")
    ]
    _need(len(notices) == 1)
    notice, branch = notices[0]
    common = [n for n in notice if _local(n.tag) == "commonInfo"]
    _need(len(common) == 1)
    keys = [n for n in common[0] if _local(n.tag) == "purchaseNumber"]
    _need(
        len(keys) == 1
        and not list(keys[0])
        and (keys[0].text or "").strip() == original.procedure_id
    )
    versions = []
    for parent in (notice, common[0]):
        group = [n for n in parent if _local(n.tag) == "versionNumber"]
        _need(len(group) <= 1)
        versions.extend(group)
    _need(
        bool(versions)
        and all(
            not list(n) and (n.text or "").strip() == str(original.notice_version)
            for n in versions
        )
    )
    return branch, {
        path: n.text
        for n, path in nodes
        if path.startswith(branch + "/") and not list(n) and (n.text or "").strip()
    }


def _archive_facts(tender, original, now):
    if original is None:
        return {}
    branch, leaves = _leaves(tender, original, now)

    def ref(locator):
        excerpt = leaves[locator]
        _need(0 < len(excerpt) <= 512)
        return {
            "document_id": "notice-xml",
            "locator": locator,
            "original_sha256": original.source_revision,
            "source_revision": original.source_revision,
            "notice_version": original.notice_version,
            "excerpt": excerpt,
            "text_sha256": _sha(excerpt.encode("utf-8")),
            "acquired_at_utc": _clock(original.acquired_at),
            "method": "EXACT_ARCHIVED_XML_LEAF",
        }

    checks = {}
    for fid, paths in _CRITICAL.items():
        candidates = [
            k for k in leaves if re.sub(r"\[[0-9]+\]", "", k[len(branch) :]) in paths
        ]
        if len(candidates) != 1:
            status = (
                "SOURCE_FIELD_AMBIGUOUS" if candidates else "SOURCE_FIELD_UNAVAILABLE"
            )
            checks[fid] = (status, None, [])
            continue
        loc = candidates[0]
        raw = leaves[loc].strip()
        try:
            refs = [ref(loc)]
            if fid == "economics.nmc":
                parent = re.escape(loc.rsplit("/", 1)[0])
                currencies = [
                    k
                    for k in leaves
                    if re.fullmatch(
                        parent
                        + r"/(?:currencyCode\[[0-9]+\]|currency\[[0-9]+\]/code\[[0-9]+\])",
                        k,
                    )
                ]
                _need(len(currencies) == 1 and leaves[currencies[0]].strip() == "RUB")
                _need(re.fullmatch(r"[0-9]{1,16}(?:\.[0-9]{1,2})?", raw) is not None)
                value = _money_rub(raw)
                refs.append(ref(currencies[0]))
            else:
                value = _utc(raw)
        except (ValueError, ArithmeticError):
            checks[fid] = ("SOURCE_FIELD_UNSUPPORTED", None, [])
        else:
            checks[fid] = ("ARCHIVED_FIELD_OBSERVED", value, refs)
    return checks


def _bound_rows(tender, snapshot, catalog, expected_deal_id, checked_at):
    _need(
        type(tender) is dict
        and type(snapshot) is dict
        and type(catalog) is Catalog
        and type(expected_deal_id) is str
        and 0 < len(expected_deal_id) <= 128
        and tender["organization_id"] == "arvectum"
        and tender["deal_id"] == snapshot["deal_id"] == expected_deal_id
        and type(tender["revision"]) is int
        and tender["revision"] >= 1
        and type(snapshot["registry_revision"]) is int
        and tender["revision"] == snapshot["registry_revision"]
        and type(snapshot["analysis_revision"]) is int
        and snapshot["analysis_revision"] >= 0
        and snapshot["catalog_sha256"] == catalog.sha256
        and snapshot["catalog_version"] == catalog.version
    )
    rows = snapshot["fields"]
    _need(type(rows) is list and len(rows) <= MAX_FIELDS)
    by_addr = {}
    for row in rows:
        addr = (row["field_id"], row["item_id"])
        if addr[1] is not None:
            _ITEM.validate_python(addr[1], strict=True)
        spec = catalog.lookup(*addr)
        effective = row["effective"]
        _need(
            addr not in by_addr
            and row["kind"] == spec.kind
            and type(row["updated_revision"]) is int
            and 0 <= row["updated_revision"] <= snapshot["analysis_revision"]
            and type(effective["verified"]) is bool
            and not (effective.get("origin") == "INFERRED" and effective["verified"])
            and (
                effective.get("source_revision") is None
                or _pin(effective["source_revision"])
            )
            and type(row["extracted"]) is list
            and len(row["extracted"]) <= 64
        )
        fact = FactValue(state=effective["state"], value=effective["value"])
        spec.validate(fact)
        # A verified flag in a raw snapshot is not self-authenticating. Require
        # coherent stock reducer output and nonempty exact stored witnesses.
        # This checks readback structure, never creates source-admission proof.
        if effective["verified"] or effective.get("verification") == "VERIFIED":
            extracted = row["extracted"]
            _need(
                effective["verified"] is True
                and effective.get("verification") == "VERIFIED"
                and effective.get("origin") == "DECLARED"
                and spec.canonical_projection is None
                and row.get("owner_override") is None
                and row["updated_revision"] > 0
                and bool(extracted)
                and all(type(a) is dict and "assertion_id" in a for a in extracted)
                and len({a["assertion_id"] for a in extracted}) == len(extracted)
                and _effective(spec, extracted, None) == effective
                and datetime.fromisoformat(effective["as_of_utc"]) <= checked_at
            )
        coverage = Coverage.model_validate(row.get("coverage", {}))
        provenance = Provenance.model_validate(row.get("provenance", {}))
        if coverage.reviewed_at_utc is not None:
            _need(datetime.fromisoformat(coverage.reviewed_at_utc) <= checked_at)
        _need(
            coverage.state not in {"REVIEWED_NOT_FOUND", "QUALIFIED_CONDITION_FOUND"}
            or fact.state == "UNKNOWN"
        )
        _need(
            coverage.state != "REVIEWED_FOUND"
            or fact.state in {"KNOWN", "NOT_APPLICABLE"}
        )
        by_addr[addr] = (fact, effective, coverage, provenance, len(row["extracted"]))
    return by_addr


def _cross_checks(fields):
    def known(fid, item=None):
        row = fields.get((fid, item))
        return row if row is not None and row[0].state == "KNOWN" else None

    def same_source(rows):
        return len({r[1].get("source_revision") for r in rows} - {None}) <= 1

    findings = []

    def flag(code, ids, item=None, **detail):
        findings.append(
            {"code": code, "addresses": [[fid, item] for fid in ids], **detail}
        )

    for a, b, parse in (
        ("procedure.published_at", "procedure.deadline_at", datetime.fromisoformat),
        ("scope.period_start", "scope.period_end", date.fromisoformat),
    ):
        ra, rb = known(a), known(b)
        if ra is None or rb is None:
            continue
        if not same_source((ra, rb)):
            flag("INPUT_REVISIONS_DIFFER", (a, b))
        elif parse(ra[0].value) > parse(rb[0].value):
            flag("CHRONOLOGY_REVERSED", (a, b))
    for duration, basis in (
        ("economics.payment_days", "economics.payment_time_basis"),
        ("economics.billing_interval_days", "economics.billing_time_basis"),
        ("sla.acceptance_days", "sla.acceptance_time_basis"),
    ):
        if known(duration) is not None and known(basis) is None:
            flag("TIME_BASIS_UNRESOLVED", (duration, basis))
    ids = ("position.quantity", "position.unit_price", "position.total_price")
    for item in sorted(
        {item for fid, item in fields if fid == ids[0] and item is not None}
    ):
        parts = [known(fid, item) for fid in ids]
        if any(row is None for row in parts):
            continue
        if not same_source(parts):
            flag("INPUT_REVISIONS_DIFFER", ids, item)
            continue
        qty, unit, total = (row[0].value for row in parts)
        if unit["currency"] != total["currency"]:
            flag("MONEY_CURRENCY_UNCOMPARABLE", ids, item)
            continue
        with localcontext() as ctx:
            ctx.prec = 48
            expected = Decimal(qty) * unit["minor"]
        if expected != expected.to_integral_value() or abs(expected) > 10**18:
            flag("POSITION_ROUNDING_OR_AMOUNT_REVIEW", ids, item)
        elif int(expected) != total["minor"]:
            flag(
                "POSITION_QUANTITY_PRICE_MISMATCH",
                ids,
                item,
                expected_minor=int(expected),
                recorded_minor=total["minor"],
                currency=total["currency"],
            )
    return findings


def audit_analysis(
    *, tender, snapshot, catalog, expected_deal_id, checked_at, original=None
):
    """Assess already-read snapshots. Pure: no I/O, authorization or promotion."""
    checked = _clock(checked_at)
    fields = _bound_rows(tender, snapshot, catalog, expected_deal_id, checked_at)
    archive = _archive_facts(tender, original, checked_at)
    critical = []
    for fid in _CRITICAL:
        if fid not in catalog.fields:
            continue
        row = fields.get((fid, None))
        fact = row[0] if row is not None else None
        state, expected, refs = archive.get(fid, ("SOURCE_NOT_SUPPLIED", None, []))
        if expected is not None:
            catalog.fields[fid].validate(FactValue(state="KNOWN", value=expected))
            if fact is None:
                state = "CARD_FIELD_NOT_RETURNED"
            elif fact.state == "CONFLICT":
                state = "CARD_CONFLICT_RECORDED"
            elif fact.state != "KNOWN":
                state = "CARD_VALUE_UNRESOLVED"
            elif row[1].get("source_revision") not in (None, original.source_revision):
                state = "DIFFERENT_CARD_SOURCE_REVISION"
            elif (
                fid == "economics.nmc"
                and tender["identity"].get("lot_confirmed") is True
            ):
                state = "LOT_PRICE_NOT_ANCHORED"
            elif (
                fid == "economics.nmc"
                and fact.value["currency"] != expected["currency"]
            ):
                state = "INCOMPARABLE_CURRENCY"
            else:
                actual = fact.value if fid == "economics.nmc" else _utc(fact.value)
                state = (
                    "MATCH_ARCHIVED" if actual == expected else "CONFLICT_WITH_ARCHIVED"
                )
        critical.append(
            {
                "field_id": fid,
                "state": state,
                "card_state": fact.state if fact else None,
                "card_value": fact.value if fact else None,
                "archive_value": expected,
                "source_excerpts": refs,
            }
        )
    assessment = [
        {
            "field_id": fid,
            "item_id": item,
            "fact_state": r[0].state,
            "coverage_state": r[2].state,
            "provenance_state": r[3].state,
            "source_traceability": r[3].source_traceability,
            "existing_verified": r[1]["verified"],
            "assertion_count": r[4],
        }
        for (fid, item), r in fields.items()
    ]
    return {
        "schema": "ta.owner-analysis-quality/1",
        "scope": "READ_ONLY_REVIEW_NOT_ADMISSION",
        "checked_at_utc": checked,
        "deal_id": expected_deal_id,
        "registry_revision": snapshot["registry_revision"],
        "analysis_revision": snapshot["analysis_revision"],
        "catalog_sha256": catalog.sha256,
        "archived_notice_revision": original.source_revision if original else None,
        "current_live_status_verified": False,
        "full_extraction_verified": False,
        "field_counts": dict(Counter(row["fact_state"] for row in assessment)),
        "coverage_counts": dict(Counter(row["coverage_state"] for row in assessment)),
        "coverage_metadata_columns_returned": sum(
            "coverage" in row for row in snapshot["fields"]
        ),
        "existing_verified_count": sum(row["existing_verified"] for row in assessment),
        "missing_scalar_fields_from_readback": sorted(
            fid
            for fid, spec in catalog.fields.items()
            if spec.group is None and (fid, None) not in fields
        ),
        "critical_source_consistency": critical,
        "findings": _cross_checks(fields),
        "fields": assessment,
        "fact_mutation_performed": False,
        "lifecycle_mutation_performed": False,
    }
