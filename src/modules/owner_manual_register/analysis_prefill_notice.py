"""Build field witnesses from an already held exact 44-FZ notice XML.

The caller supplies the admitted source revision and current notice version.
No retrieval, admission, registry mutation, or source-status assertion.
"""

import hashlib
import re
import xml.etree.ElementTree as ET

from src.modules.owner_manual_register import analysis_prefill as p
from src.modules.tender_operator_agent_demo.operator_notice_revision import (
    matched_archived_eis_notification,
)

# Exact namespaces observed in retained first-party EIS 44-FZ export XML.
# Do not admit an arbitrary URL prefix or foreign same-local-name nodes.
OFFICIAL_NAMESPACES = {
    "http://zakupki.gov.ru/44fz/types/1",
    "http://zakupki.gov.ru/oos/export/1",
    "http://zakupki.gov.ru/oos/EPtypes/1",
    "http://zakupki.gov.ru/oos/base/1",
    "http://zakupki.gov.ru/oos/common/1",
}


def _namespace(tag):
    return tag[1:].split("}", 1)[0] if tag.startswith("{") else ""


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _nodes(root):
    stack = [(root, _local(root.tag) + "[1]", 0)]
    count = 0
    while stack:
        node, path, depth = stack.pop()
        count += 1
        p._require(count <= 100000 and depth <= 64 and len(path) <= 500)
        yield node, path
        counts = {}
        children = []
        for child in node:
            name = _local(child.tag)
            counts[name] = counts.get(name, 0) + 1
            children.append(
                (child, path + "/" + name + "[" + str(counts[name]) + "]", depth + 1)
            )
        stack.extend(reversed(children))


def _one(nodes, tag):
    rows = [
        ((n.text or "").strip(), path)
        for n, path in nodes
        if _local(n.tag) == tag and (n.text or "").strip()
    ]
    return rows[0] if len(rows) == 1 and len(rows[0][0]) <= 2048 else None


