"""Same-transaction, explicit AWM draft consumer; no mounted API or activation."""

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime
from uuid import uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.modules.owner_manual_register.models import (
    OwnerContractHandoff,
    OwnerManualTenderEvent,
)
from src.modules.owner_manual_register.service import (
    CONTRACT_NS,
    RegisterConflict,
    _hash,
    _row,
    _typed_facts,
)


@dataclass(frozen=True)
class ContractWriterPrincipal:
    """Trusted internal domain principal supplied by authenticated configuration."""

    organization_id: str
    actor_id: str
    role: str


@dataclass(frozen=True)
class DraftReceipt:
    contract_id: str
    organization_id: str
    deal_id: str
    handoff_event_id: str
    owner_outcome_revision: int
    revision: int
    contract_state: str
    business_phase: str


DomainCreate = Callable[
    [Session, dict, ContractWriterPrincipal, datetime], DraftReceipt
]


def _expected(handoff):
    return (
        handoff.contract_id,
        handoff.organization_id,
        handoff.deal_id,
        handoff.handoff_event_id,
        handoff.owner_outcome_revision,
    )


def _verify_receipt(receipt, handoff):
    if (
        type(receipt) is not DraftReceipt
        or type(receipt.owner_outcome_revision) is not int
        or not all(
            type(getattr(receipt, field)) is str
            for field in (
                "contract_id",
                "organization_id",
                "deal_id",
                "handoff_event_id",
            )
        )
        or (
            receipt.contract_id,
            receipt.organization_id,
            receipt.deal_id,
            receipt.handoff_event_id,
            receipt.owner_outcome_revision,
        )
        != _expected(handoff)
    ):
        raise RegisterConflict("AWM acknowledgement identity mismatch")
    if (
        type(receipt.revision) is not int
        or receipt.revision < 1
        or (receipt.contract_state, receipt.business_phase) != ("DRAFT", "PREPARATION")
    ):
        raise RegisterConflict("only a confirmed preparation draft can acknowledge")
    return receipt


def _exact_intent(handoff, owner_event):
    result = owner_event.result
    expect = {
        "destination": "AWM_PREPARE",
        "service_kind": "WEB_MAINTENANCE",
        "outcome": "WON",
        "source": "OWNER_REPORTED",
        "organization_id": handoff.organization_id,
        "deal_id": handoff.deal_id,
        "handoff_event_id": handoff.handoff_event_id,
        "owner_outcome_revision": handoff.owner_outcome_revision,
        "contract_id": handoff.contract_id,
        "title": result["title"],
        "customer_name": result["customer_name"],
        "amount_kopecks": result["award_kopecks"],
        "currency": "RUB",
    }
    refs = [
        h
        for h in result["handoffs"]
        if h["handoff_event_id"] == handoff.handoff_event_id
    ]
    if (
        handoff.payload != expect
        or handoff.contract_id
        != str(
            uuid5(
                CONTRACT_NS,
                json.dumps(
                    [handoff.organization_id, handoff.deal_id],
                    ensure_ascii=True,
                    separators=(",", ":"),
                ),
            )
        )
        or owner_event.operation not in {"CREATE", "REQUEST_AWM_PREPARE"}
        or (
            owner_event.operation == "CREATE"
            and owner_event.request.get("create", {}).get("request_awm_prepare")
            is not True
        )
        or owner_event.request.get("operation") != owner_event.operation
        or owner_event.request_sha256
        != _hash({"actor": owner_event.actor_id, "request": owner_event.request})
        or result["source"] != "OWNER_REPORTED"
        or result["owner_outcome"] != "WON"
        or result["service_kind"] != "WEB_MAINTENANCE"
        or result["organization_id"] != handoff.organization_id
        or result["deal_id"] != handoff.deal_id
        or result["revision"] != handoff.owner_outcome_revision
        or len(refs) != 1
        or refs[0]
        != {
            "handoff_event_id": handoff.handoff_event_id,
            "contract_id": handoff.contract_id,
            "event_kind": "AWM_PREPARE",
            "state": "PENDING",
            "owner_outcome_revision": handoff.owner_outcome_revision,
        }
    ):
        raise RegisterConflict("handoff is not exact owner win evidence")
    return expect


