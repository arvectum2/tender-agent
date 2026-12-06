from scripts.research.run_sibur_archive_documents import ALLOWED, captures


def test_supported_archive_formats():
    assert {".docx",".xlsx",".pdf",".pptx"} <= ALLOWED
    assert ".exe" not in ALLOWED and ".rar" not in ALLOWED


def test_review_receipt_excluded(tmp_path):
    import json

    (tmp_path/("a"*64+".json")).write_text(json.dumps({"status":"review"}))
    assert captures(tmp_path,{})==[]


def test_requested_priority_must_match_committed_source_pair():
    from scripts.research.run_sibur_archive_documents import acquisition_order
    a='https://www.sibur.ru/a.xlsx';b='https://www.sibur.ru/b.pdf';c='https://www.sibur.ru/c.docx';bad='https://unverified.example/a.xlsx'
    refs={a:[{'external_id':'A'}],b:[{'external_id':'B'}],c:[{'external_id':'C'}]}
    request=[{'url':b,'ids':['B'],'p0':True},{'url':c,'ids':['WRONG'],'p0':True},{'url':bad,'ids':['A'],'p0':True}]
    assert acquisition_order(refs,{'A'},request)==[b,a,c]


def test_larger_archive_batch_remains_bounded_and_sequential(tmp_path, monkeypatch):
    import pytest

    from scripts.research import run_sibur_archive_documents as m
    assert m.ARCHIVE_BATCH_SIZE == m.ARCHIVE_BATCH_MAX == 100
    calls = []
    monkeypatch.setattr(m, "fetch", lambda opener, url: (calls.append(url) or b"fake", "application/pdf"))
    monkeypatch.setattr(m, "type_matches", lambda *a: True)
    delays = []
    monkeypatch.setattr(m.time, "sleep", delays.append)
    refs = {f"https://www.sibur.ru/{i}.pdf": [{"external_id": str(i)}] for i in range(101)}
    assert m.acquire(tmp_path, refs, set(), 100) == 100
    assert len(calls) == len(set(calls)) == 100
    assert delays == [1.5] * 100
    assert m.acquire(tmp_path, refs, set(), 100) == 1
    with pytest.raises(ValueError, match="bounded"):
        m.acquire(tmp_path, refs, set(), 101)
    (tmp_path / "STOP").touch()
    assert m.acquire(tmp_path, {**refs, "https://www.sibur.ru/new.pdf": [{"external_id": "new"}]}, set(), 100) == 0


