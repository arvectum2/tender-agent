import hashlib
import io
import zipfile

import pytest

from scripts.research.technical_document_evidence import extract, matches


def test_original_and_member_bound_pq_offsets(tmp_path):
    data=io.BytesIO()
    with zipfile.ZipFile(data,"w") as z:
        z.writestr("word/document.xml",'<document><p><t>Предусмотреть установку компенсации реактивной мощности УКРМ.</t></p></document>')
    p=tmp_path/"package.zip"
    with zipfile.ZipFile(p,"w") as z:
        z.writestr("ТЗ.docx",data.getvalue())
        z.writestr("legacy.doc",b"legacy")
    sha=hashlib.sha256(p.read_bytes()).hexdigest()
    r=extract(p,sha)
    assert r["status"]=="partial_review" and len(r["parts"])==1
    t=r["parts"][0]
    assert t["member"]=="ТЗ.docx" and t["member_sha256"]==hashlib.sha256(data.getvalue()).hexdigest()
    assert "pq_equipment" in t["matches"]
    hit=t["matches"]["pq_equipment"][0]
    assert hit["excerpt"][hit["start"]-hit["excerpt_start"]:hit["end"]-hit["excerpt_start"]]==hit["match"]
    with pytest.raises(ValueError,match="SHA"):
        extract(p,"bad")


def test_pq_hint_not_equipment():
    assert "pq_requirement" in matches("Проверить коэффициент мощности двигателя.")
    assert "pq_equipment" not in matches("Проверить коэффициент мощности двигателя.")


def _unsupported_zip(entries, target):
    """Patch only selected local/central compression fields in synthetic ZIP."""
    import struct

    stream=io.BytesIO()
    with zipfile.ZipFile(stream,"w") as z:
        for name,content in entries:
            z.writestr(name,content)
    raw=bytearray(stream.getvalue())
    with zipfile.ZipFile(stream) as z:
        local_offset=z.getinfo(target).header_offset
        central=z.start_dir
    struct.pack_into("<H",raw,local_offset+8,9)
    while raw[central:central+4]==b"PK\x01\x02":
        n,x,c=struct.unpack_from("<HHH",raw,central+28)
        name=bytes(raw[central+46:central+46+n]).decode()
        if name==target:
            struct.pack_into("<H",raw,central+10,9)
            break
        central+=46+n+x+c
    return bytes(raw)


def test_unsupported_method_does_not_discard_supported_sibling(tmp_path):
    data=io.BytesIO()
    with zipfile.ZipFile(data,"w") as z:
        z.writestr("word/document.xml","<document><p><t>УКРМ</t></p></document>")
    p=tmp_path/"mixed.zip"
    p.write_bytes(_unsupported_zip([("bad.docx",data.getvalue()),("good.docx",data.getvalue())],"bad.docx"))
    before=p.read_bytes();result=extract(p,hashlib.sha256(before).hexdigest())
    assert result["status"]=="partial_review"
    assert [x["member"] for x in result["parts"]]==["good.docx"]
    assert result["review"]==[{"member":"bad.docx","reason":"unsupported ZIP compression or member feature","compression_method":9}]
    assert p.read_bytes()==before


def test_direct_unsupported_ooxml_marks_review(tmp_path):
    from scripts.research.run_technical_evidence import review_extract
    p=tmp_path/"bad.docx"
    p.write_bytes(_unsupported_zip([("word/document.xml",b"<document/>")],"word/document.xml"))
    result=review_extract(p,hashlib.sha256(p.read_bytes()).hexdigest())
    assert result["status"]=="review" and not result["parts"]
    assert "NotImplementedError" in result["review"][0]["reason"]

def synthetic_original(tmp_path):
    p=tmp_path/"synthetic.docx"
    with zipfile.ZipFile(p,"w") as z:
        z.writestr("word/document.xml","<document><p><t>УКРМ</t></p></document>")
    return p,hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.mark.parametrize("variant",["unknown_schema","review_with_hits","forged_known_tag","valid","no_original"])
