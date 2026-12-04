import json
import os

import pytest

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


@pytest.fixture
def synthetic_authority(tmp_path, monkeypatch):
    """Model administrator provisioning in a temporary test directory only."""
    from scripts.research import run_sibur_archive_import as m
    authority = tmp_path / "synthetic-authority"
    authority.mkdir(mode=0o700)
    ledger = authority / "consumed.log"
    ledger.touch(mode=0o600)
    monkeypatch.setattr(m, "_open_authority_dir", lambda: os.open(authority, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW))
    monkeypatch.setattr(m, "_TRUSTED_UID", os.geteuid())
    # Ordinary temporary files exercise actual flock/write/fsync behavior.
    # The kernel attribute policy is tested separately without setting flags.
    monkeypatch.setattr(m, "_ledger_file_trusted", lambda st: st.st_ino == ledger.stat().st_ino)
    monkeypatch.setattr(m, "_require_no_extended_acl", lambda fd: None)
    return authority


def _approve(authority, path, digest):
    approved = authority / (digest + ".json")
    approved.write_bytes(path.read_bytes())
    approved.chmod(0o400)
    return approved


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


def test_original_transfer_grant_strict_scope(tmp_path, synthetic_authority):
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
        _approve(synthetic_authority,path,pin)
        with pytest.raises(ValueError,match="grant"):
            m.require_original_transfer(path,pin,**args)
    path,pin=_grant(root,"107",pages,originals,wire)
    with pytest.raises(ValueError,match="trusted original transfer grant"):
        m.require_original_transfer(path,pin,**args)
    _approve(synthetic_authority,path,pin)
    assert m.require_original_transfer(path,pin,**args)==pin
    path.write_bytes(path.read_bytes()+b" ")
    with pytest.raises(ValueError,match="digest"):
        m.require_original_transfer(path,pin,**args)


@pytest.mark.parametrize("revoked", ["caller_grant", "trusted_approval"])
def test_dispatch_denied_without_grant_and_rechecked_before_replay(tmp_path, monkeypatch, synthetic_authority, revoked):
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
            (path if revoked=="caller_grant" else approved).unlink()
            return b'{"inserted":1,"after":1,"existing_changed":0}'
        return b"{}"
    monkeypatch.setattr(m,"command",command)
    state={"status":"new","cursors":{}}
    with pytest.raises(ValueError,match="approval required"):
        m.run(root,runtime,root,root,out,state)
    assert not calls and not state.get("inflight")
    pages,_,originals,wire=m.prepare_bounded_batch(root,"107",[1])
    path,pin=_grant(root,"107",pages,originals,wire)
    approved=_approve(synthetic_authority,path,pin)
    with pytest.raises(ValueError,match="grant"):
        m.run(root,runtime,root,root,out,state,grant_path=path,grant_sha256=pin)
    assert sum(a[:2]==["docker","exec"] for a in calls)==1
    assert state["inflight"] is True and not state["cursors"]
    assert (synthetic_authority/"consumed.log").read_text()==pin+"\n"
    with pytest.raises(ValueError,match="already consumed"):
        m._transfer_ledger(pin,consume=True)

def test_approved_batch_advances_cursor_after_two_transmissions(tmp_path, monkeypatch, synthetic_authority):
    from types import SimpleNamespace

    from scripts.research import run_sibur_archive_import as m
    from tests.test_sibur_archive_parser import archive_source_fixture

    root=tmp_path.resolve();folder=root/"107";folder.mkdir();archive_source_fixture(folder)
    out=root/"import";out.mkdir();runtime=root/"runtime";runtime.mkdir()
    pages,_,originals,wire=m.prepare_bounded_batch(root,"107",[1])
    path,pin=_grant(root,"107",pages,originals,wire)
    _approve(synthetic_authority,path,pin)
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


    # Reuse from a different output/runtime directory and fresh cursor must
    # fail before any backup or dispatch, not just after a cursor advances.
    out2=root/"second-import";out2.mkdir();runtime2=root/"second-runtime";runtime2.mkdir()
    with pytest.raises(ValueError,match="already consumed"):
        m.run(root,runtime2,root,root,out2,{"status":"new","cursors":{}},grant_path=path,grant_sha256=pin)
    assert sent==[wire,wire]


def test_independent_authority_refuses_caller_controlled_directory(tmp_path, monkeypatch):
    from scripts.research import run_sibur_archive_import as m
    monkeypatch.setattr(m,"_AUTHORITY_ROOT",tmp_path)
    with pytest.raises((ValueError,OSError)):
        fd=m._open_authority_dir()
        os.close(fd)


def test_authority_refuses_writable_approval(tmp_path, synthetic_authority):
    import hashlib

    from scripts.research import run_sibur_archive_import as m
    raw=b'{"synthetic":true}'
    path=tmp_path/"grant.json";path.write_bytes(raw);pin=hashlib.sha256(raw).hexdigest()
    approved=_approve(synthetic_authority,path,pin)
    m._trusted_approval(pin,raw)
    approved.chmod(0o666)
    with pytest.raises(ValueError,match="issuer"):
        m._trusted_approval(pin,raw)


def test_consumption_is_durable_exclusive_and_fail_closed(synthetic_authority):
    from concurrent.futures import ThreadPoolExecutor

    from scripts.research import run_sibur_archive_import as m
    pin="a"*64
    def attempt():
        try:
            m._transfer_ledger(pin,consume=True)
            return True
        except ValueError as e:
            assert "already consumed" in str(e)
            return False
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sorted(pool.map(lambda _:attempt(),range(4)))==[False,False,False,True]
    ledger=synthetic_authority/"consumed.log"
    assert ledger.read_bytes()==(pin+"\n").encode()
    with pytest.raises(ValueError,match="already consumed"):
        m._transfer_ledger(pin,consume=False)
    ledger.write_bytes(b"partial")
    with pytest.raises(ValueError,match="corrupt"):
        m._transfer_ledger("b"*64,consume=True)
    ledger.unlink()
    with pytest.raises(ValueError,match="unavailable"):
        m._transfer_ledger("b"*64,consume=True)
    assert not ledger.exists()


