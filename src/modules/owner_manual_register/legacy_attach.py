"""One separately reviewed legacy attachment, never an owner API permission.

Custody, actual dependency census and maintenance quiescence are independently
verified before constructing this trusted server-side proof. No DB/network I/O.
"""

import hashlib
import json
import re
from dataclasses import dataclass

# Reviewed actual legacy module scope: generic deal, source refs, status/events,
# intake and source payload; DTR rows have their own owner-scope projection.
# Any newly discovered linked relation requires separate source review.
GUARDED_DEPENDENCIES = frozenset(
    {
        "public.daily_tender_run_items.deal_id",
        "public.deal_external_refs.deal_id",
        "public.deal_status_history.deal_id",
        "public.event_records.deal_id",
        "public.tender_intake_records.deal_id",
    }
)


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, ensure_ascii=True, separators=(",", ":")
        ).encode()
    ).hexdigest()


def deal_preimage(deal):
    return digest(
        {
            k: getattr(deal, k).isoformat()
            if k in ("created_at", "updated_at", "archived_at")
            and getattr(deal, k) is not None
            else getattr(deal, k)
            for k in (
                "deal_id",
                "title",
                "customer_name",
                "procurement_number",
                "procurement_channel",
                "initial_source_type",
                "direction_type",
                "domain_type",
                "current_status",
                "priority_bucket",
                "created_at",
                "updated_at",
                "archived_at",
                "is_deleted",
            )
        }
    )


@dataclass(frozen=True)
class LegacyAttachProof:
    organization_id: str
    deal_id: str
    source_snapshot_sha256: str
    source_sheet_key: str
    source_row: int
    original_create_sha256: str
    owner_facts_sha256: str
    idempotency_key: str
    canonical_deal_sha256: str
    dependency_census_sha256: str
    dependency_counts: tuple[tuple[str, int], ...]
    owner_confirmation_ref_sha256: str

    def valid(self):
        keys = [k for k, v in self.dependency_counts]
        return (
            self.organization_id == "arvectum"
            and bool(self.deal_id)
            and bool(self.source_sheet_key)
            and bool(self.idempotency_key)
            and type(self.source_row) is int
            and self.source_row > 0
            and all(
                type(v) is str and re.fullmatch(r"[0-9a-f]{64}", v)
                for v in (
                    self.source_snapshot_sha256,
                    self.original_create_sha256,
                    self.owner_facts_sha256,
                    self.canonical_deal_sha256,
                    self.dependency_census_sha256,
                    self.owner_confirmation_ref_sha256,
                )
            )
            and len(keys) == len(set(keys))
            and GUARDED_DEPENDENCIES.issubset(keys)
            and all(
                type(k) is str
                and type(v) is int
                and v >= 0
                and (v == 0 or k in GUARDED_DEPENDENCIES)
                for k, v in self.dependency_counts
            )
            and digest(dict(self.dependency_counts)) == self.dependency_census_sha256
        )


def verify_attach(proof, *, org, deal, command):
    """Canonical title/customer survive; only exact reviewed source is attached."""
    from src.modules.owner_manual_register.chat_legacy_attach import (
        ChatLegacyAttachProof,
        verify_chat_attach,
    )

    if type(proof) is ChatLegacyAttachProof:
        return verify_chat_attach(proof, org=org, deal=deal, command=command)
    if type(proof) is not LegacyAttachProof or not proof.valid():
        raise ValueError("exact reviewed legacy attachment proof required")
    creation = command.create
    origin = creation.facts.legacy_origin
    if (
        org != proof.organization_id
        or deal.deal_id != proof.deal_id
        or creation.attach_deal_id != proof.deal_id
        or deal_preimage(deal) != proof.canonical_deal_sha256
        or deal.is_deleted
        or origin is None
        or (origin.snapshot_sha256, origin.sheet_key, origin.row_number)
        != (proof.source_snapshot_sha256, proof.source_sheet_key, proof.source_row)
        or not deal.procurement_number
        or creation.facts.reported_procedure_id != deal.procurement_number
        or creation.facts.identity.native_id not in (None, deal.procurement_number)
        or creation.title != deal.title
        or creation.customer_name != deal.customer_name
        or command.evidence_ref != proof.original_create_sha256
        or command.idempotency_key != proof.idempotency_key
        or digest(creation.facts.model_dump(mode="json")) != proof.owner_facts_sha256
    ):
        raise ValueError("exact owner-attested existing deal/row preimage mismatch")


def canonical_create(original, *, proof, deal):
    """Adapt only canonical shared fields for the exact source command."""
    from src.modules.owner_manual_register.chat_legacy_attach import (
        ChatLegacyAttachProof,
        canonical_chat_create,
    )

    if type(proof) is ChatLegacyAttachProof:
        return canonical_chat_create(original, proof=proof, deal=deal)
    from src.modules.owner_manual_register.schemas import Command

    if (
        digest(original.model_dump(mode="json", exclude_unset=True))
        != proof.original_create_sha256
        or original.operation != "CREATE"
        or original.create.attach_deal_id is not None
    ):
        raise ValueError("held original command mismatch")
    data = original.model_dump(mode="json")
    data["create"].update(
        title=deal.title, customer_name=deal.customer_name, attach_deal_id=deal.deal_id
    )
    data["evidence_ref"] = proof.original_create_sha256
    command = Command.model_validate_json(json.dumps(data))
    verify_attach(proof, org=proof.organization_id, deal=deal, command=command)
    return command
