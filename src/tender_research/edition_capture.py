"""Disabled-by-default candidate for the existing prepared DOCX acquisition.

Preparing or consuming a capture never fetches anything; the already authorized
transport may call its one-shot receipt sink after verifying a successful direct
response. Caller must separately hold and admit both resulting evidence pins.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

from src.tender_research.edition_links import (
    HeldEditionReceipt,
    edition_inventory,
    qualify_reuse,
    sha,
)


@dataclass(frozen=True, slots=True)
class PreparedEditionCapture:
    registry: str
    page_url: str
    page_bytes: bytes
    page_sha256: str
    edition_key: str
    manifest_sha256: str
    uid: str
    request_url: str
    maximum_original_bytes: int
    result: HeldEditionReceipt | None = None

    def observe_verified_direct(self, *, final_url: str, content: bytes, observed_at: datetime):
        if (self.result is not None or final_url != self.request_url
                or type(content) is not bytes or not 0 < len(content) <= self.maximum_original_bytes
                or type(observed_at) is not datetime or observed_at.utcoffset() is None):
            raise ValueError("unbound or repeated edition capture")
        receipt = {
            "schema": "ta.eis-attachment-observation/1", "registry": self.registry,
            "source_page_sha256": self.page_sha256, "edition_key": self.edition_key,
            "manifest_sha256": self.manifest_sha256, "uid": self.uid, "final_url": final_url,
            "status": 200, "sha256": sha(content), "size": len(content),
            "observed_at": observed_at.isoformat(), "direct_no_redirect": True,
        }
        raw = json.dumps(receipt, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
        evidence = HeldEditionReceipt(self.registry, self.page_url, self.page_bytes,
                                      self.page_sha256, raw, sha(raw), content)
        qualify_reuse(evidence=evidence, tender_id="unpersisted",
                      maximum_original_bytes=self.maximum_original_bytes)
        object.__setattr__(self, "result", evidence)


def prepare_capture(tender, detail, doc, *, held_page_sha256: str,
                    maximum_original_bytes: int, enabled: bool = False) -> PreparedEditionCapture | None:
    """Create an optional source-bound receiver for one existing download.

    Default does not inspect source/DB state. Enabling is an internal reviewed
    caller decision; no command line or public transport selector exposes it.
    """
    if enabled is not True:
        return None
    if (tender.source != "eis" or tender.law_type != "44fz"
            or detail.registry_number != tender.registry_number or detail.law_type != "44fz"
            or detail.network_status != "success" or detail.raw.get("documents_fetch_status") != "success"
            or not isinstance(detail.documents_html, str)
            or doc.tender_id != tender.id or type(maximum_original_bytes) is not int
            or maximum_original_bytes <= 0 or not doc.file_name.lower().endswith(".docx")):
        raise ValueError("prepared capture source or attachment scope invalid")
    raw = detail.documents_html.encode("utf-8")
    page_url = detail.raw.get("documents_url")
    edition, items, key, manifest = edition_inventory(
        registry=tender.registry_number, page_url=page_url, page_bytes=raw,
        page_sha256=held_page_sha256,
    )
    selected = detail.active_revision
    if (selected is None or selected.active is not True
            or (selected.revision, selected.publication_timestamp, selected.source_url) !=
            (edition["revision"], edition["published"], edition["source_url"])
            or not isinstance(doc.source_document_id, str)):
        raise ValueError("prepared capture not bound to selected edition")
    item = items.get(doc.source_document_id.casefold())
    if item is None or (doc.source_document_id, doc.file_url, doc.file_name) != (item["uid"], item["url"], item["name"]):
        raise ValueError("prepared capture attachment identity invalid")
    return PreparedEditionCapture(tender.registry_number, page_url, raw, held_page_sha256,
                                  key, manifest, item["uid"], item["url"], maximum_original_bytes)