def test_summary_requires_replay_of_saved_extraction(tmp_path,variant):
    import json

    from scripts.research.run_technical_evidence import summary

    p,sha=synthetic_original(tmp_path)
    evidence=extract(p,sha)
    if variant=="unknown_schema":
        evidence["schema"]="unknown"
        evidence["status"]="review"
        evidence["parts"][0]["matches"]={"arbitrary_tag":[]}
    elif variant=="review_with_hits":
        evidence["status"]="review"
    elif variant=="forged_known_tag":
        evidence["parts"][0]["matches"]={"electrical":[{"match":"КРУ"}]}
    (tmp_path/(sha+".evidence.json")).write_text(json.dumps(evidence))
    links=[{"source_sha256":sha,"external_id":"etp:1"}]
    if variant=="valid":
        report=summary(tmp_path,links,originals={sha:p})
        assert report["candidate_procedures_by_category"]["pq_equipment"]==1
    elif variant=="no_original":
        with pytest.raises(ValueError,match="extraction"):
            summary(tmp_path,links)
    else:
        with pytest.raises(ValueError,match="extraction"):
            summary(tmp_path,links,originals={sha:p})


def test_gpb_recovery_processes_existing_capture_without_network(tmp_path,monkeypatch):
    import json
    from types import SimpleNamespace

    from scripts.research import run_technical_evidence as m

    out=tmp_path/"out";out.mkdir()
    originals=out/"originals";originals.mkdir()
    p,sha=synthetic_original(originals)
    ref={"external_id":"etp:1","document_url":"https://synthetic.invalid/doc",
         "detail_sha256":"a"*64,"original_filename":p.name,"document_role":"technical"}
    receipt=ref|{"capture_status":"captured","file":p.name,"sha256":sha}
    (out/"capture-receipts.json").write_text(json.dumps([receipt]))
    monkeypatch.setattr(m,"gpb_tasks",lambda _:([ref],1))
    monkeypatch.setattr(m,"capture",lambda *_:pytest.fail("network capture"))
    monkeypatch.setattr(m.shutil,"disk_usage",lambda _:SimpleNamespace(free=20*1024**3))
    monkeypatch.setattr(m.time,"sleep",lambda _:None)
    m.gpb(tmp_path,out,1)
    assert (out/(sha+".evidence.json")).is_file()
    state=json.loads((out/"state.json").read_text())
    assert state["status"]=="finished"
    assert state["report"]["processed_originals"]==1

def test_report_replay_window_is_explicit_and_resumable(tmp_path):
    import json

    from scripts.research.run_technical_evidence import summary

    originals={}
    for i in range(3):
        folder=tmp_path/str(i);folder.mkdir()
        p=folder/"synthetic.docx"
        with zipfile.ZipFile(p,"w") as z:
            z.writestr("word/document.xml",f"<document><p><t>УКРМ {i}</t></p></document>")
        sha=hashlib.sha256(p.read_bytes()).hexdigest()
        originals[sha]=p
        (tmp_path/(sha+".evidence.json")).write_text(json.dumps(extract(p,sha)))
    links=[{"source_sha256":sha,"external_id":str(i)} for i,sha in enumerate(originals)]
    first=summary(tmp_path,links,originals=originals,replay_limit=2)
    assert first["processed_originals"]==2 and not first["report_complete"]
    assert first["next_report_after_sha"]==sorted(originals)[1]
    second=summary(tmp_path,links,originals=originals,replay_limit=2,
                   report_after_sha=first["next_report_after_sha"])
    assert second["processed_originals"]==1 and not second["report_complete"]
    assert second["next_report_after_sha"] is None
    assert {x["source_sha256"] for x in first["findings"]}.isdisjoint(
        x["source_sha256"] for x in second["findings"])
    full=summary(tmp_path,links,originals=originals,replay_limit=3)
    assert full["processed_originals"]==3 and full["report_complete"]


def test_summary_stop_never_replays_saved_original(tmp_path,monkeypatch):
    import json

    from scripts.research import run_technical_evidence as m

    p,sha=synthetic_original(tmp_path)
    (tmp_path/(sha+".evidence.json")).write_text(json.dumps(extract(p,sha)))
    (tmp_path/"STOP").touch()
    monkeypatch.setattr(m,"review_extract",lambda *_:pytest.fail("STOP bypassed"))
    with pytest.raises(ValueError,match="stopped"):
        m.summary(tmp_path,[{"source_sha256":sha,"external_id":"etp:1"}],originals={sha:p})

