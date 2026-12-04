import json

from scripts.research.run_sibur_archive_import import next_batch


def test_ready_pages_batched_and_partial_flushed(tmp_path):
    folder=tmp_path/"107"
    folder.mkdir()
    for i in range(1,27):
        (folder/f"p{i:05d}.json").write_text("{}")
    (tmp_path/"state.json").write_text(json.dumps({"107":{"status":"capturing"}}))
    assert next_batch(tmp_path,{},True)==("107",list(range(1,26)))
    assert next_batch(tmp_path,{"107":25},True) is None
    assert next_batch(tmp_path,{"107":25},False)==("107",[26])


def test_gap_not_skipped(tmp_path):
    p=tmp_path/"108"
    p.mkdir()
    (p/"p00002.json").write_text("{}")
    assert next_batch(tmp_path,{},False) is None

def test_maximal_contiguous_prefix_under_both_budgets(tmp_path, monkeypatch):
    import base64

    import pytest

    from scripts.research import run_sibur_archive_import as m
    monkeypatch.setattr(m,"read_archive_original",lambda root,cat,n: ({"page":n},b"x"*10))
    monkeypatch.setattr(m,"project_archive",lambda entries: {"pages":[e["receipt"]["page"] for e in entries]})
    monkeypatch.setattr(m,"MAX_IMPORT_RAW",20)
    pages,payload,originals,wire=m.prepare_bounded_batch(tmp_path,"107",[1,2,3])
    assert pages==[1,2] and payload["pages"]==pages
    assert sum(len(base64.b64decode(e["raw_b64"])) for e in originals)==20
    monkeypatch.setattr(m,"MAX_IMPORT_WIRE",len(wire)-1)
    assert m.prepare_bounded_batch(tmp_path,"107",[1,2,3])[0]==[1]
    assert m.prepare_bounded_batch(tmp_path,"107",[3])[0]==[3]
    with pytest.raises(ValueError,match="contiguous"):
        m.prepare_bounded_batch(tmp_path,"107",[1,3])
    monkeypatch.setattr(m,"MAX_IMPORT_RAW",9)
    with pytest.raises(ValueError,match="first archive page"):
        m.prepare_bounded_batch(tmp_path,"107",[1,2])


def _grant(root, category, pages, originals, wire, /, **changes):
    import base64
    import hashlib
    from datetime import UTC, datetime, timedelta

    from scripts.research import run_sibur_archive_import as m
    grant={"schema":"sibur_original_transfer_grant_v1","recipient":m.API,
           "purpose":"local_archive_projection_replay","category":category,"pages":pages,
           "wire_sha256":hashlib.sha256(wire).hexdigest(),
           "max_total_raw_bytes":2*sum(len(base64.b64decode(x["raw_b64"])) for x in originals),
           "max_total_wire_bytes":2*len(wire),
           "expires_at":(datetime.now(UTC)+timedelta(minutes=5)).isoformat()}|changes
    path=root/"synthetic-grant.json"
    raw=json.dumps(grant).encode();path.write_bytes(raw)
    return path,hashlib.sha256(raw).hexdigest()


def test_original_transfer_grant_strict_scope(tmp_path):
    import pytest

    from scripts.research import run_sibur_archive_import as m
    from tests.test_sibur_archive_parser import archive_source_fixture
    root=tmp_path.resolve();folder=root/"107";folder.mkdir()
    archive_source_fixture(folder)
    pages,payload,originals,wire=m.prepare_bounded_batch(root,"107",[1])
    args={"category":"107","pages":pages,"originals":originals,"wire":wire}
    assert "PRIVATE" not in json.dumps(payload)
    with pytest.raises(ValueError,match="approval required"):
        m.require_original_transfer(None,None,**args)
    for change in (
        {"recipient":"other"}, {"purpose":"other"}, {"category":"108"},
        {"pages":[True]}, {"pages":[2]}, {"wire_sha256":"0"*64},
        {"max_total_raw_bytes":True}, {"max_total_wire_bytes":len(wire)},
        {"expires_at":"2000-01-01T00:00:00+00:00"}, {"expires_at":"2099-01-01"},
        {"unexpected":True},
    ):
        path,pin=_grant(root,"107",pages,originals,wire,**change)
        with pytest.raises(ValueError,match="grant"):
            m.require_original_transfer(path,pin,**args)
    path,pin=_grant(root,"107",pages,originals,wire)
    assert m.require_original_transfer(path,pin,**args)==pin
    path.write_bytes(path.read_bytes()+b" ")
    with pytest.raises(ValueError,match="digest"):
        m.require_original_transfer(path,pin,**args)


