"""Read typed delivery flags from the authentic NSI descriptor ZIP.

The flags are preserved exactly; no current catalog or transport capability
is inferred from a name, fallback or general-purpose code list.
"""

import io
import zipfile
from xml.etree import ElementTree as ET

from src.modules.daily_tender_run.soap_discovery.nsi_archive import inspect_archive

EXPORT = "http://zakupki.gov.ru/oos/export/1"
TYPES = "http://zakupki.gov.ru/oos/types/1"
CODES = (
    "nsiAllList",
    "nsiDocumentTypes",
    "nsiCustomerRegions",
    "nsiSubjectRF",
    "nsiKLADRShort",
    "nsiKLADR",
    "nsiEMInfo",
)
FIELDS = (
    "code",
    "name",
    "isAvailableForServices",
    "dsAllUnloading",
    "dsIncUnloading",
    "as2Unloading",
    "isActual",
)
FLAGS = FIELDS[2:]


def read_availability(raw, expected_name):
    proof = inspect_archive(raw, expected_name)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        xml = z.read(expected_name[:-4])
    root = ET.fromstring(xml)
    if (
        root.tag != f"{{{EXPORT}}}export"
        or len(root) != 1
        or root[0].tag != f"{{{EXPORT}}}nsiAllList"
    ):
        raise ValueError("descriptor list shape")
    rows = {}
    seen = set()
    for node in root[0]:
        if node.tag != f"{{{EXPORT}}}nsiAllList":
            raise ValueError("descriptor row shape")
        codes = [n for n in node if n.tag.rsplit("}", 1)[-1] == "code"]
        if (
            len(codes) != 1
            or codes[0].tag != f"{{{TYPES}}}code"
            or len(codes[0])
            or not codes[0].text
            or not codes[0].text.isprintable()
            or any(c.isspace() for c in codes[0].text)
            or len(codes[0].text.encode("utf8")) > 128
        ):
            raise ValueError("descriptor code")
        code = codes[0].text
        if code in seen:
            raise ValueError("duplicate code")
        seen.add(code)
        if code not in CODES:
            continue
        values = {}
        for k in FIELDS:
            matches = [n for n in node if n.tag.rsplit("}", 1)[-1] == k]
            if (
                len(matches) != 1
                or matches[0].tag != f"{{{TYPES}}}{k}"
                or len(matches[0])
            ):
                raise ValueError("descriptor field")
            value = matches[0].text
            if (
                type(value) is not str
                or not value.strip()
                or not value.isprintable()
                or len(value.encode("utf8")) > 1024
            ):
                raise ValueError("descriptor scalar")
            if k in FLAGS:
                if value not in ("true", "false"):
                    raise ValueError("descriptor bool")
                value = value == "true"
            values[k] = value
        values["conservative_full_service_candidate"] = all(
            values[k] is True
            for k in ("isActual", "isAvailableForServices", "dsAllUnloading")
        )
        rows[code] = values
    if set(rows) != set(CODES):
        raise ValueError("missing audited descriptor")
    return {
        "schema": "tender.eis-nsi-availability-review/1",
        "archive_sha256": proof["archive_sha256"],
        "xml_sha256": proof["xml_sha256"],
        "descriptor_count": len(seen),
        "rows": rows,
        "flags_normative_semantics_verified": False,
        "regional_catalog_verified": False,
        "law_223_catalog_verified": False,
        "automatic_request_allowed": False,
    }
