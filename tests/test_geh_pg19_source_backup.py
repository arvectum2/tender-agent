import hashlib
import json
from types import SimpleNamespace

import pytest
from scripts.research import geh_ta_backup as b

ROW = ["arvectum_local","arvectum","42",190000,False,"1234567890123456789"]
TOC = b";     dbname: arvectum_local\n1; 1259 42 TABLE public procurement_tenders arvectum\n2; 0 42 TABLE DATA public procurement_tenders arvectum\n"


def test_binding_requires_private_exact_pin(tmp_path):
    f=tmp_path/"binding.json"
    v={"schema":"ta.geh-source-db-binding/1","database":"arvectum_local","role":"arvectum","database_oid":"42","system_identifier":ROW[-1],"server_major":19,"primary":True,"api_container":b.API,"db_container":b.DB}
    raw=json.dumps(v).encode();f.write_bytes(raw);f.chmod(0o600)
    admitted=b.load_binding(f,hashlib.sha256(raw).hexdigest())
    admitted.admit(ROW)
    for changed in (["postgres",*ROW[1:]],ROW[:2]+["99"]+ROW[3:],ROW[:3]+[180000]+ROW[4:],ROW[:4]+[True]+ROW[5:],ROW[:-1]+["999"]):
        with pytest.raises(RuntimeError):admitted.admit(changed)
    with pytest.raises(ValueError):b.load_binding(f,"0"*64)
    f.chmod(0o644)
    with pytest.raises(ValueError):b.load_binding(f,hashlib.sha256(raw).hexdigest())


def test_api_and_db_independent_readback(monkeypatch):
    binding=b.SourceBinding("42",ROW[-1],"a"*64);calls=[]
    def read(args,**kw):
        calls.append(args);return json.dumps(ROW).encode()
    monkeypatch.setattr(b,"_read",read);b.verify_source(binding)
    assert calls[0][2]==b.API and calls[1][2]==b.DB and "-d" in calls[1] and b.DATABASE in calls[1]
    monkeypatch.setattr(b,"_read",lambda args,**kw:json.dumps(ROW if args[2]==b.API else ROW[:-1]+["9"]).encode())
    with pytest.raises(RuntimeError):b.verify_source(binding)


@pytest.mark.parametrize("bad",[TOC.replace(b"arvectum_local",b"postgres"),TOC.split(b"2;")[0],TOC.replace(b"procurement_tenders",b"other"),TOC+b"; dbname: arvectum_local\n"])
def test_archive_rejects_wrong_db_or_missing_table(bad):
    with pytest.raises(RuntimeError):b.verify_archive_listing(bad)


def test_dump_exact_source_and_preserve_failed_partial(tmp_path,monkeypatch):
    tmp_path.chmod(0o700);binding=b.SourceBinding("42",ROW[-1],"a"*64);checks=[];calls=[]
    monkeypatch.setattr(b,"verify_source",lambda p:checks.append(p))
    def fake(args,**kw):
        calls.append(args)
        if "pg_dump" in args:
            kw["stdout"].write(b"synthetic archive")
            return SimpleNamespace(returncode=0)
        return SimpleNamespace(returncode=0,stdout=TOC)
    monkeypatch.setattr(b.subprocess,"run",fake)
    result=b.backup_ta_source(tmp_path,binding)
    assert checks==[binding,binding,binding] and calls[0]==["docker","exec",b.DB,"pg_dump","-Fc","-U",b.ROLE,"-d",b.DATABASE,"--no-owner","--no-acl"]
    assert (tmp_path/result["file"]).read_bytes()==b"synthetic archive" and not list(tmp_path.glob("*.partial"))
    def wrong(args,**kw):
        if "pg_dump" in args:return fake(args,**kw)
        return SimpleNamespace(returncode=0,stdout=TOC.replace(b"arvectum_local",b"postgres"))
    monkeypatch.setattr(b.subprocess,"run",wrong)
    with pytest.raises(RuntimeError):b.backup_ta_source(tmp_path,binding)
    assert len(list(tmp_path.glob("*.partial")))==1 and len(list(tmp_path.glob("*.dump")))==1


def test_same_qualified_ingest_transaction_cannot_reconnect_to_other_database():
    from scripts.research.import_gpb_geh_snapshots import admit_bound_transaction
    binding=b.SourceBinding("42",ROW[-1],"a"*64)
    class Session:
        def __init__(self,row):self.row=row
        def execute(self,statement):
            assert "pg_control_system" in str(statement)
            return SimpleNamespace(one=lambda:tuple(self.row))
    admit_bound_transaction(Session(ROW),binding.transaction_claim())
    for bad in (["postgres",*ROW[1:]],ROW[:-1]+["9"],ROW[:4]+[True]+ROW[5:]):
        with pytest.raises(ValueError):admit_bound_transaction(Session(bad),binding.transaction_claim())
