import hashlib
import json

import pytest

from scripts.ops import geh_ocr_reconciliation as m


@pytest.fixture
def old(tmp_path):
    root=tmp_path/'root';root.mkdir(mode=0o700);stage=root/'old';stage.mkdir(mode=0o700)
    d={'source_sha256':'a'*64,'page':1,'capture_receipt_sha256':'b'*64,'prior_evidence_sha256':'c'*64,
       'research_sha':'d'*40,'production_authorized':False}
    p=stage/'inflight.json';p.write_text(json.dumps(d));p.chmod(0o600)
    kw={'stage_id':'old','marker_sha':hashlib.sha256(p.read_bytes()).hexdigest(),
        'source_sha':'a'*64,'page':1,'capture_sha':'b'*64,'prior_sha':'c'*64,'research_sha':'d'*40}
    return root,stage,p,kw


def test_non_authorizing(old):
    root,stage,p,kw=old;before=p.read_bytes();d=m.prepare_unpublished(root,**kw)
    assert d['retry_authorized'] is False and d['index_authorized'] is False
    assert d['historical_exit_verified'] is False and d['marker_preserved'] is True
    assert d['status']=='retirement_decision_required' and p.read_bytes()==before
    assert list(stage.iterdir())==[p]


@pytest.mark.parametrize('change',[{'marker_sha':'0'*64},{'source_sha':'0'*64},{'page':True},{'page':2},
    {'research_sha':'0'*40},{'capture_sha':'0'*64},{'prior_sha':'0'*64},{'stage_id':'../old'}])
def test_wrong_identity(old,change):
    root,stage,p,kw=old
    with pytest.raises(ValueError):m.prepare_unpublished(root,**{**kw,**change})
    assert list(stage.iterdir())==[p]


@pytest.mark.parametrize('filename',['candidate.json','receipt.json','reconciliation.json'])
def test_extra_evidence(old,filename):
    root,stage,_p,kw=old;(stage/filename).touch()
    with pytest.raises(ValueError,match='marker-only'):m.prepare_unpublished(root,**kw)


def test_unsafe_marker(old):
    root,_stage,p,kw=old;p.chmod(0o644)
    with pytest.raises(ValueError):m.prepare_unpublished(root,**kw)


def test_retirement_append_only_no_retry(old,monkeypatch):
    root,stage,p,kw=old;before=p.read_bytes()
    monkeypatch.setattr(m.host,'preflight',lambda *_:None)
    monkeypatch.setattr(m.host,'cooperation_paths',lambda *_:())
    worker=root/'worker';worker.mkdir();(worker/'executor.lock').touch(mode=0o600)
    monkeypatch.setattr(m.host,'worker_dir',lambda *_:worker)
    proposal=m.prepare_unpublished(root,**kw);sha=m.canonical_sha(proposal)
    decision={'schema':'geh_ocr_retirement_decision_v1','proposal_sha256':sha,'decision':'retire_unpublished_preserve_marker','approval_ref_sha256':'f'*64}
    r=m.retire_unpublished(root,proposal_sha=sha,decision=decision,**kw)
    assert r['status']=='retired_unpublished' and r['retry_authorized'] is False and r['index_authorized'] is False
    target=stage/'retirement.json';assert json.loads(target.read_text())==r and target.stat().st_mode&0o777==0o600
    saved=target.read_bytes();assert p.read_bytes()==before
    with pytest.raises(ValueError,match='marker-only'):m.retire_unpublished(root,proposal_sha=sha,decision=decision,**kw)
    assert target.read_bytes()==saved and p.read_bytes()==before


def test_retirement_denies_wrong_decision_or_gate(old,monkeypatch):
    root,stage,p,kw=old;proposal=m.prepare_unpublished(root,**kw);sha=m.canonical_sha(proposal)
    decision={'schema':'geh_ocr_retirement_decision_v1','proposal_sha256':sha,'decision':'retire_unpublished_preserve_marker','approval_ref_sha256':'f'*64}
    with pytest.raises(ValueError,match='decision'):m.retire_unpublished(root,proposal_sha=sha,decision={**decision,'decision':'retry'},**kw)
    def denied(*args):raise RuntimeError('admission denied')
    monkeypatch.setattr(m.host,'preflight',denied)
    with pytest.raises(RuntimeError,match='admission'):m.retire_unpublished(root,proposal_sha=sha,decision=decision,**kw)
    assert list(stage.iterdir())==[p]