def test_gpb_stop_after_capture_preserves_receipt_without_extraction(tmp_path,monkeypatch):
    import json
    from types import SimpleNamespace

    from scripts.research import run_technical_evidence as m

    out=tmp_path/"out";out.mkdir()
    originals=out/"originals";originals.mkdir()
    p,sha=synthetic_original(originals)
    ref={"external_id":"etp:1","document_url":"https://synthetic.invalid/doc",
         "detail_sha256":"a"*64,"original_filename":p.name,"document_role":"technical"}
    receipt=ref|{"capture_status":"captured","file":p.name,"sha256":sha}
    def capture(*_):
        (out/"STOP").touch()
        return receipt
    monkeypatch.setattr(m,"gpb_tasks",lambda _:([ref],1))
    monkeypatch.setattr(m,"capture",capture)
    monkeypatch.setattr(m,"review_extract",lambda *_:pytest.fail("STOP bypassed after capture"))
    monkeypatch.setattr(m.shutil,"disk_usage",lambda _:SimpleNamespace(free=20*1024**3))
    monkeypatch.setattr(m.time,"sleep",lambda _:None)
    m.gpb(tmp_path,out,1)
    assert json.loads((out/"capture-receipts.json").read_text())==[receipt]
    assert json.loads((out/"state.json").read_text())["status"]=="stopped"
    assert not (out/(sha+".evidence.json")).exists()
    assert not (out/"report.json").exists()

@pytest.mark.parametrize("branch",["gpb","sibur"])
@pytest.mark.parametrize("free",[1,15*1024**3-1,15*1024**3])
def test_saved_evidence_replay_honors_disk_floor(tmp_path,monkeypatch,branch,free):
    import json
    from types import SimpleNamespace

    from scripts.research import run_technical_evidence as m

    out=tmp_path/"out";out.mkdir()
    source=out/"originals" if branch=="gpb" else tmp_path/"sibur-archive-discovery/categories/documents"
    source.mkdir(parents=True)
    p,sha=synthetic_original(source)
    evidence=extract(p,sha)
    (out/(sha+".evidence.json")).write_text(json.dumps(evidence))
    url="https://synthetic.invalid/doc"
    if branch=="gpb":
        ref={"external_id":"etp:1","document_url":url,"detail_sha256":"a"*64,
             "original_filename":p.name,"document_role":"technical"}
        receipt=ref|{"capture_status":"captured","file":p.name,"sha256":sha}
        (out/"capture-receipts.json").write_text(json.dumps([receipt]))
        monkeypatch.setattr(m,"gpb_tasks",lambda _:([ref],1))
    else:
        ref={"external_id":"sibur:1","source_row":1,"source_sha256":"b"*64}
        receipt={"status":"captured","file":p.name,"sha256":sha,"url":url,"references":[ref]}
        (source/(sha+".json")).write_text(json.dumps(receipt))
        db=[{"external_id":"sibur:1","sha256":sha,"raw_meta":{"capture_receipts":[{"url":url,"reference":ref}]}}]
        monkeypatch.setattr(m.subprocess,"check_output",lambda *a,**k:json.dumps(db))
    monkeypatch.setattr(m,"capture",lambda *_:pytest.fail("network capture"))
    monkeypatch.setattr(m.shutil,"disk_usage",lambda _:SimpleNamespace(free=free))
    calls=[]
    def replay(*args):
        calls.append(args)
        return evidence
    monkeypatch.setattr(m,"review_extract",replay)
    getattr(m,branch)(tmp_path,out,1)
    state=json.loads((out/"state.json").read_text())
    if free<15*1024**3:
        assert not calls and state["status"]=="stopped"
        assert not (out/"report.json").exists()
    else:
        assert len(calls)==1 and state["status"]=="finished"
        assert json.loads((out/"report.json").read_text())["report_complete"]
