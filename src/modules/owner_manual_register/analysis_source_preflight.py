"""Private read-only diagnostics before a possible typed analysis append.

This is not a write authority, a prepared append registration, a history proof
or approval. A caller must independently acquire an exact registry/card
readback and qualified original archive. The canonical append service still
checks the complete server-side history and revisions under its own lock.
"""

from copy import deepcopy
from datetime import datetime

from .analysis_quality import _bound_rows
from .analysis_schemas import FactValue
from .analysis_service import _effective, _field_view, _normal_fact
from .append_policy import _semantic_assertion
from .append_schemas import AppendAnalysisRequest
from .archive_catalog_readiness import ArchiveControl, archive_catalog_readiness
from .chat_interpretation import _sha, prepare_interpretation

NOTICE_DATES = {"procedure.published_at", "procedure.deadline_at"}


def source_scoped_preflight(
    *, request, tender, snapshot, catalog, source_documents, archive, now
):
    if (
        type(request) is not AppendAnalysisRequest
        or request.interpretation is None
        or type(now) is not datetime
        or now.utcoffset() is None
        or type(archive) is not ArchiveControl
    ):
        raise ValueError("exact direct typed request and archive required")
    # Existing audit binding validates unique addresses, catalog and revisions.
    _bound_rows(tender, snapshot, catalog, request.deal_id, now)
    if (
        request.expected_registry_revision != tender["revision"]
        or request.expected_revision != snapshot["analysis_revision"]
        or tender.get("archived") is not False
        or tender.get("source") != "OWNER_REPORTED"
        or tender.get("law") != request.interpretation.law
    ):
        raise ValueError("stale or unsupported register snapshot")
    identity = tender["identity"]
    if (
        type(identity) is not dict
        or type(identity.get("manual_id")) is not str
        or not identity["manual_id"]
        or any(
            k not in identity or identity[k] is not None
            for k in ("native_id", "authority_id", "namespace", "lot_id")
        )
        or identity.get("lot_confirmed") is not False
        or "reported_lot" not in tender
        or tender["reported_lot"] is not None
        or "nmc_kopecks" not in tender
        or tender.get("reported_procedure_id") != request.interpretation.procedure_id
        or archive.procedure_id != request.interpretation.procedure_id
        or archive.xml_sha256 != request.interpretation.source_revision
        or {"44fz": "44", "223fz": "223"}.get(archive.law) != request.interpretation.law
    ):
        raise ValueError("source or procedure-only target scope mismatch")
    readiness = archive_catalog_readiness(archive, catalog=catalog, checked_at=now)
    prepared, _ = prepare_interpretation(
        interpretation=request.interpretation,
        catalog=catalog,
        source_documents=source_documents,
        organization_id=tender["organization_id"],
        deal_id=request.deal_id,
        actor_id="read-only-analysis-preflight-not-writer",
        now=now,
    )
    rows = {(r["field_id"], r["item_id"]): r for r in snapshot["fields"]}
    preimage_rows = []
    findings = []
    candidate_results = []
    if readiness["fields"]["economics.nmc"]["state"] == "LOT_SCOPE_NOT_SINGLE":
        findings.append("LOT_SPECIFIC_SOURCE_BINDING_REQUIRED")
    for fid in sorted(NOTICE_DATES | {"economics.nmc"}):
        if (fid, None) not in rows:
            findings.append("CARD_CORE_FIELD_NOT_RETURNED:" + fid)
    nmc = rows.get(("economics.nmc", None))
    if nmc is not None:
        v = nmc["effective"]["value"] if nmc["effective"]["state"] == "KNOWN" else None
        expected = tender.get("nmc_kopecks")
        if v != (
            {"minor": expected, "currency": "RUB"} if expected is not None else None
        ):
            findings.append("CANONICAL_NMC_READBACK_DISAGREEMENT")
    if readiness["fields"]["economics.nmc"]["value"] is not None and (
        nmc is not None
        and nmc["effective"]["state"] == "KNOWN"
        and nmc["effective"]["value"] != readiness["fields"]["economics.nmc"]["value"]
    ):
        findings.append("EXISTING_NMC_CONFLICT_WITH_ARCHIVE")
    for fid in sorted(NOTICE_DATES):
        existing = rows.get((fid, None))
        archive_field = readiness["fields"][fid]
        if (
            existing is not None
            and existing["effective"]["state"] == "KNOWN"
            and archive_field["state"] == "ARCHIVED_OBSERVED"
        ):
            value = _normal_fact(
                catalog.lookup(fid, None),
                FactValue.model_validate(
                    {"state": "KNOWN", "value": existing["effective"]["value"]}
                ),
            ).value
            if existing["effective"].get("source_revision") not in (
                None,
                archive.xml_sha256,
            ):
                findings.append("EXISTING_DATE_DIFFERENT_SOURCE_REVISION:" + fid)
            elif value != archive_field["value"]:
                findings.append("EXISTING_DATE_CONFLICT_WITH_ARCHIVE:" + fid)

    interpretation = request.interpretation
    for incoming, candidate in zip(
        prepared["extraction_candidates"], interpretation.candidates, strict=True
    ):
        fid, item = incoming["field_id"], incoming["item_id"]
        spec = catalog.lookup(fid, item)
        row = rows.get((fid, item))
        assertion = incoming["assertions"][0]
        preimage_rows.append(
            {"field_id": fid, "item_id": item, "readback": deepcopy(row)}
        )
        reasons = []
        if fid in NOTICE_DATES:
            expected = readiness["fields"][fid]
            if expected["state"] != "ARCHIVED_OBSERVED":
                reasons.append(expected["state"])
            else:
                fact = _semantic_assertion(spec, assertion)[3]
                if fact != {"state": "KNOWN", "value": expected["value"]}:
                    reasons.append("CANDIDATE_DATE_DISAGREES_WITH_ARCHIVE")
                expected_refs = {
                    ("notice-xml", e["locator"], e["text_sha256"])
                    for e in expected["source_excerpts"]
                }
                cited = candidate.evidence or [
                    interpretation.evidence_table[k] for k in candidate.evidence_ids
                ]
                cited_refs = {(r.document_id, r.locator, r.text_sha256) for r in cited}
                expected_locators = {e["locator"] for e in expected["source_excerpts"]}
                qualified_locators = {
                    e["locator"]
                    for e in assertion["evidence_refs"]
                    if e["kind"] == "SOURCE_RECORD"
                    and e["artifact_sha256"] == archive.xml_sha256
                    and e["source_revision"] == archive.xml_sha256
                }
                if (
                    not expected_refs <= cited_refs
                    or not expected_locators <= qualified_locators
                ):
                    reasons.append("EXACT_NOTICE_DATE_WITNESS_REQUIRED")

        if row is None:
            if spec.group is None:
                reasons.append("SCALAR_NOT_RETURNED")
            state = "REPEATED_ADDRESS_NOT_IN_READBACK"
        elif "owner_override" not in row:
            state = "MALFORMED_TARGET_READBACK"
            reasons.append(state)
        elif row["updated_revision"] == 0:
            base = _field_view(spec)
            if any(row.get(k) != v for k, v in base.items()):
                state = "MALFORMED_TARGET_READBACK"
                reasons.append(state)
            else:
                state = "UNSTORED_IN_READBACK"
        elif row["effective"] != _effective(
            spec, row["extracted"], row["owner_override"]
        ):
            state = "MALFORMED_TARGET_READBACK"
            reasons.append(state)
        elif (
            row["owner_override"] is None
            and len(row["extracted"]) == 1
            and row["effective"]["state"] == assertion["state"]
            and _semantic_assertion(spec, row["extracted"][0])
            == _semantic_assertion(spec, assertion)
        ):
            state = "SEMANTICALLY_IDENTICAL_IN_READBACK"
        else:
            state = "STORED_OCCURRENCE_REQUIRES_PROTECTED_REVIEW"
            reasons.append(state)
        candidate_results.append(
            {
                "field_id": fid,
                "item_id": item,
                "state": state,
                "holds": reasons,
                "qualified_source_ref_count": len(assertion["evidence_refs"]),
                "interpretation_verification": "UNVERIFIED",
            }
        )
    preimage = {
        "deal_id": request.deal_id,
        "registry_revision": request.expected_registry_revision,
        "analysis_revision": request.expected_revision,
        "catalog_sha256": catalog.sha256,
        "source_revision": archive.xml_sha256,
        "fields": preimage_rows,
    }
    return {
        "schema": "ta.analysis-source-preflight/1",
        "scope": "READ_ONLY_SNAPSHOT_DIAGNOSTIC_NOT_AUTHORITY",
        "state": "HOLD"
        if findings or any(r["holds"] for r in candidate_results)
        else "READBACK_CANDIDATE_ONLY",
        "request_sha256": _sha(request.model_dump(mode="json")),
        "preimage_sha256": _sha(preimage),
        "preimage": preimage,
        "candidates": candidate_results,
        "card_archive_findings": findings,
        "complete_server_history_verified": False,
        "semantic_analysis_verified": False,
        "write_authorized": False,
        "mutation_performed": False,
    }
