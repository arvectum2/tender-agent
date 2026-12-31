"""Bounded passive evidence batch from existing sealed SOAP queue.

No requests, mutations, profile screening, latest-edition collapse or live-status
claims. A whole batch is validated before exposing any observation to its caller.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from decimal import Decimal
from itertools import islice

from src.modules.daily_tender_run.soap_discovery.cancellation import CancellationEvent
from src.modules.daily_tender_run.soap_discovery.queue_runner import closed_day
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    ident,
    js,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import (
    Notice,
    ProjectionError,
    digest,
)
from src.shared.eis_notice_method import verified_44_notice_method

MAX_CELLS = 256
MAX_DOCUMENTS = 10_000
MAX_WIRE_BYTES = 64 * 1024 * 1024


def _wire_value(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


@dataclass(frozen=True)
class Observation:
    slice_id: str
    archive_region: str
    source_receipt_chain_sha256: str
    notice: Notice | CancellationEvent

    @property
    def wire(self):
        # Only FullQueue's validated Notice path calls this for archive
        # observations. Its namespace/type/law and source cell already agree.
        native = (
            verified_44_notice_method(self.notice.law, self.notice.document_type)
            if isinstance(self.notice, Notice)
            else None
        )
        declared = (
            self.notice.purchase_method
            if isinstance(self.notice, Notice) and self.notice.law == "223fz"
            else None
        )
        return {
            "source": "EIS_SOAP_ARCHIVE",
            "slice": self.slice_id,
            "archive_region": self.archive_region,
            # Archive selector is not proof of buyer/contract delivery region.
            "procurement_region": "UNKNOWN",
            "lot": "UNKNOWN",
            "purchase_method": native or declared or "UNKNOWN",
            "purchase_method_provenance": (
                "EIS_44FZ_VERIFIED_NOTICE_TYPE"
                if native
                else "EIS_223FZ_DECLARED_LABEL"
                if declared
                else "UNKNOWN"
            ),
            "source_receipt_chain_sha256": self.source_receipt_chain_sha256,
            "kind": "NOTICE"
            if isinstance(self.notice, Notice)
            else "CANCELLATION_EVENT",
            "payload": {k: _wire_value(v) for k, v in asdict(self.notice).items()},
        }


@dataclass(frozen=True)
class CellEvidence:
    slice_id: str
    law: str
    region: str
    document_type: str
    day: str
    state: str
    documents: int | None
    receipt_chain_sha256: str | None

    def wire(self):
        return asdict(self)


@dataclass(frozen=True)
class ObservationBatch:
    cells: tuple[CellEvidence, ...]
    observations: tuple[Observation, ...]
    observation_chain_sha256: str

    @property
    def manifest(self):
        verified = sum(c.state == "VERIFIED" for c in self.cells)
        return {
            "schema": "tender.eis-passive-observations/2",
            "state": "VERIFIED_SCOPE_ONLY"
            if verified == len(self.cells)
            else "INCOMPLETE_SCOPE",
            "market_complete": False,
            "current_market_status": "UNKNOWN",
            "planned_cells": len(self.cells),
            "verified_cells": verified,
            "documents": len(self.observations),
            "observation_chain_sha256": self.observation_chain_sha256,
            "cells": [c.wire() for c in self.cells],
        }

    @property
    def manifest_sha256(self):
        return digest(js(self.manifest))


def _cell(queue, k, now):
    # Do not admit incomplete, future, or still-open source cells.
    if k.day > closed_day(now):
        state, documents, chain = "NOT_DUE", None, None
    else:
        status = queue.status(k, now=now)
        state = status["status"]
        documents = status["documents"] if state == "VERIFIED" else None
        chain = status["receipt_chain_sha256"] if state == "VERIFIED" else None
        if state == "VERIFIED" and (
            status.get("rejected_members", 0) or status.get("partial_archives", 0)
        ):
            raise CollectionHold("passive_verified_cell_partial")
    return CellEvidence(
        ident(k),
        k.law,
        k.region,
        k.document_type,
        k.day.isoformat(),
        state,
        documents,
        chain,
    )


def _reject(_):
    raise CollectionHold("passive_member_rejected")


def _identity(row):
    if isinstance(row, Notice):
        return ("notice", row.law, row.registry, row.version)
    if isinstance(row, CancellationEvent):
        return ("event", row.law, row.registry, row.document_type, row.document_number)
    raise CollectionHold("passive_unknown_observation")


def read_admitted_eis_observations(queue, keys, *, now, max_documents=MAX_DOCUMENTS):
    """Return an atomic, bounded evidence batch, not an independent data store.

    Every admitted source location is retained (including byte-equal duplicate
    editions from distinct archives/cells). A conflicting same revision fails
    closed for the batch; old and new valid revisions are never collapsed.
    """
    from hashlib import sha256

    if (
        now.utcoffset() is None
        or type(max_documents) is not int
        or not 1 <= max_documents <= MAX_DOCUMENTS
    ):
        raise ValueError("passive_scope")
    keys = tuple(islice(keys, MAX_CELLS + 1))
    if not keys or len(keys) > MAX_CELLS or len({ident(k) for k in keys}) != len(keys):
        raise ValueError("passive_scope")
    keys = tuple(sorted(keys, key=ident))
    cells = tuple(_cell(queue, k, now) for k in keys)
    if sum(c.documents or 0 for c in cells) > max_documents:
        raise CollectionHold("passive_document_limit")
    seen = {}
    records = []
    size = 0
    chain = sha256()
    for k, cell in zip(keys, cells, strict=True):
        if cell.state != "VERIFIED":
            continue
        count = 0
        for row in queue.iter_documents(k, allow_partial=False, on_reject=_reject):
            if row.law != cell.law or row.document_type != cell.document_type:
                raise CollectionHold("passive_cell_identity")
            key = _identity(row)
            prior = seen.setdefault(key, row.xml_sha256)
            if prior != row.xml_sha256:
                raise ProjectionError("revision_conflict")
            record = Observation(
                cell.slice_id, cell.region, cell.receipt_chain_sha256, row
            )
            encoded = js(record.wire)
            size += len(encoded)
            count += 1
            if len(records) >= max_documents or size > MAX_WIRE_BYTES:
                raise CollectionHold("passive_document_limit")
            chain.update(encoded)
            records.append(record)
        if count != cell.documents:
            raise CollectionHold("passive_document_count")
    # FullQueue verifies blob and sealed receipt bindings at each read. The
    # second scope snapshot rejects changed source state/count/receipt identity.
    if cells != tuple(_cell(queue, k, now) for k in keys):
        raise CollectionHold("passive_scope_changed")
    return ObservationBatch(cells, tuple(records), chain.hexdigest())
