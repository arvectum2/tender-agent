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
