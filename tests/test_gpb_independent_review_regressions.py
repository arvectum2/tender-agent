"""Synthetic counterexamples from the independent PR639 review."""
import io
import stat
import zipfile

import pytest

from scripts.research.capture_gpb_priority_details import inspect
from scripts.research.link_gpb_document_receipts import reconcile_capture_metadata
from scripts.research.technical_document_evidence import office_parts, safe_zip
from src.modules.tender_connectors.etp_gpb.parser import parse_list


def zip_bytes(entries):
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as z:
        for name, data in entries:
            z.writestr(name, data)
    return raw.getvalue()


@pytest.mark.parametrize("names", [
    ["../outside.docx"], ["A.docx", "a.docx"], ["é.docx", "e\u0301.docx"],
])
def test_unsafe_zip_inventory(names):
    with pytest.raises(ValueError), safe_zip(zip_bytes([(name, b"data") for name in names])):
        pass


def test_symlink_zip_inventory():
    info = zipfile.ZipInfo("link.docx")
    info.create_system = 3
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.raises(ValueError), safe_zip(zip_bytes([(info, b"target")])):
        pass


def test_utf16_dtd_is_not_evidence():
    xml = '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE doc [<!ENTITY x "STATCOM">]><doc><p><t>&x;</t></p></doc>'
    with pytest.raises(ValueError):
        list(office_parts(zip_bytes([("word/document.xml", xml.encode("utf-16"))]), ".docx"))


def test_mixed_receipts_preserve_every_historical_receipt():
    base = {"source": "etp_gpb", "capture_status": "verified_private_original", "dp_index": None}
    actual = base | {"capture_receipts": [{"id": 1}], "capture_receipt": {"id": 2}}
    proposed = base | {"capture_receipts": [{"id": 1}]}
    with pytest.raises(ValueError, match="removed or changed"):
        reconcile_capture_metadata(actual, proposed)
    assert reconcile_capture_metadata(actual, base | {"capture_receipts": [{"id": 1}, {"id": 2}]})


def test_bare_number_sign_not_list_identity():
    raw = '<article data-testid="procedure-card"><a href="/procedures/etp/123-test/">№</a><a href="/procedures/etp/123-test/">Test</a></article>'.encode()
    with pytest.raises(ValueError, match="missing source identity"):
        parse_list(raw, "https://etpgpb.ru/procedures/")


@pytest.mark.parametrize("number", ["№", "№123"])
def test_detail_must_bind_exact_structured_number(number):
    raw = "<div>Номер процедуры</div><div>999</div><p>Примечание 1234</p>".encode()
    row = {"external_id": "etp:123", "number_raw": number}
    with pytest.raises(ValueError, match="number"):
        inspect(raw, row, "https://etpgpb.ru/procedures/etp/123-test/")


def test_valid_structured_number():
    raw = "<div>Номер процедуры</div><div>№ 123</div><p>Примечание 999</p>".encode()
    row = {"external_id": "etp:123", "number_raw": "№123"}
    fields, _, _ = inspect(raw, row, "https://etpgpb.ru/procedures/etp/123-test/")
    assert fields["Номер процедуры"] == "№ 123"
