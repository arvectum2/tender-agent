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
    outputs = iter([b"a.docx\n", f"-rw-r--r-- 0 0 0 {len(data)} Nov 27 12:00 a.docx\nArchive Format: RAR,  Compression: none\n".encode(), data])
    calls = []

    def stream(args, limit, timeout=25, *, source_bytes=None):
        assert source_bytes == raw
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
        return b"a.docx\n" if len(calls) == 1 else b"-rw-r--r-- 0 0 0 1 Nov 27 12:00 a.docx\nArchive Format: 7-Zip,  Compression: none\n"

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
    outputs = iter([b"a.docx\n", b"-rw-r--r-- 0 0 0 1 Nov 27 12:00 b.docx\nArchive Format: 7-Zip,  Compression: none\n", b"x"])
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

    def stream(args, limit, timeout, *, source_bytes=None):
        assert source_bytes == raw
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


@pytest.mark.parametrize("variant", ["traversal", "collision", "symlink", "utf16_dtd"])
@pytest.mark.parametrize("reader", ["standard", "named"])
def test_protocol_readers_share_archive_and_xml_guards(variant, reader):
    from scripts.research.read_gpb_named_decisions import parse_named_protocol
    from scripts.research.read_gpb_protocol_decisions import NS, parse_protocol
    from tests.test_gpb_named_decisions import HEADER, INITIAL, TITLE, WIN
    from tests.test_gpb_protocol_decisions import para

    text = [HEADER, INITIAL, WIN] if reader == "named" else [
        "Начальная (максимальная) цена договора: 1 000,00 руб.",
        "Определить лучшей заявку участника с идентификационным номером 123, на сумму 900,00 руб.",
    ]
    xml = '<w:document xmlns:w="'+NS['w']+'"><w:body>'+''.join(para(t) for t in text)+'</w:body></w:document>'
    content = zip_bytes([("word/document.xml", xml)])
    parse = (lambda data: parse_named_protocol(data, TITLE)) if reader == "named" else parse_protocol
    assert parse(zip_bytes([("protocol.docx", content)]))["decision"] == "BEST_BID_SELECTED_NOT_SIGNED_CONTRACT"
    if variant == "traversal":
        bad = zip_bytes([("../protocol.docx", content)])
    elif variant == "collision":
        bad = zip_bytes([("protocol.docx", content), ("A.txt", b"a"), ("a.txt", b"b")])
    elif variant == "symlink":
        info = zipfile.ZipInfo("link.txt"); info.create_system = 3; info.external_attr = (stat.S_IFLNK | 0o777) << 16
        bad = zip_bytes([("protocol.docx", content), (info, b"target")])
    else:
        xml = '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE doc [<!ENTITY x "synthetic">]>'+xml
        bad = zip_bytes([("word/document.xml", xml.encode("utf-16"))])
    with pytest.raises(ValueError):
        parse(bad)


def test_project_pdf_uses_only_bounded_verified_snapshot(tmp_path, monkeypatch):
    from pathlib import Path

    from scripts.research import review_sibur_project_documents as project
    from scripts.research import technical_document_evidence as core

    raw=b"%PDF-1.7\n%%EOF";path=tmp_path/"source.pdf";path.write_bytes(raw)
    def stream(args, limit, timeout=25):
        path.write_bytes(b"replaced")
        private=Path(args[-2]);assert private!=path and private.read_bytes()==raw
        assert limit==core.MAX_TEXT*4 and 0<timeout<=15
        return b"STATCOM"
    monkeypatch.setattr(core,"archive_stream",stream)
    monkeypatch.setattr(project.subprocess,"run",lambda *a,**k:pytest.fail("unbounded converter"))
    assert list(project.document_parts(path,raw))==[("pdf_text_layout","STATCOM")]

@pytest.mark.parametrize("bad",["missing_number","wrong_number","self_consistent_wrong_number","missing_list","valid"])
def test_historical_detail_replay_checks_number(tmp_path,bad):
    import hashlib
    import json

    from scripts.research.acquire_gpb_documents import references
    from scripts.research.link_gpb_document_receipts import prepare
    from src.modules.tender_connectors.etp_gpb.documents import parse_document_links

    num="999" if bad in {"wrong_number","self_consistent_wrong_number"} else "123"
    html=("" if bad=="missing_number" else f"<p>Номер процедуры</p><p>{num}</p>")+'<a class="procedureDocItem__title" href="https://etp.gpb.ru/file/get/t/Protocols/id/1/name/abc.1">protocol.docx</a>'
    raw=html.encode();url="https://etpgpb.ru/procedures/etp/1-test/"
    detail={"external_id":"etp:1","status":200,"number_present":True,"fields":{"Номер процедуры":"999" if bad=="self_consistent_wrong_number" else "123"},
            "sha256":hashlib.sha256(raw).hexdigest(),"final_url":url,"source_url":url,"source_sha256":"b"*64}
    root=tmp_path/"active-priority-details";root.mkdir()
    if bad!="missing_list":
        observation={"external_id":"etp:1","number_raw":"123","source_sha256":"b"*64,"detail_url":url}
        (tmp_path/"geh-verified-db-input-history400.json").write_text(json.dumps({"accepted":[{"observation":observation}]}))
    tmp_path=root
    (tmp_path/"etp-1.html").write_bytes(raw)
    (tmp_path/"receipts.json").write_text(json.dumps([detail]))
    original=b"synthetic";sha=hashlib.sha256(original).hexdigest()
    (tmp_path/"originals").mkdir();name=sha+".docx";(tmp_path/"originals"/name).write_bytes(original)
    links=parse_document_links(raw,detail_url=url,external_id="etp:1")
    row=links[0]|{"capture_status":"captured","file":name,"sha256":sha,"bytes":len(original)}
    (tmp_path/"document-pilot-receipts.json").write_text(json.dumps([row]))
    if bad=="valid":
        assert references(tmp_path)==links
        assert prepare(tmp_path)==[row|{"list_source_sha256":"b"*64,"list_detail_url":url,"list_number_raw":"123"}]
    else:
        for reader in (references,prepare):
            with pytest.raises(ValueError,match="number"):reader(tmp_path)