def test_dispatch_denied_without_grant_and_rechecked_before_replay(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import pytest

    from scripts.research import run_sibur_archive_import as m
    from tests.test_sibur_archive_parser import archive_source_fixture
    root=tmp_path.resolve();folder=root/"107";folder.mkdir();archive_source_fixture(folder)
    out=root/"import";out.mkdir();runtime=root/"runtime";runtime.mkdir()
    monkeypatch.setattr(m,"db_code",lambda _: "synthetic")
    monkeypatch.setattr(m,"running",lambda _:False)
    monkeypatch.setattr(m.shutil,"disk_usage",lambda _:SimpleNamespace(free=30*1024**3))
    monkeypatch.setattr(m,"backup_ta",lambda _:{"sha256":"synthetic"})
    calls=[]
    def command(args,*rest):
        calls.append(args)
        if "verify_internal_runtime" in str(args):
            return b'{"status":"pass","backup":{"sha256":"synthetic"}}'
        if args[:2]==["docker","exec"]:
            path.unlink()
            return b'{"inserted":1,"after":1,"existing_changed":0}'
        return b"{}"
    monkeypatch.setattr(m,"command",command)
    state={"status":"new","cursors":{}}
    with pytest.raises(ValueError,match="approval required"):
        m.run(root,runtime,root,root,out,state)
    assert not calls and not state.get("inflight")
    pages,_,originals,wire=m.prepare_bounded_batch(root,"107",[1])
    path,pin=_grant(root,"107",pages,originals,wire)
    with pytest.raises(ValueError,match="grant"):
        m.run(root,runtime,root,root,out,state,grant_path=path,grant_sha256=pin)
    assert sum(a[:2]==["docker","exec"] for a in calls)==1
    assert state["inflight"] is True and not state["cursors"]

def test_approved_batch_advances_cursor_after_two_transmissions(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from scripts.research import run_sibur_archive_import as m
    from tests.test_sibur_archive_parser import archive_source_fixture

    root=tmp_path.resolve();folder=root/"107";folder.mkdir();archive_source_fixture(folder)
    out=root/"import";out.mkdir();runtime=root/"runtime";runtime.mkdir()
    pages,_,originals,wire=m.prepare_bounded_batch(root,"107",[1])
    path,pin=_grant(root,"107",pages,originals,wire)
    monkeypatch.setattr(m,"db_code",lambda _: "synthetic")
    monkeypatch.setattr(m,"running",lambda _:False)
    monkeypatch.setattr(m.shutil,"disk_usage",lambda _:SimpleNamespace(free=30*1024**3))
    monkeypatch.setattr(m,"backup_ta",lambda _:{"sha256":"synthetic"})
    sent=[]
    def command(args,*rest):
        if "verify_internal_runtime" in str(args):
            return b'{"status":"pass","backup":{"sha256":"synthetic"}}'
        if args[:2]==["docker","exec"]:
            assert rest[-1]==wire
            sent.append(rest[-1])
            return (b'{"inserted":1,"after":1,"existing_changed":0}' if len(sent)==1
                    else b'{"inserted":0,"before":1,"after":1,"existing_changed":0}')
        return b"{}"
    monkeypatch.setattr(m,"command",command)
    state={"status":"new","cursors":{}}
    m.run(root,runtime,root,root,out,state,grant_path=path,grant_sha256=pin)
    assert sent==[wire,wire]
    assert state["cursors"]=={"107":1} and state["inflight"] is False
    assert state["status"]=="finished"
    assert state["original_transfer_grant_sha256"]==pin
    for receipt in out.glob("*.json"):
        assert "PRIVATE" not in receipt.read_text()
