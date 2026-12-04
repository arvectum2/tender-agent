import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from scripts.research import compare_sibur_queue_plans as m


def test_snapshot_replays_exact_bytes_and_rejects_new_paths(tmp_path):
    p=tmp_path/'a.json';p.write_bytes(b'{"x": 1}\r\n');s=m.Snapshot(tmp_path);f=s.path(p)
    assert f.read_text()=='{"x": 1}\n'
    assert list(s.path(tmp_path).glob('*.json'))==[f]
    assert f.stat().st_size==10
    s.replay=True;p.write_bytes(b'changed');q=tmp_path/'b.json';q.write_text('new')
    assert f.read_bytes()==b'{"x": 1}\r\n' and list(s.path(tmp_path).glob('*.json'))==[f]
    with pytest.raises(ValueError,match='uncaptured'):s.path(q).read_bytes()
    with pytest.raises(ValueError,match='scope'):s.path(tmp_path.parent/'x').read_bytes()
    with pytest.raises(ValueError,match='binary read'):f.open('wb')


def test_snapshot_bounds_and_symlink(tmp_path):
    p=tmp_path/'a';p.write_bytes(b'abc');q=tmp_path/'b';q.symlink_to(p)
    s=m.Snapshot(tmp_path,max_bytes=2)
    with pytest.raises(ValueError,match='bound'):s.path(p).read_bytes()
    with pytest.raises(ValueError,match='regular'):s.path(q).read_bytes()


def test_actual_pinned_planners_same_full_plan(tmp_path, monkeypatch):
    # CI uses a shallow checkout. Test only: supply byte-exact historical
    # Git blobs, not a rewritten baseline or a runtime fallback.
    pins = {'2af672dcdc3970ff78634aa4c8326422e3385aad': {'run_sibur_archive_members': '68b773945eeeb2b2ca77c0392e5a12d1de0587e56b0a40123ce747bcb2064100', 'prepare_sibur_member_index': '1cee533069c4cdaa447d7c8b6e38367e73782af9ddd3d16d2e1ebf7930c4e65e'}, 'e179fc6cec280b44ecbc2081661785fded52194d': {'run_sibur_archive_members': 'fa4f26271746ca3e5fa57ec7fc18c44e5f5b95bab74e4e4a685791ce64f9ab76', 'prepare_sibur_member_index': 'ac3fd9863fbc007943f51dea3b6900306a9860ff42ebe58f2c40439d97ed5a32'}}
    fixtures = Path(__file__).parent / "fixtures" / "sibur_pinned_planners"
    real = m.subprocess.check_output

    def pinned_show(args, **kwargs):
        if args[:2] == ["git", "show"]:
            pin, path = args[2].split(":", 1)
            name = Path(path).stem
            assert path == f"scripts/research/{name}.py"
            raw = (fixtures / pin / (name + ".py.txt")).read_bytes()
            assert hashlib.sha256(raw).hexdigest() == pins[pin][name]
            return raw
        return real(args, **kwargs)

    monkeypatch.setattr(m.subprocess, "check_output", pinned_show)
    base=tmp_path/'sibur-archive-expansion-v86/committed-members';base.mkdir(parents=True)
    source=tmp_path/'sibur-archive-discovery/categories/documents';source.mkdir(parents=True)
    member=base/'x.docx'
    with zipfile.ZipFile(member,'w') as z:z.writestr('word/document.xml','<document/>')
    h=hashlib.sha256(member.read_bytes()).hexdigest();member=member.rename(base/(h+'.docx'))
    archive=source/'x.zip'
    with zipfile.ZipFile(archive,'w') as z:z.write(member,'тест.docx')
    ah=hashlib.sha256(archive.read_bytes()).hexdigest();archive=archive.rename(source/(ah+'.zip'))
    u='https://example.invalid/a.zip';ref={'external_id':'A','source_row':'1','source_sha256':'a'*64,'source_url':'source'}
    rc={'url':u,'bytes':archive.stat().st_size,'mime':'application/zip','file':archive.name,'status':'captured','sha256':ah,'references':[ref]}
    (source/(hashlib.sha256(u.encode()).hexdigest()+'.json')).write_text(json.dumps(rc))
    rec={'sha256':h,'file':member.name,'bytes':member.stat().st_size,'name':'тест.docx','status':'captured_member'}
    (base/(ah+'.inspection.json')).write_text(json.dumps({'archive_sha256':ah,'status':'inspected','members':[rec,rec]}))
    db=[{'external_id':'A','sha256':ah,'raw_meta':{'capture_receipts':[{k:rc[k] for k in ('url','bytes','mime','file')}|{'reference':ref}]}}]
    before={p:p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    result=m.compare(tmp_path,Path(__file__).resolve().parents[1],db,{},{},{},set(),{}, {'A':{'p0':True,'project_ids':['X']}},{'file':'priority.json','sha256':'b'*64})
    assert result['exact_ordered_bytes_equal'] and result['plan_sha256']['baseline']==result['plan_sha256']['candidate']
    assert result['counts']['verified_batch']==1 and result['counts']['new_preflight']==1
    assert result['counts']['verified_priority_tiers']=={'0':1}
    assert not result['published'] and not result['production_authorized']
    from scripts.research.prepare_sibur_member_index import build
    from scripts.research.reconcile_sibur_member_coverage import reconcile
    ledgers=[]
    def observe(groups,supported,candidates,ready,review):
        ledgers.append(reconcile(groups,supported,candidates,ready,review,index={},registry={},live_dp={},structural_reviews={},dp_reviews={},pending=set()))
    args=(base.parent,source,db,{},10)
    plain=build(*args);observed=build(*args,coverage_observer=observe)
    assert m.encoded(plain)==m.encoded(observed)
    assert len(ledgers)==1 and ledgers[0]['counts']=={'pending':1}
    assert ledgers[0]['rows'][0]['sha256']==h and ledgers[0]['unexplained']==0
    assert {p:p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}==before


def test_phase_diagnostic_survives_failure(capsys):
    def fail():raise ValueError('private detail')
    with pytest.raises(ValueError):m.phase('bounded',fail)
    captured=capsys.readouterr()
    assert captured.out=='' and json.loads(captured.err)=={'event':'phase_start','phase':'bounded'}
