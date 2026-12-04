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


def test_external_reads_verified_snapshot_not_original(tmp_path, monkeypatch):
    from pathlib import Path

    from scripts.research import technical_document_evidence as m

    raw = b"Rar!\x1a\x07\x00" + b"x" * 1000
    path = tmp_path / "original.rar"
    path.write_bytes(raw)
    data = zip_bytes([("word/document.xml", b"<document><p><t>STATCOM</t></p></document>")])
    outputs = iter([b"a.docx\n", f"-rw-r--r-- 0 0 0 {len(data)} Nov 27 12:00 a.docx\n".encode(), data])
    calls = []

    def stream(args, limit, timeout=25):
        snapshot = Path(args[2])
        calls.append(snapshot)
        path.write_bytes(b"replaced")
        assert snapshot != path and snapshot.read_bytes() == raw
        return next(outputs)

    monkeypatch.setattr(m, "archive_stream", stream)
    assert list(m.external_archive_members(path, raw, ".rar")) == [("a.docx", data, None)]
    assert len(set(calls)) == 1 and not calls[0].exists()


def test_external_deadline_is_shared(tmp_path, monkeypatch):
    from scripts.research import technical_document_evidence as m

    raw = b"7z\xbc\xaf\x27\x1c" + b"x" * 100
    path = tmp_path / "a.7z"
    path.write_bytes(raw)
    clock = [0.0]
    calls = []

    def stream(args, limit, timeout=25):
        calls.append(timeout)
        clock[0] += 20
        return b"a.docx\n" if len(calls) == 1 else b"-rw-r--r-- 0 0 0 1 Nov 27 12:00 a.docx\n"

    monkeypatch.setattr(m.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(m, "MAX_ARCHIVE_SECONDS", 30, raising=False)
    monkeypatch.setattr(m, "archive_stream", stream)
    with pytest.raises(ValueError, match="deadline"):
        list(m.external_archive_members(path, raw, ".7z"))
    assert len(calls) == 2 and calls[1] <= 10


def test_verbose_identity_mismatch(tmp_path, monkeypatch):
    from scripts.research import technical_document_evidence as m

    raw = b"7z\xbc\xaf\x27\x1c" + b"x" * 100
    path = tmp_path / "a.7z"
    path.write_bytes(raw)
    outputs = iter([b"a.docx\n", b"-rw-r--r-- 0 0 0 1 Nov 27 12:00 b.docx\n", b"x"])
    monkeypatch.setattr(m, "archive_stream", lambda *args, **kw: next(outputs))
    with pytest.raises(ValueError, match="listing"):
        list(m.external_archive_members(path, raw, ".7z"))


def test_pdf_uses_bounded_snapshot(tmp_path, monkeypatch):
    from pathlib import Path

    from scripts.research import technical_document_evidence as m

    raw = b"%PDF-1.7\n%%EOF"
    path = tmp_path / "a.pdf"
    path.write_bytes(raw)

    def stream(args, limit, timeout=25):
        path.write_bytes(b"replaced")
        assert Path(args[-2]) != path
        assert Path(args[-2]).read_bytes() == raw
        assert limit <= m.MAX_TEXT * 4
        return b"STATCOM"

    monkeypatch.setattr(m, "archive_stream", stream)
    monkeypatch.setattr(m.subprocess, "run", lambda *args, **kw: pytest.fail("unbounded subprocess capture"))
    assert m.extract(path, m.digest(raw))["parts"][0]["chars"] == 7


def test_original_never_uses_unbounded_path_read(tmp_path, monkeypatch):
    from pathlib import Path

    from scripts.research import technical_document_evidence as m

    raw = zip_bytes([("word/document.xml", b"<document><p><t>STATCOM</t></p></document>")])
    path = tmp_path / "a.docx"
    path.write_bytes(raw)
    monkeypatch.setattr(Path, "read_bytes", lambda *args: pytest.fail("unbounded original read"))
    assert m.extract(path, m.digest(raw))["status"] == "extracted"


def test_xlsx_budget_before_row_join(monkeypatch):
    from scripts.research import technical_document_evidence as m

    monkeypatch.setattr(m, "MAX_TEXT", 20)
    raw = zip_bytes([
        ("xl/sharedStrings.xml", b"<sst><si><t>1234567890</t></si></sst>"),
        ("xl/worksheets/sheet1.xml", b'<sheet><row>' + b'<c t="s"><v>0</v></c>' * 4 + b'</row></sheet>'),
    ])
    monkeypatch.setattr(m, "bounded", lambda _: pytest.fail("budget checked only after building expanded text"))
    with pytest.raises(ValueError, match="text limit"):
        list(m.office_parts(raw, ".xlsx"))


def test_snapshot_mutation_never_yields_evidence(tmp_path, monkeypatch):
    from pathlib import Path

    from scripts.research import technical_document_evidence as m

    raw = b"Rar!\x1a\x07\x00" + b"x" * 100
    path = tmp_path / "a.rar"
    path.write_bytes(raw)

    def stream(args, limit, timeout):
        snapshot = Path(args[2])
        snapshot.chmod(0o600)
        snapshot.write_bytes(raw[:-1] + b"y")
        return b"a.docx\n"

    monkeypatch.setattr(m, "archive_stream", stream)
    with pytest.raises(ValueError, match="snapshot changed"):
        list(m.external_archive_members(path, raw, ".rar"))


def test_aggregate_budget_stops_archive(tmp_path, monkeypatch):
    from scripts.research import technical_document_evidence as m

    monkeypatch.setattr(m, "MAX_TEXT", 10)
    doc = zip_bytes([("word/document.xml", b"<document><p><t>12345678</t></p></document>")])
    raw = zip_bytes([("a.docx", doc), ("b.docx", doc)])
    path = tmp_path / "a.zip"
    path.write_bytes(raw)
    with pytest.raises(ValueError, match="aggregate text limit"):
        m.extract(path, m.digest(raw))


def test_original_growth_during_open_rejected(tmp_path, monkeypatch):
    from scripts.research import technical_document_evidence as m

    path = tmp_path / "a.docx"
    path.write_bytes(b"abc")
    original_open = m.os.open

    def grow(name, flags, *args):
        if name == path:
            path.write_bytes(b"abcd")
        return original_open(name, flags, *args)

    monkeypatch.setattr(m.os, "open", grow)
    with pytest.raises(ValueError, match="identity changed"):
        m.read_verified_bytes(path, m.digest(b"abc"))
