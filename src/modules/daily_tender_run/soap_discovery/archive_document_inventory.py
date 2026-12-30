"""Metadata-only documentary census for an exact retained notice, no download."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from src.modules.daily_tender_run.soap_discovery.soap_projection import (
    MAX_XML,
    NS223,
    TYPES223,
    ProjectionError,
    one,
    parse_xml,
    path,
    project_tree,
    value,
)
from src.modules.tender_operator_agent_demo.eis_integration_binary import (
    prepare_inventory,
)

MAX_REFS = 512
HOST223 = "https://int.zakupki.gov.ru/eis-integration/filestore/public/file/fz223/"
HEX = re.compile(r"[0-9a-f]{64}", re.ASCII)


def _sha(b):
    return hashlib.sha256(b).hexdigest()


@dataclass(frozen=True)
class AdvertisedOriginal:
    source_id: str
    name: str
    url_sha256: str
    advertised_size: int | None
    review_reason: str | None


@dataclass(frozen=True)
class Inventory:
    law: str
    registry: str
    edition: int
    notice_sha256: str
    refs: tuple[AdvertisedOriginal, ...] | None


@dataclass(frozen=True)
class HeldOriginal:
    notice_sha256: str
    url_sha256: str
    name: str
    original_sha256: str
    size_bytes: int
    content: bytes


def inventory_from_notice(raw, *, held_notice_sha256, law, registry, edition, document_type):
    if (type(raw) is not bytes or not 0 < len(raw) <= MAX_XML
            or not isinstance(held_notice_sha256, str) or not HEX.fullmatch(held_notice_sha256)):
        raise ProjectionError("notice_pin")
    if _sha(raw) != held_notice_sha256:
        raise ProjectionError("notice_pin")
    root = parse_xml(raw)
    notice = project_tree(root, held_notice_sha256, law, "0" * 64, "notice.xml", document_type)
    if (notice.registry, notice.version) != (registry, edition) or type(edition) is not int:
        raise ProjectionError("notice_identity")
    if law == "44fz":
        data = prepare_inventory(raw, number=registry, version=edition, expected_notice_sha256=held_notice_sha256)
        refs = tuple(AdvertisedOriginal(f.document_id, f.original_name, f.url_sha256, f.advertised_size,
                                       None if f.eligibility == "ELIGIBLE" else f.eligibility) for f in data.files)
    elif law == "223fz":
        body = path(root, NS223, "body", "item", "purchaseNoticeData")
        container = one(body, "attachments", NS223, optional=True)
        if container is None:
            return Inventory(law, registry, edition, held_notice_sha256, None)
        declared = value(container, TYPES223, "totalDocumentsCount")
        rows = [x for x in container if x.tag == f"{{{TYPES223}}}document"]
        if (not isinstance(declared, str) or not re.fullmatch(r"[0-9]{1,4}", declared)
                or int(declared) != len(rows) or len(rows) > MAX_REFS or len(rows)+1 != len(container)):
            raise ProjectionError("document_count_unverified")
        refs = []
        seen = set()
        for row in rows:
            uid = value(row,TYPES223,"contentUid")
            name = value(row,TYPES223,"fileName")
            url = value(row,TYPES223,"url")
            if (not uid or not re.fullmatch(r"(?:[A-Fa-f0-9]{32}|[A-Fa-f0-9]{8}(?:-[A-Fa-f0-9]{4}){3}-[A-Fa-f0-9]{12})",uid)
                    or uid.casefold() in seen or not name or len(name.encode())>512
                    or PurePosixPath(name).name != name or chr(92) in name or not name.isprintable()
                    or url != HOST223+uid):
                raise ProjectionError("document_reference_unverified")
            seen.add(uid.casefold())
            # RI223 held notice has no byte size. Neither this inventory
            # nor its host descriptor can admit a binary download.
            refs.append(AdvertisedOriginal(uid,name,_sha(url.encode()),None,"RI223_SIZE_AND_DOWNLOAD_UNVERIFIED"))
        refs = tuple(refs)
    else:
        raise ProjectionError("unsupported_document_type")
    return Inventory(law, registry, edition, held_notice_sha256, refs)


def local_census(inventory: Inventory, held: tuple[HeldOriginal, ...], *, max_original_bytes: int):
    """Count only exact supplied binary custody evidence, not catalogue search or provider absence."""
    if type(inventory) is not Inventory or type(held) is not tuple or len(held)>MAX_REFS:
        raise ValueError("invalid held inventory")
    if type(max_original_bytes) is not int or max_original_bytes<=0:
        raise ValueError("invalid binary size bound")
    if inventory.refs is None:
        if held:
            raise ValueError("held evidence without declared inventory")
        return {"declared":None,"verified_local":0,"unconfirmed":None,"archived_only":True,
                "current_live_verified":False,"full_extraction_verified":False}
    expected={(v.url_sha256,v.name):v for v in inventory.refs}
    if len(expected)!=len(inventory.refs):
        raise ValueError("duplicate advertised identity")
    seen=set()
    for item in held:
        if (type(item) is not HeldOriginal or type(item.url_sha256) is not str or type(item.name) is not str):
            raise ValueError("invalid held original")
        key=item.url_sha256,item.name
        ref=expected.get(key)
        if (ref is None or key in seen or item.notice_sha256!=inventory.notice_sha256
                or type(item.content) is not bytes or type(item.size_bytes) is not int
                or not 0<len(item.content)<=max_original_bytes or len(item.content)!=item.size_bytes
                or _sha(item.content)!=item.original_sha256
                or (ref.advertised_size is not None and item.size_bytes!=ref.advertised_size)):
            raise ValueError("held binary evidence mismatch")
        seen.add(key)
    return {"declared":len(expected),"verified_local":len(seen),"unconfirmed":len(expected)-len(seen),
            "archived_only":True,"current_live_verified":False,"full_extraction_verified":False}