@pytest.mark.parametrize("module",["autonomous_runner","capture_gpb_history_partitions"])
def test_atomic_receipt_fsyncs_parent(tmp_path,monkeypatch,module):
    import importlib
    import os

    m=importlib.import_module("scripts.research."+module)
    seen=[];real=os.fsync;path=tmp_path/"state.json"
    def sync(fd):
        directory=stat.S_ISDIR(os.fstat(fd).st_mode)
        if directory:assert path.exists()
        seen.append(directory);real(fd)
    monkeypatch.setattr(os,"fsync",sync)
    m.atomic(path,{"inflight":True})
    assert seen==[False,True]

@pytest.mark.parametrize("variant", ["valid", "changed_queue", "conflicting", "wrong_number"])
def test_archive_detail_uses_independent_pinned_list(tmp_path, variant):
    import hashlib
    import json

    from scripts.research.capture_gpb_priority_details import verified_detail

    root=tmp_path/"detail-lane"/"details";root.mkdir(parents=True)
    queues=root.parent/"autonomous-runner";queues.mkdir()
    url="https://etpgpb.ru/procedures/etp/1-test/"
    observation={"external_id":"etp:1","source_sha256":"a"*64,"detail_url":url,"number_raw":"123"}
    def save(row):
        raw=json.dumps({"schema":"geh_archive_priority_v1","candidates":[{"entry":{"observation":row}}]}).encode()
        path=queues/("queue-"+hashlib.sha256(raw).hexdigest()+".json")
        path.write_bytes(raw)
        return path
    q=save(observation)
    if variant=="changed_queue":
        q.write_bytes(q.read_bytes()+b" ")
    if variant=="conflicting":
        save(observation|{"number_raw":"999"})
    num="999" if variant=="wrong_number" else "123"
    raw=f"<p>Номер процедуры</p><p>{num}</p>".encode()
    (root/"etp-1.html").write_bytes(raw)
    rc={"external_id":"etp:1","status":200,"number_present":True,"fields":{"Номер процедуры":num},
        "sha256":hashlib.sha256(raw).hexdigest(),"final_url":url,"source_url":url,"source_sha256":"a"*64}
    if variant=="valid":
        assert verified_detail(root,rc)[0]==raw
    else:
        with pytest.raises(ValueError):
            verified_detail(root,rc)

@pytest.mark.parametrize("nested",[False,True])
def test_standard_ooxml_manifest_in_protocol(nested):
    from scripts.research.read_gpb_protocol_decisions import parse_protocol
    from tests.test_gpb_protocol_decisions import para
    xml='<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'+para("Начальная (максимальная) цена договора: 1000,00 руб.")+para("Определить лучшей заявку участника с идентификационным номером 123, на сумму 900,00 руб.")+'</w:body></w:document>'
    doc=zip_bytes([("[Content_Types].xml",b"<Types/>"),("word/document.xml",xml.encode())])
    row=parse_protocol(zip_bytes([("protocol.docx",doc)]) if nested else doc)
    assert row["best_bid_rub"]=="900.00" and row["contract_amount"] is None


@pytest.mark.parametrize("ext,part,xml",[
    (".docx","word/document.xml",b"<document><p><t>synthetic</t></p></document>"),
    (".xlsx","xl/worksheets/sheet1.xml",b"<worksheet><row><c><v>123</v></c></row></worksheet>"),
    (".pptx","ppt/slides/slide1.xml",b"<slide><p><t>synthetic</t></p></slide>"),
])
def test_standard_ooxml_manifest_in_technical_extraction(ext,part,xml):
    assert next(office_parts(zip_bytes([("[Content_Types].xml",b"<Types/>"),(part,xml)]),ext))[0]==part


@pytest.mark.parametrize("name",["[content_types].xml","dir/[Content_Types].xml","[Content_Types].xml/","a[1].xml"])
def test_ooxml_manifest_exception_not_general_bracket_permission(name):
    with pytest.raises(ValueError):
        list(office_parts(zip_bytes([(name,b"<Types/>"),("word/document.xml",b"<document/>")]),".docx"))


def test_ooxml_manifest_does_not_relax_plain_zip():
    with pytest.raises(ValueError), safe_zip(zip_bytes([("[Content_Types].xml",b"<Types/>")])):
        pass
