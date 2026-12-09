"""Archived cancellation evidence only, never a current legal status assertion."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from src.modules.daily_tender_run.soap_discovery.soap_projection import (
    EP,
    NS44,
    Notice,
    ProjectionError,
    aware,
    digest,
    one,
    parse_xml,
    path,
    scan_documents,
    value,
)

PURCHASE = "epNotificationCancel"
APPLICATION = "epNoticeApplicationCancel"


@dataclass(frozen=True)
class CancellationEvent:
    law: str
    registry: str
    document_type: str
    document_number: str
    published_raw: str
    published_utc: datetime | None
    archive_sha256: str
    xml_sha256: str
    member: str
    application_number: str | None
    current_status: str = "UNKNOWN"


def project_event(
    raw: bytes, archive_sha256: str, member: str, document_type: str
) -> CancellationEvent:
    return project_event_tree(
        parse_xml(raw), digest(raw), archive_sha256, member, document_type
    )


def project_event_tree(root, xml_sha, archive_sha256, member, document_type):
    if document_type not in (PURCHASE, APPLICATION) or not re.fullmatch(
        r"[a-f0-9]{64}", archive_sha256
    ):
        raise ProjectionError("event_identity")
    if root.tag != f"{{{NS44}}}export" or len(root) != 1:
        raise ProjectionError("event_root")
    n = path(root, NS44, document_type)
    c = path(n, EP, "commonInfo")
    registry = value(c, EP, "purchaseNumber")
    doc = value(c, EP, "docNumber")
    published = value(c, EP, "docPublishDTInEIS")
    if (
        not registry
        or not re.fullmatch(r"[0-9]{19}", registry)
        or not doc
        or len(doc) > 128
        or not published
        or len(published) > 64
    ):
        raise ProjectionError("event_fields")
    application = None
    if document_type == APPLICATION:
        application = value(path(n, EP, "applicationInfo"), EP, "appNumber")
        if not application or not re.fullmatch(r"[0-9]{1,64}", application):
            raise ProjectionError("application_identity")
    else:
        # A purchase cancellation document must have cancellation-specific evidence,
        # and must not masquerade as an application event.
        if one(n, "applicationInfo", EP, optional=True) is not None:
            raise ProjectionError("event_scope_conflict")
        reason = path(n, EP, "cancelReasonInfo")
        if not len(reason):
            raise ProjectionError("missing_cancellation_reason")
    return CancellationEvent(
        "44fz",
        registry,
        document_type,
        doc,
        published,
        aware(published),
        archive_sha256,
        xml_sha,
        member,
        application,
    )


def scan_events(
    raw: bytes, expected_sha: str, document_type: str
) -> tuple[CancellationEvent, ...]:
    if document_type not in (PURCHASE, APPLICATION):
        raise ProjectionError("unsupported_event_type")
    return scan_documents(
        raw, expected_sha, lambda b, h, m: project_event(b, h, m, document_type)
    )


def review_required(
    notice: Notice, events: tuple[CancellationEvent, ...]
) -> tuple[str, ...]:
    """Archive warning only. Do not clear it using a newer notice or application event."""
    matching = {
        e.xml_sha256: e
        for e in events
        if e.law == notice.law
        and e.registry == notice.registry
        and e.document_type == PURCHASE
    }
    return tuple(sorted(matching))