def test_consumption_fsync_failure_never_reports_success(synthetic_authority,monkeypatch):
    from scripts.research import run_sibur_archive_import as m
    def fail(_):
        raise OSError("synthetic fsync failure")
    monkeypatch.setattr(m.os,"fsync",fail)
    with pytest.raises(ValueError,match="ledger unavailable"):
        m._transfer_ledger("c"*64,consume=True)
    assert (synthetic_authority/"consumed.log").read_text()=="c"*64+"\n"

def test_ledger_requires_administrator_and_system_append_only(monkeypatch):
    import stat
    from types import SimpleNamespace

    from scripts.research import run_sibur_archive_import as m
    monkeypatch.setattr(m, "_TRUSTED_UID", 0)
    monkeypatch.setattr(m.os, "getegid", lambda: 123)
    monkeypatch.setattr(m.os, "getgroups", lambda: [123])
    fields={"st_mode":stat.S_IFREG|0o660,"st_uid":0,"st_gid":123,"st_nlink":1,
            "st_flags":stat.SF_APPEND}
    assert m._ledger_file_trusted(SimpleNamespace(**fields))
    for change in ({"st_uid":501},{"st_mode":stat.S_IFREG|0o666},{"st_gid":124},
                   {"st_nlink":2},{"st_flags":0},{"st_mode":stat.S_IFDIR|0o660}):
        assert not m._ledger_file_trusted(SimpleNamespace(**(fields|change)))

@pytest.mark.parametrize("status", ["absent", "present", "io_error", "no_errno", "unavailable", "unsupported"])
def test_darwin_acl_adapter_fails_closed(monkeypatch, status):
    import ctypes
    import errno
    from types import SimpleNamespace

    from scripts.research import run_sibur_archive_import as m
    monkeypatch.setattr(m.sys, "platform", "linux" if status=="unsupported" else "darwin")
    freed=[]
    def acl_get(fd, kind):
        assert fd==42 and kind==0x100
        ctypes.set_errno({"absent":errno.ENOENT,"io_error":errno.EIO}.get(status,0))
        return 123 if status=="present" else None
    def library():
        if status=="unavailable":
            raise OSError("synthetic unavailable library")
        return SimpleNamespace(acl_get_fd_np=acl_get,acl_free=freed.append)
    monkeypatch.setattr(m,"_darwin_acl_library",library)
    if status=="absent":
        m._require_no_extended_acl(42)
    else:
        with pytest.raises(ValueError,match="ACL"):
            m._require_no_extended_acl(42)
    assert freed==([123] if status=="present" else [])


@pytest.mark.parametrize("target", ["root","ancestor","authority"])
def test_authority_chain_refuses_extended_acl(tmp_path, monkeypatch, target):
    from types import SimpleNamespace

    from scripts.research import run_sibur_archive_import as m
    # Model root-owned 0755 directories even though the test process owns the
    # temporary fixtures. Real opened descriptors are checked at every step.
    authority=tmp_path.resolve()/"authority";authority.mkdir()
    root_paths=[m.Path("/"),*list(reversed(authority.parents))[1:],authority]
    inodes=[p.stat().st_ino for p in root_paths]
    denied={"root":inodes[0],"ancestor":inodes[-2],"authority":inodes[-1]}[target]
    real_fstat=os.fstat
    monkeypatch.setattr(m,"_AUTHORITY_ROOT",authority)
    # Do not patch the shared os module: pytest and pathlib also use fstat.
    # Only this module receives the modeled administrator metadata.
    class AuthorityOS:
        def __getattr__(self, name):
            return getattr(os, name)

        def geteuid(self):
            return 501

        def fstat(self, fd):
            return SimpleNamespace(st_uid=0,st_mode=0o40755)

    monkeypatch.setattr(m,"os",AuthorityOS())
    seen=[]
    def check(fd):
        inode=real_fstat(fd).st_ino
        seen.append(inode)
        if inode==denied:
            raise ValueError("synthetic effective-write ACL")
    monkeypatch.setattr(m,"_require_no_extended_acl",check)
    with pytest.raises(ValueError,match="effective-write ACL"):
        m._open_authority_dir()
    assert seen[-1]==denied


@pytest.mark.parametrize("target", ["approval","ledger"])
def test_trusted_files_refuse_acl_before_use(tmp_path, synthetic_authority, monkeypatch, target):
    import hashlib

    from scripts.research import run_sibur_archive_import as m
    raw=b'{"synthetic":true}'
    path=tmp_path/"grant.json";path.write_bytes(raw);pin=hashlib.sha256(raw).hexdigest()
    approved=_approve(synthetic_authority,path,pin)
    ledger=synthetic_authority/"consumed.log"
    denied=(approved if target=="approval" else ledger).stat().st_ino
    def check(fd):
        if os.fstat(fd).st_ino==denied:
            raise ValueError("synthetic effective-write ACL")
    monkeypatch.setattr(m,"_require_no_extended_acl",check)
    with pytest.raises(ValueError,match="effective-write ACL"):
        if target=="approval":
            m._trusted_approval(pin,raw)
        else:
            m._transfer_ledger(pin,consume=True)
    assert ledger.read_bytes()==b""
