"""Read-only owner submission reconciliation for the existing typed ARC service.

This helper prepares and checks a one-record change, not an authentication
adapter, API endpoint, grant, or database writer. The caller must obtain both
readbacks via the authenticated owner ARC tools and separately verify that
the evidence is the owner explicitly reporting submission of that procedure.
"""

import re
from typing import Literal

from pydantic import ConfigDict, Field

from .chat_schemas import DealID, Digest, UpdateRequest
from .chat_service import SCHEMA, _json_bytes, _sha
from .schemas import Key, Revision, StrictModel, Text


class OwnerSubmissionAttestation(StrictModel):
    """Exact binding from already reviewed source; not proof by itself."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    organization_id: Key
    law: Literal["44", "223", "OTHER"]
    procedure_id: Key
    deal_id: DealID
    registry_revision: Revision = Field(ge=1)
    evidence_ref: Key
    evidence_sha256: Digest
    reason: Text


class ReconciliationHold(ValueError):
    """A plan or commit is uncertain. Refresh/read history; do not replay."""


def _data(envelope, operation, state):
    if (
        type(envelope) is not dict
        or envelope.get("schema") != SCHEMA
        or envelope.get("operation") != operation
        or envelope.get("state") != state
        or type(envelope.get("data")) is not dict
    ):
        raise ReconciliationHold("expected authenticated service response")
    return envelope["data"]


def _check_row(row, a):
    if type(row) is not dict or type(row.get("identity")) is not dict:
        raise ReconciliationHold("missing scope or record identity")
    identity = row["identity"]
    numbers = {
        x
        for x in (identity.get("native_id"), row.get("reported_procedure_id"))
        if type(x) is str
    }
    if (
        numbers != {a.procedure_id}
        or identity.get("lot_confirmed") is not False
        or identity.get("lot_id") is not None
        or row.get("reported_lot") is not None
        or row.get("deal_id") != a.deal_id
        or row.get("law") != a.law
        or row.get("archived") is not False
        or type(row.get("revision")) is not int
        or row["revision"] != a.registry_revision
        or row.get("source") != "OWNER_REPORTED"
        or type(row.get("submitted")) is not bool
    ):
        raise ReconciliationHold("identity, revision or source no longer matches")


def plan_owner_submission(search, readback, attestation, *, correlation_id):
    """Only a historical yes/no submission fact; never dates, prices or GO.

    Return the typed arguments for protected review, or None for an already
    recorded submission. A multi-lot/ambiguous hit and current owner conflict
    must remain human-reviewed. The canonical server stores/rechecks its own
    full recoverable preimage under the transaction lock before mutation.
    """
    if type(attestation) is not OwnerSubmissionAttestation:
        raise ReconciliationHold("typed exact owner attestation required")
    a = attestation
    found = _data(search, "tender_search", "READBACK_PASS")
    if (
        found.get("scope") != "OWNER_REGISTER_ONLY"
        or type(found.get("matched_count")) is not int
        or found["matched_count"] != 1
        or "next_after_deal_id" not in found
        or found["next_after_deal_id"] is not None
        or type(found.get("rows")) is not list
        or len(found["rows"]) != 1
    ):
        raise ReconciliationHold("exact complete unique procedure search required")
    summary = found["rows"][0]
    row = _data(readback, "tender_get", "READBACK_PASS").get("tender")
    _check_row(summary, a)
    _check_row(row, a)
    if row.get("organization_id") != a.organization_id:
        raise ReconciliationHold("different registered organization")
    if any(
        row.get(k) != summary.get(k)
        for k in (
            "identity",
            "submitted",
            "owner_decision",
            "owner_outcome",
            "offer_kopecks",
        )
    ):
        raise ReconciliationHold("search and exact readback disagree")
    if row["submitted"]:
        return None
    if (
        row.get("owner_decision") not in {"GO", "UNDECIDED"}
        or row.get("owner_outcome") != "PENDING"
        or row.get("handoffs") != []
        or any(
            k not in row or row[k] is not None
            for k in ("submitted_at_utc", "submitted_date")
        )
    ):
        raise ReconciliationHold("conflicting lifecycle or incomplete readback")
    proposal = {
        "correlation_id": correlation_id,
        "command": {
            "operation": "RECORD_SUBMITTED",
            "deal_id": a.deal_id,
            "expected_revision": a.registry_revision,
            "idempotency_key": "owner-submission:"
            + _sha([a.model_dump(mode="json"), _sha(row)]),
            "correction_reason": a.reason,
            "evidence_ref": a.evidence_ref,
            "submit": {},
        },
    }
    request = UpdateRequest.model_validate_json(_json_bytes(proposal))
    # exclude_unset preserves the intentionally empty submit object, avoiding
    # explicit nulls which could clear prior fields in a different command.
    return request.model_dump(mode="json", exclude_unset=True)


def verify_owner_submission(
    readback,
    draft,
    result,
    independent_readback,
    *,
    reviewed_request_sha256,
    reviewed_readback_sha256,
    readback_correlation_id,
):
    """Verify a receipt against independently held request and preimage pins.

    The caller saves both digests *before* approval and fixes a separate
    get correlation before invoking the independent authenticated read. The
    service response does not itself expose an authenticated request digest.
    """
    before = _data(readback, "tender_get", "READBACK_PASS").get("tender")
    after = _data(independent_readback, "tender_get", "READBACK_PASS").get("tender")
    committed = _data(result, "tender_update", "COMMITTED_READBACK_PASS")
    if type(before) is not dict or type(after) is not dict or type(draft) is not dict:
        raise ReconciliationHold("preimage or independent readback missing")
    if (
        type(reviewed_request_sha256) is not str
        or re.fullmatch(r"[0-9a-f]{64}", reviewed_request_sha256) is None
        or _sha(draft) != reviewed_request_sha256
        or type(reviewed_readback_sha256) is not str
        or re.fullmatch(r"[0-9a-f]{64}", reviewed_readback_sha256) is None
        or _sha(readback) != reviewed_readback_sha256
        or type(readback_correlation_id) is not str
        or re.fullmatch(r"[A-Za-z0-9:_-]{1,128}", readback_correlation_id) is None
        or independent_readback.get("correlation_id") != readback_correlation_id
        or len(
            {
                readback.get("correlation_id"),
                draft.get("correlation_id"),
                readback_correlation_id,
            }
        )
        != 3
        or type(readback.get("correlation_id")) is not str
        or re.fullmatch(r"[A-Za-z0-9:_-]{1,128}", readback["correlation_id"]) is None
    ):
        raise ReconciliationHold(
            "independently held request, preimage or readback binding mismatch"
        )
    command = UpdateRequest.model_validate_json(_json_bytes(draft)).command
    if (
        command.operation != "RECORD_SUBMITTED"
        or command.submit.model_fields_set
        or before.get("submitted") is not False
        or type(before.get("revision")) is not int
        or command.expected_revision != before.get("revision")
        or command.deal_id != before.get("deal_id")
        or result.get("correlation_id") != draft["correlation_id"]
    ):
        raise ReconciliationHold("commit does not refer to the approved operation")

    revision = command.expected_revision + 1
    backup = committed.get("preimage_backup")
    expected = {**before, "revision": revision, "submitted": True}
    if not (
        type(backup) is dict
        and backup.get("state") == "VERIFIED"
        and backup.get("registry_revision") == command.expected_revision
        and type(backup.get("receipt_id")) is str
        and 0 < len(backup["receipt_id"]) <= 128
        and type(backup.get("sha256")) is str
        and len(backup["sha256"]) == 64
        and all(ch in "0123456789abcdef" for ch in backup["sha256"])
        and committed.get("change_kind") == "REPLACE_EXISTING"
        and committed.get("stream") == "registry"
        and committed.get("deal_id") == command.deal_id
        and committed.get("committed_revision_is_current") is True
        and committed.get("before_revision") == command.expected_revision
        and committed.get("after_revision") == revision
        and committed.get("committed_revision") == revision
        and committed.get("current_revision") == revision
        and committed.get("changed_fields") == ["submitted"]
        and type(committed.get("event_ids")) is list
        and len(committed["event_ids"]) == 1
        and type(committed["event_ids"][0]) is str
        and bool(committed["event_ids"][0])
        and committed.get("event_pins") == [_sha(expected)]
        and committed.get("tender") == after == expected
    ):
        raise ReconciliationHold(
            "backup, audit event or current exact readback not confirmed"
        )
    return revision
