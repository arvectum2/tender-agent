"""Daily binding admission before capture and read-only source-map identity."""
import json, sys
from scripts.research import run_geh_fresh_cycle as daily
from scripts.research import ingest_verified_geh_snapshot as ingest
from scripts.research import geh_ta_backup as gate
import pytest

def test_daily_binding_failure_stops_before_capture(tmp_path, monkeypatch):
    monkeypatch.setattr(daily,'ROOT',tmp_path)
    monkeypatch.setattr(sys,'argv',['daily'])
    monkeypatch.setattr(gate,'binding_from_environment',lambda:object())
    def fail(_): raise RuntimeError('stale binding')
    monkeypatch.setattr(gate,'verify_source',fail)
    monkeypatch.setattr(daily,'cycle',lambda *a,**kw:pytest.fail('unexpected capture'))
    with pytest.raises(RuntimeError,match='stale binding'):daily.main()

def test_daily_exact_binding_then_capture(tmp_path,monkeypatch):
    monkeypatch.setattr(daily,'ROOT',tmp_path)
    monkeypatch.setattr(sys,'argv',['daily'])
    b=gate.SourceBinding('42','123456789','a'*64)
    monkeypatch.setattr(gate,'binding_from_environment',lambda:b)
    calls=[]
    monkeypatch.setattr(gate,'verify_source',lambda binding:calls.append(binding))
    monkeypatch.setattr(daily,'cycle',lambda path,**kw:calls.append(kw['importer']))
    daily.main()
    assert calls==[b,True]

def test_bound_source_map_same_connection_and_read_only(monkeypatch):
    b=gate.SourceBinding('42','123456789','a'*64)
    def cmd(args,**kw):
        assert args[:5]==['docker','exec','-i',ingest.API,'python']
        code=args[-1];compile(code,'bound source query','exec')
        assert code.index("SET TRANSACTION READ ONLY")<code.index("GEH source map database mismatch")<code.index("select external_id,content_hash")
        assert "pg_control_system()" in code
        assert json.loads(kw["input"])==b.transaction_claim()
        return b'[["synthetic","digest"]]'
    monkeypatch.setattr(ingest,'cmd',cmd)
    assert ingest.bound_ids(b)=={'synthetic':'digest'}
