"""Offline, read-only catalog readiness of one exact retained SOAP XML control.

Uses DTR's established strict namespace/identity projector. An observation is
not an admitted assertion, a saved card, a current-market verdict, or coverage
of the attachments. No legal eligibility or owner outcome is inferred.
"""

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime

from src.modules.daily_tender_run.soap_discovery.soap_projection import (
    BASE44,
    EP,
    NS44,
    NS223,
    TYPES223,
    ProjectionError,
    one,
    parse_xml,
    path,
    project_tree,
)

from .analysis_catalog import Catalog
from .analysis_prefill import _money_rub, _utc
from .analysis_prefill_notice import _nodes
from .analysis_schemas import FactValue

SHA = re.compile(r"[a-f0-9]{64}\Z")


@dataclass(frozen=True)
class ArchiveControl:
    xml: bytes
    law: str
    procedure_id: str
    edition: int
    document_type: str
    archive_sha256: str
    original_member: str
    xml_sha256: str
    observed_at: datetime


def archive_catalog_readiness(control, *, catalog, checked_at):
    """Caller must independently establish archive/member custody before review."""
    if (
        type(control) is not ArchiveControl
        or type(catalog) is not Catalog
        or type(checked_at) is not datetime
        or checked_at.utcoffset() is None
        or type(control.observed_at) is not datetime
        or control.observed_at.utcoffset() is None
        or control.observed_at > checked_at
        or type(control.xml) is not bytes
        or type(control.archive_sha256) is not str
        or not SHA.fullmatch(control.archive_sha256)
        or type(control.xml_sha256) is not str
        or hashlib.sha256(control.xml).hexdigest() != control.xml_sha256
        or type(control.original_member) is not str
        or not 0 < len(control.original_member) <= 512
        or type(control.edition) is not int
    ):
        raise ValueError("archive control binding")
    root = parse_xml(control.xml)
    n = project_tree(
        root,
        control.xml_sha256,
        control.law,
        control.archive_sha256,
        control.original_member,
        control.document_type,
    )
    if n.registry != control.procedure_id or n.version != control.edition:
        raise ValueError("archive control scope")
    locators = {element: locator for element, locator in _nodes(root)}
    fields = {}

    def ref(element):
        if (
            element is None
            or len(element)
            or element.text is None
            or not element.text.strip()
        ):
            raise ValueError("not a source leaf")
        return {
            "locator": locators[element],
            "text_sha256": hashlib.sha256(element.text.encode("utf-8")).hexdigest(),
            "excerpt": element.text,
        }

    def put(fid, value, elements, reason=None):
        spec = catalog.lookup(fid, None)
        refs = [ref(element) for element in elements if element is not None]
        if value is not None:
            try:
                spec.validate(FactValue(state="KNOWN", value=value))
            except (ValueError, TypeError):
                value, reason = None, "CATALOG_VALUE_UNSUPPORTED"
        if value is not None and not refs:
            raise ValueError("source witness absent")
        fields[fid] = {
            "state": "ARCHIVED_OBSERVED" if value is not None else reason,
            "value": value,
            "source_excerpts": refs,
        }

    if control.law == "44fz":
        notice = path(root, NS44, control.document_type)
        c = path(notice, EP, "commonInfo")
        registry, title, publication = (
            path(c, EP, name)
            for name in ("purchaseNumber", "purchaseObjectInfo", "publishDTInEIS")
        )
        info = path(notice, EP, "notificationInfo")
        deadline = path(path(info, EP, "procedureInfo", "collectingInfo"), EP, "endDT")
        conditions = one(info, "contractConditionsInfo", EP, optional=True)
        price_info = (
            one(conditions, "maxPriceInfo", EP, optional=True)
            if conditions is not None
            else None
        )
        amount = (
            one(price_info, "maxPrice", EP, optional=True)
            if price_info is not None
            else None
        )
        currency = (
            one(price_info, "currency", EP, optional=True)
            if price_info is not None
            else None
        )
        code = (
            one(currency, "code", BASE44, optional=True)
            if currency is not None
            else None
        )
        missing_price = "SOURCE_PRICE_OR_CURRENCY_UNAVAILABLE"
    else:
        c = path(root, NS223, "body", "item", "purchaseNoticeData")
        registry, title, publication = (
            path(c, NS223, name)
            for name in ("registrationNumber", "name", "publicationDateTime")
        )
        deadline = one(c, "submissionCloseDateTime", NS223, optional=True)
        lots = one(c, "lots", NS223, optional=True)
        amount = code = None
        missing_price = (
            "LOT_SCOPE_NOT_SINGLE"
            if lots is not None and len(lots) != 1
            else "SOURCE_PRICE_OR_CURRENCY_UNAVAILABLE"
        )
        if lots is not None and len(lots) == 1:
            lot = path(lots, TYPES223, "lot", "lotData")
            amount = one(lot, "initialSum", TYPES223, optional=True)
            currency = one(lot, "currency", TYPES223, optional=True)
            code = (
                one(currency, "code", TYPES223, optional=True)
                if currency is not None
                else None
            )

    put("procedure.number", n.registry, [registry])
    put("procedure.title", n.title, [title])
    buyer_refs = []
    if n.buyer is not None:
        if control.law == "44fz":
            buyers = path(info, EP, "customerRequirementsInfo")
            buyer_refs = [
                path(path(buyer, EP, "customer"), BASE44, "fullName")
                for buyer in buyers
                if buyer.tag == f"{{{EP}}}customerRequirementInfo"
            ]
        else:
            buyer_refs = [
                path(path(c, NS223, "customer"), TYPES223, "mainInfo", "fullName")
            ]
        if not buyer_refs or any(
            (element.text or "").strip() != n.buyer for element in buyer_refs
        ):
            raise ProjectionError("buyer_witness_disagreement")
    put("customer.name", n.buyer, buyer_refs, "SOURCE_BUYER_MISSING_OR_AMBIGUOUS")
    for fid, dt, raw in (
        ("procedure.published_at", publication, n.published_raw),
        ("procedure.deadline_at", deadline, n.deadline_raw),
    ):
        if raw is None:
            put(fid, None, [], "SOURCE_DATE_UNAVAILABLE")
            continue
        try:
            value = _utc(raw)
        except (ValueError, OverflowError):
            try:
                parsed = datetime.fromisoformat(raw)
            except (ValueError, OverflowError):
                reason = "SOURCE_DATE_FORMAT_UNSUPPORTED"
            else:
                reason = (
                    "EXPLICIT_TIMEZONE_REQUIRED"
                    if parsed.utcoffset() is None or raw.endswith("-00:00")
                    else "SOURCE_DATE_FORMAT_UNSUPPORTED"
                )
            put(fid, None, [dt], reason)
        else:
            if (
                fid == "procedure.published_at"
                and datetime.fromisoformat(value) > control.observed_at
            ):
                put(fid, None, [dt], "PUBLICATION_AFTER_ARCHIVE_OBSERVATION")
            else:
                put(fid, value, [dt])

    value = None
    price_refs = [
        element
        for element in (amount, code)
        if element is not None and not len(element) and (element.text or "").strip()
    ]
    if code is not None and (code.text or "").strip() not in ("RUB", "643", ""):
        missing_price = "SOURCE_CURRENCY_UNSUPPORTED"
    if n.price_rub is not None and amount is not None and code is not None:
        try:
            value = _money_rub(amount.text.strip())
        except (ValueError, ArithmeticError):
            missing_price = "CATALOG_MONEY_PRECISION_OR_RANGE_UNSUPPORTED"
        if value is not None and n.price_rub * 100 != value["minor"]:
            raise ValueError("projected price disagreement")
    put("economics.nmc", value, price_refs, missing_price)

    unknowns = {
        fid: "REQUIRED_DOCUMENT_COVERAGE_UNVERIFIED"
        for fid in (
            "qual.license_required",
            "qual.staff_required",
            "economics.payment_days",
            "economics.application_security",
            "economics.performance_security",
            "economics.direct_cost",
        )
    }
    for fid in unknowns:
        catalog.lookup(fid, None)
    return {
        "schema": "ta.archive-catalog-readiness/1",
        "scope": "ARCHIVE_OBSERVATION_ONLY",
        "catalog_version": catalog.version,
        "catalog_sha256": catalog.sha256,
        "law": control.law,
        "procedure": n.registry,
        "edition": n.version,
        "archive_sha256": control.archive_sha256,
        "original_member": control.original_member,
        "xml_sha256": control.xml_sha256,
        "observed_at_utc": control.observed_at.astimezone(UTC).isoformat(),
        "fields": fields,
        "unresolved_document_fields": unknowns,
        "full_document_extraction_verified": False,
        "current_live_status_verified": False,
        "saved_card_verified": False,
        "mutation_performed": False,
    }