def test_linkage_lock_defers_and_stops_without_writing(tmp_path):
    import fcntl

    from scripts.research.run_sibur_archive_documents import linkage_lock
    with (tmp_path/"mutation.lock").open("a") as busy:
        fcntl.flock(busy,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with linkage_lock(tmp_path,tmp_path,wait=False) as held:
            assert not held
        (tmp_path/"STOP").touch()
        with linkage_lock(tmp_path,tmp_path,wait=True) as held:
            assert not held
        (tmp_path/"STOP").unlink()
    with linkage_lock(tmp_path,tmp_path,wait=False) as held:
        assert held


def test_capture_continues_only_until_pending_bound(tmp_path, monkeypatch):
    import fcntl
    import json

    from scripts.research import run_sibur_archive_documents as m
    state={}
    root=tmp_path/"root";root.mkdir()
    out=tmp_path/"out";out.mkdir()
    repo=tmp_path/"repo";(repo/"scripts/research").mkdir(parents=True)
    monkeypatch.setattr(m,"document_link_code",lambda _: "")
    calls=[]
    monkeypatch.setattr(m,"source_refs",lambda *a: ({},set(),0))
    monkeypatch.setattr(m,"command",lambda *a: "{}")
    monkeypatch.setattr(m,"acquire",lambda *a: calls.append(state["pending_batches"]) or 100)
    monkeypatch.setattr(m,"captures",lambda *a: [{"placeholder":"test-only"}])
    monkeypatch.setattr(m.shutil,"disk_usage",lambda *a: type("Disk",(),{"free":20*1024**3})())
    def stop_at_wait(seconds):
        assert seconds==1
        (out/"STOP").touch()
    monkeypatch.setattr(m.time,"sleep",stop_at_wait)
    with (tmp_path/"mutation.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        m.run(root,tmp_path,repo,repo,out,state)
    assert calls==[1,2,3]
    assert state["pending_batches"]==3 and state["deferred_linkages"]==2
    assert state["status"]=="stopped" and not state.get("inflight")
    assert json.loads((out/"state.json").read_text())["pending_batches"]==3


def test_full_spool_sync_does_not_mark_source_drained(tmp_path, monkeypatch):
    import json

    from scripts.research import run_sibur_archive_documents as m
    root=tmp_path/"root";(root/"import").mkdir(parents=True)
    (root/"import/state.json").write_text(json.dumps({"status":"finished"}))
    out=tmp_path/"out";out.mkdir()
    repo=tmp_path/"repo";(repo/"scripts/research").mkdir(parents=True)
    monkeypatch.setattr(m,"document_link_code",lambda _: "")
    state={"pending_batches":3}
    calls=[]
    def cmd(args,*a):
        if "scripts.market_intelligence.verify_internal_runtime" in args:
            return json.dumps({"status":"pass","backup":{"sha256":"test"}})
        if "-i" in args:
            calls.append("link")
            return json.dumps({"inserted":0,"verified_links":1})
        return "{}"
    monkeypatch.setattr(m,"command",cmd)
    monkeypatch.setattr(m,"backup_ta",lambda *a: {"test":True})
    monkeypatch.setattr(m,"source_refs",lambda *a: ({},set(),0))
    monkeypatch.setattr(m,"captures",lambda *a:[{"placeholder":"test-only"}])
    monkeypatch.setattr(m.shutil,"disk_usage",lambda *a:type("Disk",(),{"free":20*1024**3})())
    def acquire(*a):
        assert state["pending_batches"]==1
        calls.append("capture")
        return 0
    monkeypatch.setattr(m,"acquire",acquire)
    m.run(root,tmp_path,repo,repo,out,state)
    assert calls==["link","link","capture"]
    assert state["status"]=="finished" and state["pending_batches"]==0
    assert state["committed_captures"]==1 and not state["inflight"]


def test_v86_gap_and_pilot_reuse(tmp_path,monkeypatch):
    import hashlib
    import json
    import zipfile

    from scripts.research import run_sibur_archive_documents as m
    folder=tmp_path/'sibur-sales-map-20261115';folder.mkdir()
    u='https://www.sibur.ru/upload/tmp/example/a/a.zip'; bad='https://www.sibur.ru/upload/tmp/example/b/b.7z'
    ref={'external_id':'A','source_sha256':'a'*64,'source_row':'1','source_url':'source'}
    gap=folder/'sibur-acquisition-gap-v86.json'
    gap.write_text(json.dumps({'rows':[{'url':u,'format':'.zip','verified_origin':True,'ids':['A'],'p0':True},{'url':bad,'format':'.7z','verified_origin':True,'ids':['B'],'p0':True}]}))
    monkeypatch.setattr(m,'GAP_SHA',hashlib.sha256(gap.read_bytes()).hexdigest())
    refs={u:[ref],bad:[ref]};requested,wanted=m.archive_gap(tmp_path,refs)
    assert wanted=={u} and requested==[{'url':u,'ids':['A'],'p0':True}]
    pilot=tmp_path/'pilot';pilot.mkdir();out=tmp_path/'out';out.mkdir()
    f=pilot/'raw.zip'
    with zipfile.ZipFile(f,'w') as z:z.writestr('a.docx','example')
    h=hashlib.sha256(f.read_bytes()).hexdigest();f=f.rename(pilot/(h+'.zip'))
    name=hashlib.sha256(u.encode()).hexdigest()+'.json'
    receipt={'url':u,'status':'captured','file':f.name,'sha256':h,'bytes':f.stat().st_size,'references':[ref]}
    (pilot/name).write_text(json.dumps(receipt));m.adopt_pilot(pilot,out,refs,wanted)
    assert (out/f.name).read_bytes()==f.read_bytes()
    assert m.captures(out,refs)[0]['references']==[ref]
    m.adopt_pilot(pilot,out,refs,wanted)
    assert m.acquire(out,refs,set(),1,m.COMPRESSED,requested,wanted)==0
