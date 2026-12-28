"""Convert an explicitly approved chat interpretation into unverified assertions.

The caller cannot assign origin, verification, identity, actor, source grants
or raw paths. Each source line is matched against a separately admitted held
original. The model's interpretation remains unverified and owner-overridable.
"""

import hashlib
import json
from datetime import UTC

from .analysis_schemas import Assertion, EvidenceRef
from .analysis_service import ExtractionPrincipal


def _sha(value):
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()


def _key(ref):
    return ref.document_id, ref.locator, ref.text_sha256


def prepare_interpretation(
    *,
    interpretation,
    catalog,
    source_documents,
    organization_id,
    deal_id,
    actor_id,
    now,
):
    if source_documents is None:
        raise PermissionError("admitted original evidence resolver missing")
    if now.utcoffset() is None:
        raise ValueError("server observation clock must be aware")
    index = source_documents.qualify_lines(
        interpretation.law,
        interpretation.procedure_id,
        interpretation.source_revision,
        now,
    )
    if type(index) is not dict or not index:
        raise PermissionError("exact source line qualification missing")
    seen = set()
    rows = []
    for c in interpretation.candidates:
        spec = catalog.fields.get(c.field_id)
        if spec is None:
            raise ValueError("unknown catalogue field")
        if (
            spec.canonical_projection is not None
            or spec.read_only_origin == "SOURCE_OBSERVATION"
        ):
            raise PermissionError(
                "chat inference cannot write canonical or verified source projection"
            )
        spec.validate(c.fact)
        refs = c.evidence or [interpretation.evidence_table[k] for k in c.evidence_ids]
        occurrence = c.occurrence_ref or (
            interpretation.evidence_table[c.occurrence_evidence_id]
            if c.occurrence_evidence_id is not None
            else None
        )
        item = None
        if spec.group is not None:
            if occurrence is None:
                raise ValueError(
                    "repeat field requires an exact source occurrence anchor"
                )
            item = "src:" + _sha(
                [
                    interpretation.source_revision,
                    spec.group,
                    *_key(occurrence),
                    c.occurrence_index,
                ]
            )
        elif occurrence is not None:
            raise ValueError("scalar cannot have repeated occurrence anchor")
        target = (c.field_id, item)
        if target in seen:
            raise ValueError("duplicate interpretation field occurrence")
        seen.add(target)
        evidence = []
        ref_keys = set()
        for ref in refs:
            key = _key(ref)
            if key in ref_keys:
                raise ValueError("duplicate source lines")
            ref_keys.add(key)
            admitted = index.get(key)
            if (
                type(admitted) is not dict
                or admitted.get("source_revision") != interpretation.source_revision
            ):
                raise PermissionError("source line/hash not admitted for exact notice")
            evidence.append(
                EvidenceRef.model_validate(
                    {
                        **admitted,
                        "ref_id": "line:"
                        + _sha([interpretation.source_revision, *key]),
                    }
                ).model_dump(mode="json")
            )
        assertion = Assertion.model_validate(
            {
                "assertion_id": "chat:"
                + _sha(
                    [
                        organization_id,
                        deal_id,
                        *target,
                        interpretation.source_revision,
                        c.fact.model_dump(mode="json"),
                        [e["ref_id"] for e in evidence],
                        c.note,
                    ]
                ),
                "origin": "INFERRED",
                "verification": "UNVERIFIED",
                "state": c.fact.state,
                "value": c.fact.value,
                "source_revision": interpretation.source_revision,
                "observed_at_utc": now.astimezone(UTC)
                .isoformat()
                .replace("+00:00", "Z"),
                "evidence_refs": evidence,
                "note": c.note,
            }
        )
        rows.append(
            {
                "field_id": c.field_id,
                "item_id": item,
                "assertions": [assertion.model_dump(mode="json")],
            }
        )
    prepared = {
        "catalog_sha256": catalog.sha256,
        "catalog_version": catalog.version,
        "source_revision": interpretation.source_revision,
        "extraction_candidates": rows,
    }
    # This narrowly qualified server actor carries no verified declaration or
    # source supersession grant. The existing extraction reducer enforces it.
    principal = ExtractionPrincipal(
        organization_id, "chat-inference:" + _sha(actor_id)[:24]
    )
    return prepared, principal
