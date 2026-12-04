import hashlib,io,json,zipfile
import pytest
from scripts.research.process_sibur_document_batch import verified_bytes,UnsupportedOriginalStructure
from scripts.research.prepare_sibur_archive_index import prepare,ADMITTED_FORMATS
from tests.test_sibur_archive_index_bridge import fixture


def test_static_legacy_word_guard(tmp_path):
    raw=bytes.fromhex("d0cf11e0a1b11ae1")+b"legacy"
    h=hashlib.sha256(raw).hexdigest();p=tmp_path/(h+".doc");p.write_bytes(raw)
    assert verified_bytes(p,h)==raw
    raw=b"not a legacy Word file";h=hashlib.sha256(raw).hexdigest();p=tmp_path/(h+".doc");p.write_bytes(raw)
    with pytest.raises(UnsupportedOriginalStructure,match="signature"):verified_bytes(p,h)


def test_macro_workbook_static_container_check(tmp_path):
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w") as z:
        z.writestr("xl/workbook.xml","<workbook/>")
        z.writestr("xl/vbaProject.bin",b"never executed")
    raw=buf.getvalue();h=hashlib.sha256(raw).hexdigest();p=tmp_path/(h+".xlsm");p.write_bytes(raw)
    assert verified_bytes(p,h)==raw


def test_binary_workbook_not_supported(tmp_path):
    assert ".xlsb" not in ADMITTED_FORMATS
    with pytest.raises(ValueError,match="unsupported admission"):prepare({},tmp_path,[],set(),formats={".xlsb"})


@pytest.mark.parametrize("ext",[".doc",".xlsm"])
def test_explicit_fresh_office_admission_preserves_original(tmp_path,ext):
    q,db,old,file=fixture(tmp_path)
    if ext==".doc":raw=bytes.fromhex("d0cf11e0a1b11ae1")+b"legacy"
    else:
        b=io.BytesIO()
        with zipfile.ZipFile(b,"w") as z:z.writestr("xl/workbook.xml","<workbook/>")
        raw=b.getvalue()
    h=hashlib.sha256(raw).hexdigest();p=tmp_path/(h+ext);p.write_bytes(raw);file.unlink()
    receipt=next(tmp_path.glob("*.json"));r=json.loads(receipt.read_text())
    r.update(sha256=h,file=p.name,bytes=len(raw));receipt.write_text(json.dumps(r))
    q["rows"][0].update(sha256=h,file=p.name,size_bytes=len(raw))
    db[0]["sha256"]=h;db[0]["raw_meta"]["capture_receipts"][0].update(file=p.name,bytes=len(raw))
    assert prepare(q,tmp_path,db,set())["review"][0]["reason"]=="format_review"
    result=prepare(q,tmp_path,db,set(),formats=ADMITTED_FORMATS)
    assert result["counts"]["ready"]==1 and result["ready"][0]["file"]==p.name
    assert p.read_bytes()==raw
