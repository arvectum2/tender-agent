"""Trusted exact chat-history adoption proof, never a workbook or API field.

A separately admitted maintenance importer verifies the immutable source
message manifest and actual complete database census before constructing it.
No provider, DB mutation or authorization is performed by this module.
"""

import json
import re
from dataclasses import dataclass

from src.modules.owner_manual_register.legacy_attach import (
    GUARDED_DEPENDENCIES,
    deal_preimage,
    digest,
)

CHAT_GUARDED_DEPENDENCIES = GUARDED_DEPENDENCIES | frozenset(
    {"public.decision_records.deal_id"}
)


@dataclass(frozen=True)
class ChatLegacyAttachProof:
    organization_id: str
    deal_id: str
    reported_procedure_number: str
    source_context_sha256: str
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
            and isinstance(self.deal_id, str)
            and bool(self.deal_id)
            and isinstance(self.reported_procedure_number, str)
            and bool(self.reported_procedure_number)
            and isinstance(self.idempotency_key, str)
            and bool(self.idempotency_key)
            and all(
                type(v) is str and re.fullmatch(r"[0-9a-f]{64}", v)
                for v in (
                    self.source_context_sha256,
                    self.original_create_sha256,
                    self.owner_facts_sha256,
                    self.canonical_deal_sha256,
                    self.dependency_census_sha256,
                    self.owner_confirmation_ref_sha256,
                )
            )
            and len(keys) == len(set(keys))
            and CHAT_GUARDED_DEPENDENCIES.issubset(keys)
            and all(
                type(k) is str
                and type(v) is int
                and v >= 0
                and (v == 0 or k in CHAT_GUARDED_DEPENDENCIES)
                for k, v in self.dependency_counts
            )
            and digest(dict(self.dependency_counts)) == self.dependency_census_sha256
        )


def verify_chat_attach(proof, *, org, deal, command):
    if type(proof) is not ChatLegacyAttachProof or not proof.valid():
        raise ValueError("exact reviewed chat attachment proof required")
    creation = command.create
    if (
        org != proof.organization_id
        or deal.deal_id != proof.deal_id
        or creation.attach_deal_id != proof.deal_id
        or deal_preimage(deal) != proof.canonical_deal_sha256
        or deal.is_deleted
        or creation.facts.legacy_origin is not None
        or not creation.facts.identity.manual_id
        or deal.procurement_number != proof.reported_procedure_number
        or creation.facts.reported_procedure_id != proof.reported_procedure_number
        or creation.title != deal.title
        or creation.customer_name != deal.customer_name
        or command.evidence_ref != proof.source_context_sha256
        or command.idempotency_key != proof.idempotency_key
        or digest(creation.facts.model_dump(mode="json")) != proof.owner_facts_sha256
    ):
        raise ValueError("exact chat source/deal preimage mismatch")


def canonical_chat_create(original, *, proof, deal):
    """Retain actual chat evidence ref; adapt only shared canonical title/buyer."""
    from src.modules.owner_manual_register.schemas import Command

    if (
        type(proof) is not ChatLegacyAttachProof
        or not proof.valid()
        or digest(original.model_dump(mode="json", exclude_unset=True))
        != proof.original_create_sha256
        or original.operation != "CREATE"
        or original.create.attach_deal_id is not None
        or original.evidence_ref != proof.source_context_sha256
        or original.create.facts.legacy_origin is not None
    ):
        raise ValueError("held chat command mismatch")
    data = original.model_dump(mode="json")
    data["create"].update(
        title=deal.title, customer_name=deal.customer_name, attach_deal_id=deal.deal_id
    )
    command = Command.model_validate_json(json.dumps(data))
    verify_chat_attach(proof, org=proof.organization_id, deal=deal, command=command)
    return command
