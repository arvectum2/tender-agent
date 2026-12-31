"""Server-only exact archived EIS metadata intake; no route or grant writer."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.modules.owner_manual_register.chat_source import (
    HeldCasePins,
    _decode,
    _private_root,
    _read_pinned,
)
from src.modules.saas_foundation.service import (
    legal_required,
    recheck_tenant_principal,
    require_tenant,
    role_required,
)
from src.tender_research.catalog_query import CatalogQuery
from src.tender_research.dedupe import content_hash
from src.tender_research.eis_pilot_admission import (
    FIELDS as PILOT_FIELDS,
)
from src.tender_research.eis_pilot_admission import (
    MAX_RECEIPT,
    _pin,
    _require,
    _stamp,
    projection_sha256,
    verify_held_notice,
)
from src.tender_research.repository import TenderRepository

SCHEMA = "ta.eis-archived-singleton-intake/1"
RECEIPT_FILE = "EIS-SINGLETON-INTAKE.private.json"
PRIOR_CREATE_FILE = "EIS-SINGLETON-CREATE-AUTHORITY.private.json"
FIELDS = PILOT_FIELDS - {
    "canonical_uuid",
    "canonical_content_sha256",
    "canonical_projection_sha256",
} | {"operation", "prior_create_grant_sha256"}
STATUS = "archived_original_only_no_live_status"


@dataclass(frozen=True)
class EisIntakePins:
    grant_root: Path
    receipt_sha256: str
    held_case: HeldCasePins


@dataclass(frozen=True)
class IntakeResult:
    state: str
    canonical_uuid: str | None = None
    canonical_content_sha256: str | None = None
    canonical_projection_sha256: str | None = None


def _read_authority(pins, principal, operation, clock):
    _require(type(pins) is EisIntakePins and type(pins.held_case) is HeldCasePins)
    root = _private_root(pins.grant_root)
    raw = _read_pinned(root, RECEIPT_FILE, pins.receipt_sha256, MAX_RECEIPT)
    receipt = _decode(raw)
    _require(type(receipt) is dict and set(receipt) == FIELDS)
    _require(
        receipt["schema"] == SCHEMA
        and receipt["state"] == "ADMITTED"
        and receipt["purpose"] == "PUBLIC_EIS_ARCHIVED_METADATA_ONLY"
        and receipt["operation"] == operation
    )
    if (receipt["tenant_id"], receipt["customer_id"], receipt["member_id"]) != (
        principal.tenant_id,
        principal.customer_id,
        principal.member_id,
    ):
        raise HTTPException(403, "Source scope denied")
    now = clock()
    _require(type(now) is datetime and now.utcoffset() is not None)
    _require(_stamp(receipt["approved_at"]) <= now < _stamp(receipt["expires_at"]))
    for key in FIELDS:
        if key.endswith("_sha256") and key != "prior_create_grant_sha256":
            _pin(receipt[key])
    _require(
        type(receipt["procedure_id"]) is str
        and re.fullmatch(r"[0-9]{19}", receipt["procedure_id"]) is not None
    )
    _require(
        type(receipt["notice_version"]) is int
        and 1 <= receipt["notice_version"] <= 999999
    )
    prior_pin = receipt["prior_create_grant_sha256"]
    if operation == "CREATE_ONCE":
        _require(prior_pin is None)
        provenance = (
            pins.receipt_sha256,
            receipt["owner_decision_sha256"],
            receipt["independent_review_sha256"],
        )
    elif prior_pin is None:
        provenance = None
    else:
        _pin(prior_pin)
        previous = _decode(
            _read_pinned(root, PRIOR_CREATE_FILE, prior_pin, MAX_RECEIPT)
        )
        _require(type(previous) is dict and set(previous) == FIELDS)
        # The current separately approved LOOKUP pin explicitly selects the
        # prior CREATE authority bytes, never a digest picked from the row.
        scope = FIELDS - {
            "operation",
            "prior_create_grant_sha256",
            "approved_at",
            "expires_at",
            "owner_decision_sha256",
            "independent_review_sha256",
        }
        _require(
            all(
                type(previous[k]) is type(receipt[k]) and previous[k] == receipt[k]
                for k in scope
            )
            and previous["operation"] == "CREATE_ONCE"
            and previous["prior_create_grant_sha256"] is None
            and _stamp(previous["approved_at"]) < _stamp(previous["expires_at"])
            and _stamp(previous["approved_at"]) <= _stamp(receipt["approved_at"])
        )
        provenance = (
            prior_pin,
            _pin(previous["owner_decision_sha256"]),
            _pin(previous["independent_review_sha256"]),
        )
    notice = verify_held_notice(pins, receipt, now)
    _require(
        _read_pinned(root, RECEIPT_FILE, pins.receipt_sha256, MAX_RECEIPT) == raw
        and _stamp(receipt["approved_at"]) <= clock() < _stamp(receipt["expires_at"])
    )
    return raw, receipt, notice, provenance


def _observation_fields(notice, receipt, grant_sha256):
    price = None if notice.price_rub is None else float(notice.price_rub)
    _require(price is None or Decimal(str(price)) == notice.price_rub)
    return {
        "source": "eis",
        "external_id": notice.registry,
        "registry_number": notice.registry,
        "law_type": "44fz",
        "title": notice.title,
        "customer_name": notice.buyer,
        "nmck_amount": price,
        "currency": "RUB" if price is not None else None,
        "publication_date": notice.published_utc,
        "application_deadline": notice.deadline_utc,
        "status": STATUS,
        "content_hash": content_hash(
            notice.title + (notice.buyer or "") + notice.registry
        ),
        "raw_payload": {
            "archived_notice_xml_sha256": receipt["notice_sha256"],
            "archived_notice_version": notice.version,
            "source_admission_sha256": receipt["source_admission_sha256"],
            "owner_decision_sha256": receipt["owner_decision_sha256"],
            "independent_review_sha256": receipt["independent_review_sha256"],
            "intake_grant_sha256": grant_sha256,
            "current_live_status_verified": False,
        },
    }


def _checked_existing(repo, fields, receipt, provenance):
    rows = repo.lookup_eis_observation_identity(fields["registry_number"])
    if not rows:
        return IntakeResult("MISSING")
    if len(rows) != 1:
        return IntakeResult("CONFLICT")
    r = rows[0]
    if (r.source, r.external_id, r.registry_number, r.law_type) != (
        "eis",
        fields["registry_number"],
        fields["registry_number"],
        "44fz",
    ):
        return IntakeResult("CONFLICT")
    page = repo.search_admitted_tenders((r.id,), CatalogQuery())
    _require(page.read_count == page.matched_count == len(page.rows) == 1)
    row = page.rows[0]
    if (
        r.publication_date != fields["publication_date"]
        or row.title != fields["title"]
        or row.buyer != fields["customer_name"]
        or (
            row.price
            != (
                None
                if fields["nmck_amount"] is None
                else Decimal(str(fields["nmck_amount"]))
            )
            or row.deadline != fields["application_deadline"]
            or row.currency != fields["currency"]
        )
    ):
        return IntakeResult("CONFLICT")
    if (
        r.content_hash != fields["content_hash"]
        or r.status != STATUS
        or r.notice_sha != receipt["notice_sha256"]
        or r.version_type_exact is not True
        or type(r.notice_version) is not int
        or r.notice_version != receipt["notice_version"]
        or r.admission_sha != receipt["source_admission_sha256"]
        or r.archived_flag_exact is not True
        or provenance is None
        or (r.grant_sha, r.owner_sha, r.review_sha) != provenance
    ):
        return IntakeResult("EXISTING_UNVERIFIED", r.id)
    if any(x is not None for x in (row.region, row.buyer_inn, row.purchase_method)):
        return IntakeResult("CONFLICT")
    return IntakeResult("EXACT_EXISTING", r.id, r.content_hash, projection_sha256(row))


def observe_archived_eis_singleton(
    session: Session,
    bearer_token: str | None,
    pins: EisIntakePins,
    *,
    create_once: bool = False,
    clock=lambda: datetime.now(UTC),
) -> IntakeResult:
    """Fresh transaction; no caller-supplied row/identity/metadata.

    Genuine owner/IA/source authority references must be verified before
    approving server pins. This helper never creates grants or exposes route.
    """
    if (
        type(create_once) is not bool
        or session.in_transaction()
        or session.new
        or session.dirty
        or session.deleted
    ):
        raise HTTPException(409, "Fresh clean transaction required")
    operation = "CREATE_ONCE" if create_once else "LOOKUP"
    try:
        with session.begin(), session.no_autoflush:
            principal = require_tenant(session, bearer_token)
            role_required(principal, "owner")
            legal_required(session, principal)
            raw, receipt, notice, provenance = _read_authority(
                pins, principal, operation, clock
            )
            fields = _observation_fields(notice, receipt, pins.receipt_sha256)
            repo = TenderRepository(session)
            before = _checked_existing(repo, fields, receipt, provenance)
            recheck_tenant_principal(session, principal)
            legal_required(session, principal)
            later, _, _, later_provenance = _read_authority(
                pins, principal, operation, clock
            )
            _require(
                later == raw
                and later_provenance == provenance
                and _checked_existing(repo, fields, receipt, provenance) == before
            )
            if not create_once or before.state != "MISSING":
                return before
            # One ORM INSERT; existing unique constraint is the final arbiter.
            repo.create_eis_observation_once(fields)
            after = _checked_existing(repo, fields, receipt, provenance)
            _require(after.state == "EXACT_EXISTING")
            recheck_tenant_principal(session, principal)
            legal_required(session, principal)
            later, _, _, later_provenance = _read_authority(
                pins, principal, operation, clock
            )
            _require(
                later == raw
                and later_provenance == provenance
                and _checked_existing(repo, fields, receipt, provenance) == after
            )
            return IntakeResult(
                "CREATED",
                after.canonical_uuid,
                after.canonical_content_sha256,
                after.canonical_projection_sha256,
            )
    except HTTPException:
        raise
    except IntegrityError:
        raise HTTPException(
            409, "Canonical identity changed; recheck separately"
        ) from None
    except Exception:  # noqa: BLE001 - redact source/authority details
        raise HTTPException(503, "Archived EIS intake not established") from None