def notice_witnesses(
    *,
    xml_bytes,
    artifact_sha256,
    source_revision,
    observed_at_utc,
    expected_number,
    expected_version,
    report,
    allow_unqualified=False,
):
    """Return source-reference registry + explicit structured candidates.

    Exact original selected version only. A caller still must independently
    authorize this revision/target and bind each final assertion digest.
    Unsupported encoding/ambiguity yields review, not inferred data.
    """
    p._require(
        type(xml_bytes) is bytes
        and 0 < len(xml_bytes) <= 12_000_000
        and hashlib.sha256(xml_bytes).hexdigest() == p._pin(artifact_sha256)
    )
    rev = p._pin(source_revision)
    at = p._utc(observed_at_utc)
    p._require(
        type(expected_number) is str
        and re.fullmatch(r"[0-9]{19}", expected_number)
        and type(expected_version) is int
        and expected_version > 0
        and type(report) is dict
        and type(allow_unqualified) is bool
        and report.get("notice_revision_requires_review") is not True
    )
    text = xml_bytes.decode("utf-8-sig")
    p._require("<!DOCTYPE" not in text.upper() and "<!ENTITY" not in text.upper())
    parsed = matched_archived_eis_notification(text, expected_number)
    p._require(
        type(parsed) is dict
        and parsed.get("purchase_number") == expected_number
        and parsed.get("version") == expected_version
    )
    root = ET.fromstring(text)
    allowed = OFFICIAL_NAMESPACES | ({""} if allow_unqualified else set())
    p._require(_namespace(root.tag) in allowed)
    notices = [
        n
        for n in root.iter()
        if _local(n.tag).startswith("epNotification")
        and not any(
            k in _local(n.tag).lower() for k in ("cancel", "protocol", "terminate")
        )
    ]
    p._require(len(notices) == 1)
    notice = notices[0]
    common = [n for n in notice if _local(n.tag) == "commonInfo"]
    p._require(len(common) == 1)
    versions = {
        (n.text or "").strip()
        for parent in (notice, common[0])
        for n in parent
        if _local(n.tag) == "versionNumber"
    }
    p._require(versions == {str(expected_version)})
    nodes = list(_nodes(notice))
    p._require(all(_namespace(n.tag) in allowed for n, x in nodes))

    def relative(path):
        return (
            "/" + re.sub(r"\[\d+\]", "", path).split("/", 1)[1] if "/" in path else ""
        )

    def scoped(paths):
        rows = [
            ((n.text or "").strip(), x)
            for n, x in nodes
            if relative(x) in paths and (n.text or "").strip()
        ]
        return rows[0] if len(rows) == 1 and len(rows[0][0]) <= 2048 else None

    proof = report.get("_verified_notice_facts")
    p._require(
        type(proof) is dict
        and report.get("procurement_number") == expected_number
        and proof.get("registry_number") == expected_number
        and type(proof.get("values")) is dict
    )
    file_id = proof.get("file_id")
    p._require(type(file_id) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", file_id))
    held = {}
    structured = []

    def add(fid, tag, value, path, ref=None):
        ref = ref or "eis-xml:" + file_id + ":" + tag
        locator = "XML:" + path.lstrip("/")
        p._require(0 < len(locator) <= 512)
        e = {
            "kind": "SOURCE_DOCUMENT",
            "ref_id": ref,
            "artifact_sha256": artifact_sha256,
            "locator": locator,
            "source_revision": rev,
            "observed_at_utc": at,
        }
        held[ref] = {
            "field_id": fid,
            "item_id": None,
            "fact_sha256": p._digest({"state": "KNOWN", "value": value}),
            "evidence": e,
        }
        return ref

    # Exact established notice paths from retained 44-FZ source fixtures;
    # foreign/lookalike descendants never become verified evidence.
    paths = {
        "procurement_title": {"/commonInfo/purchaseObjectInfo"},
        "application_deadline": {
            "/commonInfo/endDT",
            "/notificationInfo/endDT",
            "/notificationInfo/procedureInfo/collectingInfo/endDT",
        },
        "nmck": {
            "/commonInfo/maxPrice",
            "/notificationInfo/contractConditionsInfo/maxPriceInfo/maxPrice",
        },
    }
    for key, (fid, tag) in p.NOTICE.items():
        row = scoped(paths[key])
        if row is None or proof["values"].get(key) != row[0]:
            continue
        value, path = row
        try:
            if key == "application_deadline":
                value = p._utc(value)
            elif key == "nmck":
                parent = path.rsplit("/", 1)[0]
                currency = {
                    ((n.text or "").strip())
                    for n, x in nodes
                    if (n.text or "").strip()
                    and (
                        x.rsplit("/", 1)[0] == parent
                        and _local(n.tag) == "currencyCode"
                        or x.rsplit("/", 2)[0] == parent
                        and _local(n.tag) == "code"
                        and "/currency[" in x
                    )
                }
                if currency != {"RUB"}:
                    continue
                value = p._money_rub(value)
            add(fid, tag, value, path)
        except (ValueError, TypeError, ArithmeticError):
            continue
    # Only explicitly scoped customer identity, not unrelated organizer/placer.
    customers = [
        (n, path)
        for n, path in nodes
        if relative(path)
        in (
            "/commonInfo/customer",
            "/notificationInfo/customerRequirementsInfo/customerRequirementInfo/customer",
        )
    ]
    if len(customers) == 1:
        _customer, path = customers[0]
        prefix = path + "/"
        cn = [(n, x) for n, x in nodes if x.startswith(prefix)]
        # Buyer name is a canonical observation, never a registry write.
        # Do not substitute purchaseResponsibleInfo/responsibleOrgInfo.
        name_rows = [
            ((n.text or "").strip(), x)
            for n, x in cn
            if x.rsplit("/", 1)[0] == path
            and _local(n.tag) == "fullName"
            and (n.text or "").strip()
        ]
        if len(name_rows) == 1 and len(name_rows[0][0]) <= 2048:
            value, loc = name_rows[0]
            ref = add("customer.name", "customer-fullName", value, loc)
            structured.append(
                {
                    "field_id": "customer.name",
                    "item_id": None,
                    "value": value,
                    "source_refs": [ref],
                }
            )
        for tag, fid, pattern in (
            ("INN", "customer.inn", r"[0-9]{10}(?:[0-9]{2})?"),
            ("KPP", "customer.kpp", r"[0-9]{9}"),
        ):
            candidates = [
                (n, x)
                for n, x in cn
                # Only the explicit buyer identity element, not identifiers
                # of contacts or other entities nested inside the customer.
                if x.rsplit("/", 1)[0] == path and _local(n.tag).lower() == tag.lower()
            ]
            # Count duplicates including blank fields, then require one
            # scalar leaf. Mixed-content or duplicate identity is unresolved.
            if len(candidates) != 1:
                continue
            node, loc = candidates[0]
            value = (node.text or "").strip()
            if len(node) or not re.fullmatch(pattern, value):
                continue
            ref = add(fid, "customer-" + tag, value, loc)
            structured.append(
                {
                    "field_id": fid,
                    "item_id": None,
                    "value": value,
                    "source_refs": [ref],
                }
            )
    row = scoped({"/commonInfo/publishDTInEIS"})
    if row:
        try:
            value = p._utc(row[0])
            ref = add("procedure.published_at", "publishDTInEIS", value, row[1])
            structured.append(
                {
                    "field_id": "procedure.published_at",
                    "item_id": None,
                    "value": value,
                    "source_refs": [ref],
                }
            )
        except (ValueError, TypeError, ArithmeticError):
            pass
    return {"held_source_refs": held, "structured": structured}


def prepare_existing_eis_analysis(
    *,
    metadata,
    report,
    original_xml,
    catalog_raw,
    source_revision,
    observed_at_utc,
    validate_value,
    extra_held=None,
    structured=(),
    ai=(),
    historical=(),
    admitted_parent_ids=(),
    allow_unqualified=False,
):
    """Opt-in seam from the existing operator run's canonical result.

    Existing archived metadata is not proof of a current notice. The
    server caller must provide the exact held original and admitted current
    revision; this function never changes the legacy report or status.
    """
    from src.modules.tender_operator_agent_demo.operator_eis_archive_freshness import (
        needs_live_eis_revision_review,
    )

    p._require(
        type(metadata) is dict
        and type(report) is dict
        and metadata.get("procurement_source") == "zakupki_gov_ru_getdocs_ip"
    )
    if (
        needs_live_eis_revision_review(metadata)
        or report.get("notice_revision_requires_review") is True
    ):
        return {"state": "SOURCE_REVISION_REVIEW", "prefill": None}
    selected = metadata.get("notice_revision_selected")
    official = metadata.get("official_eis_procedure")
    proof = report.get("_verified_notice_facts")
    number = metadata.get("procurement_id")
    p._require(
        type(selected) is dict
        and type(official) is dict
        and type(proof) is dict
        and type(number) is str
        and selected.get("purchase_number") == number
        and selected.get("current_live_eis_verified") is True
        and official.get("status") == "ATTESTED_COMPETITIVE"
        and official.get("source_purchase_number") == number
        and type(selected.get("version")) is int
        and official.get("source_version") == selected["version"]
        and selected.get("file_id") == proof.get("file_id")
        and metadata.get("_verified_notice_facts") == proof
        and p._pin(official.get("archive_sha256"))
        == metadata.get("original_getdocs_archive_sha256")
    )
    files = metadata.get("files")
    p._require(
        type(files) is list and len(files) <= 10000 and type(original_xml) is bytes
    )
    match = [
        f for f in files if type(f) is dict and f.get("file_id") == proof["file_id"]
    ]
    p._require(
        len(match) == 1
        and match[0].get("extension") == ".xml"
        and match[0].get("size_bytes") == len(original_xml)
        and (match[0].get("display_name") or match[0].get("original_name"))
        == proof.get("document")
    )
    w = notice_witnesses(
        xml_bytes=original_xml,
        artifact_sha256=official["notice_xml_sha256"],
        source_revision=source_revision,
        observed_at_utc=observed_at_utc,
        expected_number=number,
        expected_version=selected["version"],
        report=report,
        allow_unqualified=allow_unqualified,
    )
    other = {} if extra_held is None else extra_held
    p._require(
        type(other) is dict
        and not (w["held_source_refs"].keys() & other.keys())
        and type(structured) in (list, tuple)
    )
    result = p.project(
        catalog_raw=catalog_raw,
        report=report,
        source_revision=source_revision,
        observed_at_utc=observed_at_utc,
        held_source_refs={**other, **w["held_source_refs"]},
        validate_value=validate_value,
        structured=[*w["structured"], *structured],
        ai=ai,
        historical=historical,
        admitted_parent_ids=admitted_parent_ids,
    )
    return {"state": "SOURCE_CANDIDATES_AWAIT_ADMISSION", "prefill": result}