def consume_prepare(
    session: Session,
    principal: ContractWriterPrincipal,
    handoff_event_id: str,
    domain_create: DomainCreate,
    *,
    clock: datetime,
) -> DraftReceipt:
    """Lock canonical scope, create/reuse AWM draft inside this DB transaction, ACK.
    No call for a revoked/review/correction or unknown intent. Exceptions roll
    back the savepoint; caller owns the outer transaction and its final commit.
    """
    if (
        type(principal) is not ContractWriterPrincipal
        or principal.organization_id != "arvectum"
        or principal.role != "awm_contract_writer"
        or not principal.actor_id
        or len(principal.actor_id) > 128
    ):
        raise PermissionError("authenticated contract-writer context required")
    if not session.in_transaction() or clock.utcoffset() is None:
        raise RegisterConflict("caller transaction and aware clock required")
    with session.begin_nested():
        initial = session.scalar(
            select(OwnerContractHandoff).where(
                OwnerContractHandoff.organization_id == principal.organization_id,
                OwnerContractHandoff.handoff_event_id == handoff_event_id,
            )
        )
        if initial is None:
            raise LookupError("handoff absent")
        row, deal = _row(session, principal.organization_id, initial.deal_id)
        handoff = session.scalar(
            select(OwnerContractHandoff)
            .where(
                OwnerContractHandoff.organization_id == row.organization_id,
                OwnerContractHandoff.deal_id == row.deal_id,
                OwnerContractHandoff.handoff_event_id == handoff_event_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if handoff is None or handoff.event_kind != "AWM_PREPARE":
            raise RegisterConflict("not a preparation intent")
        if handoff.state == "ACKNOWLEDGED":
            if handoff.ack_receipt is None:
                raise RegisterConflict("acknowledgement proof absent")
            return _verify_receipt(DraftReceipt(**handoff.ack_receipt), handoff)
        if (
            handoff.state != "PENDING"
            or handoff.ack_receipt is not None
            or row.archived_at is not None
        ):
            raise RegisterConflict("handoff unavailable for preparation")
        current = _typed_facts(row.facts)
        if (
            current.owner_outcome != "WON"
            or current.service_kind != "WEB_MAINTENANCE"
            or current.reported_contract_state is not None
            or (current.award_kopecks != handoff.payload["amount_kopecks"])
        ):
            raise RegisterConflict(
                "current owner outcome no longer matches pending intent"
            )
        owner_event = session.scalar(
            select(OwnerManualTenderEvent).where(
                OwnerManualTenderEvent.event_id == handoff.owner_event_id,
                OwnerManualTenderEvent.organization_id == row.organization_id,
                OwnerManualTenderEvent.deal_id == row.deal_id,
                OwnerManualTenderEvent.revision == handoff.owner_outcome_revision,
            )
        )
        if owner_event is None or row.revision < owner_event.revision:
            raise RegisterConflict("owner outcome event absent")
        payload = _exact_intent(handoff, owner_event)
        if (
            payload["title"] != deal.title
            or payload["customer_name"] != deal.customer_name
        ):
            raise RegisterConflict("pending draft seed differs from canonical deal")

        receipt = _verify_receipt(
            domain_create(session, payload, principal, clock), handoff
        )
        handoff.ack_receipt = asdict(receipt)
        handoff.state = "ACKNOWLEDGED"
        session.flush()
        return receipt


def psycopg_domain_adapter(awm_model, awm_repository):
    """Build from separately reviewed AWM source; no runtime import-path guessing."""

    def create(session, payload, principal, at):
        connection = session.connection()
        if (
            connection.dialect.name != "postgresql"
            or connection.dialect.driver != "psycopg"
        ):
            raise RegisterConflict("exact psycopg3 transaction required")
        driver = connection.connection.driver_connection
        from psycopg.pq import TransactionStatus

        if driver.info.transaction_status != TransactionStatus.INTRANS:
            raise RegisterConflict("outer database transaction is not active")
        intent = awm_model.WonIntent(**payload, company="arvectum")
        contract = awm_model.accept_won(
            awm_repository(driver),
            intent=intent,
            actor=principal.actor_id,
            reason="Owner-attested won tender preparation",
            key="ta-owner-won:" + intent.handoff_event_id,
            at=at,
        )
        return DraftReceipt(
            **{key: getattr(contract, key) for key in DraftReceipt.__dataclass_fields__}
        )

    return create
