"""Source-only exact public EIS singleton resolver. No grant issuance or transport.

Only the separately accepted server configuration may supply these pins.
The receipt is an authority reference, not a tender record or a signature.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.modules.daily_tender_run.soap_discovery.soap_projection import (
    COMPETITIVE44,
    NS44,
    parse_xml,
    project_tree,
)
from src.modules.owner_manual_register.chat_schemas import SourceDocumentsRequest
from src.modules.owner_manual_register.chat_source import (
    HeldCaseDocuments,
    HeldCasePins,
    _decode,
    _private_root,
    _read_pinned,
)
from src.modules.saas_foundation.service import TenantPrincipal
from src.tender_research.admitted_catalog_service import AdmittedCatalogScope
from src.tender_research.catalog_query import CatalogQuery, CatalogRow
from src.tender_research.models import ProcurementTender
from src.tender_research.repository import TenderRepository

SCHEMA = "ta.eis-public-singleton-admission/1"
RECEIPT_FILE = "EIS-PILOT-ADMISSION.private.json"
MAX_RECEIPT = 16384
SHA = re.compile(r"[0-9a-f]{64}")
FIELDS = {
    "schema",
    "state",
    "purpose",
    "tenant_id",
    "customer_id",
    "member_id",
    "approved_at",
    "expires_at",
    "owner_decision_sha256",
    "independent_review_sha256",
    "source_admission_sha256",
    "procedure_id",
    "notice_version",
    "notice_sha256",
    "inventory_sha256",
    "binary_sha256",
    "extract_sha256",
    "canonical_uuid",
    "canonical_content_sha256",
    "canonical_projection_sha256",
}


def _require(condition):
    if not condition:
        raise ValueError("EIS pilot admission not established")


def _pin(value):
    _require(type(value) is str and SHA.fullmatch(value) is not None)
    return value


def _stamp(value):
    _require(type(value) is str and len(value) <= 40)
    t = datetime.fromisoformat(value)
    _require(t.utcoffset() is not None)
    return t.astimezone(UTC)


def projection_sha256(row: CatalogRow) -> str:
    """Pin exactly the metadata projection admitted by the independent reviewer."""
    return hashlib.sha256(
        json.dumps(
            row.model_dump(mode="json"),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode()
    ).hexdigest()


def verify_held_notice(pins, receipt, now):
    """Reuse exact archived original and official namespace proof."""
    number = receipt["procedure_id"]
    version = receipt["notice_version"]
    _require(
        (
            receipt["inventory_sha256"],
            receipt["binary_sha256"],
            receipt["extract_sha256"],
        )
        == (
            pins.held_case.inventory_sha256,
            pins.held_case.binary_sha256,
            pins.held_case.extract_sha256,
        )
    )
    # The existing reader verifies exact archived inventory and original bytes.
    evidence = HeldCaseDocuments(pins.held_case).read(
        SourceDocumentsRequest(
            correlation_id="internal-pilot-admission",
            law="44",
            procedure_id=number,
            source_revision=receipt["notice_sha256"],
        ),
        now,
    )
    _require(
        evidence.get("source_state") == "ARCHIVED_ORIGINALS_OBSERVED"
        and evidence.get("procedure_id") == number
        and evidence.get("law") == "44"
        and evidence.get("notice_version") == version
        and evidence.get("source_revision") == receipt["notice_sha256"]
        and evidence.get("current_live_status_verified") is False
        and evidence.get("notice_original") is not None
        and evidence["notice_original"].get("original_sha256")
        == receipt["notice_sha256"]
    )
    # Reuse the exact official 44-FZ XML parser; no invented archive identity.
    # Empty archive hash means this is a held individual notice, not a ZIP proof.
    raw = _read_pinned(
        _private_root(pins.held_case.root),
        "official-notice.xml",
        receipt["notice_sha256"],
        4 * 1024 * 1024,
    )
    tree = parse_xml(raw)
    _require(len(tree) == 1)
    tag = tree[0].tag
    kinds = [k for k in COMPETITIVE44 if tag == f"{{{NS44}}}{k}"]
    _require(len(kinds) == 1)
    notice = project_tree(
        tree, receipt["notice_sha256"], "44fz", "", "official-notice.xml", kinds[0]
    )
    _require((notice.registry, notice.version) == (number, version))
    return notice


@dataclass(frozen=True)
class EisPilotPins:
    grant_root: Path
    receipt_sha256: str
    held_case: HeldCasePins


class EisPublicSingletonResolver:
    """One deployment-pinned grant, current source/revision and existing row only."""

    def __init__(self, pins: EisPilotPins, *, clock=lambda: datetime.now(UTC)):
        _require(type(pins) is EisPilotPins and type(pins.held_case) is HeldCasePins)
        _pin(pins.receipt_sha256)
        self.pins = pins
        self.clock = clock

    def resolve(
        self, session: Session, principal: TenantPrincipal
    ) -> AdmittedCatalogScope | None:
        pins = self.pins
        root = _private_root(pins.grant_root)
        receipt_bytes = _read_pinned(
            root, RECEIPT_FILE, pins.receipt_sha256, MAX_RECEIPT
        )
        receipt = _decode(receipt_bytes)
        _require(type(receipt) is dict and set(receipt) == FIELDS)
        _require(
            receipt["schema"] == SCHEMA
            and receipt["state"] == "ADMITTED"
            and receipt["purpose"] == "PUBLIC_EIS_ARCHIVED_METADATA_ONLY"
        )
        # No role or identity is guessed from the source or an owner Deal.
        if (receipt["tenant_id"], receipt["customer_id"], receipt["member_id"]) != (
            principal.tenant_id,
            principal.customer_id,
            principal.member_id,
        ):
            return None
        now = self.clock()
        _require(type(now) is datetime and now.utcoffset() is not None)
        _require(_stamp(receipt["approved_at"]) <= now < _stamp(receipt["expires_at"]))
        for k in FIELDS:
            if k.endswith("_sha256"):
                _pin(receipt[k])
        number = receipt["procedure_id"]
        version = receipt["notice_version"]
        uid = receipt["canonical_uuid"]
        _require(type(number) is str and re.fullmatch(r"[0-9]{19}", number) is not None)
        _require(type(version) is int and 1 <= version <= 999999)
        _require(type(uid) is str and str(UUID(uid)) == uid)
        notice = verify_held_notice(pins, receipt, now)
        # No source-wide SELECT, raw_payload, Deal lookup or freshly generated UUID.
        t = ProcurementTender
        with session.no_autoflush:
            binding = session.execute(
                select(t.id, t.content_hash).where(
                    t.id == uid,
                    t.source == "eis",
                    t.external_id == number,
                    t.registry_number == number,
                )
            ).one_or_none()
            _require(
                binding is not None
                and binding.content_hash == receipt["canonical_content_sha256"]
            )
            p = TenderRepository(session).search_admitted_tenders(
                (uid,), CatalogQuery()
            )
        _require(p.read_count == p.matched_count == len(p.rows) == 1)
        row = p.rows[0]
        _require(
            row.id == uid
            and row.law == "44fz"
            and row.source == "eis"
            and row.external_id == row.registry_number == number
            and projection_sha256(row) == receipt["canonical_projection_sha256"]
        )
        # Known comparable original values cannot contradict the admitted metadata.
        _require(row.title == notice.title)
        if row.price is not None:
            _require(row.currency == "RUB" and notice.price_rub == row.price)
        if row.deadline is not None:
            _require(notice.deadline_utc == row.deadline)
        if row.buyer is not None:
            _require(notice.buyer == row.buyer)
        _require(
            _read_pinned(root, RECEIPT_FILE, pins.receipt_sha256, MAX_RECEIPT)
            == receipt_bytes
            and _stamp(receipt["approved_at"])
            <= self.clock()
            < _stamp(receipt["expires_at"])
        )
        return AdmittedCatalogScope(principal, (uid,), pins.receipt_sha256, (row,))
