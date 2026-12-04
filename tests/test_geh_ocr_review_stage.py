import hashlib
import json
from pathlib import Path

import pytest

from scripts.ops import geh_ocr_review_stage as m

SHA='a'*64
CAPTURE='b'*64
PRIOR='c'*64


def candidate():
    return {'schema':'technical_ocr_page_review_v1','source_sha256':SHA,'page':1,'pages':1,
            'capture_receipt_sha256':CAPTURE,'prior_evidence_sha256':PRIOR,'status':'needs_review',
            'production_authorized':False,'complete_extraction':False,'dpi':150,'width':100,'height':100,
            'raster_sha256':'d'*64,'raster_format':'png','engine_transport':'stdin','engine_input_sha256':'1'*64,'text_sha256':hashlib.sha256(b'400').hexdigest(),
            'engine':'tesseract 5.5.4','languages':{'rus':'e'*64,'eng':'f'*64},
            'words':[{'text':'400','confidence':90,'box':[0,0,10,10],'line':[1,1,1]}],'word_count':1,'chars':3,'low_confidence_words':0}


@pytest.mark.parametrize('change',[{'complete_extraction':True},{'production_authorized':True},
    {'source_sha256':'0'*64},{'width':999999},{'text_sha256':'0'*64},{'low_confidence_words':1}])
def test_rejects_invalid_ocr(change):
    with pytest.raises(ValueError):m.verify_result({**candidate(),**change},SHA,1,CAPTURE,PRIOR)


def test_admission_and_exclusive_receipt(tmp_path,monkeypatch):
    out=tmp_path.resolve()/'ocr';out.mkdir(mode=0o700);worker=tmp_path.resolve()/'worker';worker.mkdir();(worker/'executor.lock').touch(mode=0o600)
    monkeypatch.setattr(m,'OUTPUT_ROOT',out)
    monkeypatch.setattr(m.host,'worker_dir',lambda *_:worker)
    monkeypatch.setattr(m.host,'cooperation_paths',lambda *_:())
    monkeypatch.setattr(m.host,'checked_head',lambda *_:None)
    def denied(*args):raise RuntimeError('denied')
    monkeypatch.setattr(m.host,'preflight',denied)
    kw={'sha':SHA,'page':1,'capture_sha':CAPTURE,'prior_sha':PRIOR,'stage_id':'stage'}
    with pytest.raises(RuntimeError):m.run_stage(**kw)
    assert not list(out.iterdir())
    monkeypatch.setattr(m.host,'preflight',lambda *_:None)
    def child(args,*,fds,cwd):
        assert len(fds)==1
        assert args[-6:-2]==['--raster-format','png','--engine-transport','stdin']
        Path(args[-1]).write_text(json.dumps(candidate()))
    monkeypatch.setattr(m.offline,'run_child',child)
    r=m.run_stage(**kw);assert r['status']=='review_only' and r['chars']==3 and r['index_authorized'] is False and r['quality_status']=='human_review_required'
    assert not (out/'stage/inflight.json').exists()
    with pytest.raises(ValueError,match='already reviewed'):m.run_stage(**{**kw,'stage_id':'second'})


@pytest.mark.parametrize('change',[{'raster_format':'ppm'},{'engine_transport':'file'},{'engine_input_sha256':'bad'},{'engine':'unknown'},{'languages':{'rus':'e'*64}},
    {'words':[{'text':'400','confidence':float('nan'),'box':[0,0,10,10],'line':[1,1,1]}]},
    {'words':[{'text':'400','confidence':90,'box':[99,0,10,10],'line':[1,1,1]}]}])
def test_rejects_missing_or_invalid_word_provenance(change):
    with pytest.raises(ValueError):m.verify_result({**candidate(),**change},SHA,1,CAPTURE,PRIOR)


@pytest.fixture
def retired(tmp_path,monkeypatch):
    from scripts.ops import geh_ocr_reconciliation as rec

    out=tmp_path.resolve()/'ocr';out.mkdir(mode=0o700);old=out/'old';old.mkdir(mode=0o700)
    worker=tmp_path.resolve()/'worker';worker.mkdir();(worker/'executor.lock').touch(mode=0o600)
    monkeypatch.setattr(m,'OUTPUT_ROOT',out);monkeypatch.setattr(m.host,'worker_dir',lambda *_:worker)
    monkeypatch.setattr(m.host,'cooperation_paths',lambda *_:());monkeypatch.setattr(m.host,'checked_head',lambda *_:None)
    monkeypatch.setattr(m.host,'preflight',lambda *_:None)
    marker=old/'inflight.json';m.host._write_new(marker,{'source_sha256':SHA,'page':1,'capture_receipt_sha256':CAPTURE,
        'prior_evidence_sha256':PRIOR,'research_sha':'d'*40,'production_authorized':False})
    identity={'stage_id':'old','marker_sha':hashlib.sha256(marker.read_bytes()).hexdigest(),'source_sha':SHA,
              'page':1,'capture_sha':CAPTURE,'prior_sha':PRIOR,'research_sha':'d'*40}
    p=rec.prepare_unpublished(out,**identity);digest=rec.canonical_sha(p)
    rec.retire_unpublished(out,proposal_sha=digest,decision={'schema':'geh_ocr_retirement_decision_v1',
        'proposal_sha256':digest,'decision':'retire_unpublished_preserve_marker','approval_ref_sha256':'f'*64},**identity)
    decision={'schema':'geh_ocr_retry_decision_v1','decision':'one_review_attempt','old_stage_id':'old',
        'retirement_sha256':hashlib.sha256((old/'retirement.json').read_bytes()).hexdigest(),'new_stage_id':'new',
        'source_sha256':SHA,'page':1,'capture_receipt_sha256':CAPTURE,'prior_evidence_sha256':PRIOR,
        'research_sha':m.OCR_SHA,'approval_ref_sha256':'e'*64}
    kw={'sha':SHA,'page':1,'capture_sha':CAPTURE,'prior_sha':PRIOR,'stage_id':'new'}
    return out,old,marker,decision,kw


def test_retry_once_preserves_old_marker(retired,monkeypatch):
    out,old,marker,decision,kw=retired;before=marker.read_bytes();calls=[]
    def child(args,*,fds,cwd):
        assert (old/'retry-claim.json').exists() and len(fds)==1
        calls.append(1);m.host._write_new(Path(args[-1]),candidate())
    monkeypatch.setattr(m.offline,'run_child',child)
    with pytest.raises(ValueError,match='unreconciled'):m.run_stage(**kw)
    r=m.run_stage(**kw,retry_decision=decision)
    assert r['retry_claim_sha256'] and r['index_authorized'] is False and calls==[1]
    assert marker.read_bytes()==before and (out/'new/receipt.json').exists()
    with pytest.raises(ValueError):m.run_stage(**{**kw,'stage_id':'another'},retry_decision={**decision,'new_stage_id':'another'})
    assert calls==[1] and not (out/'another').exists()


@pytest.mark.parametrize('change',[{'approval_ref_sha256':'f'*64},{'new_stage_id':'other'}, {'retirement_sha256':'0'*64},
    {'page':True},{'research_sha':'0'*40},{'source_sha256':'0'*64},{'decision':'automatic'}])
def test_retry_refuses_mismatched_decision(retired,change):
    out,old,_marker,decision,kw=retired
    with pytest.raises(ValueError):m.run_stage(**kw,retry_decision={**decision,**change})
    assert not (old/'retry-claim.json').exists() and not (out/'new').exists()


def test_retry_failure_consumes_attempt(retired,monkeypatch):
    out,old,marker,decision,kw=retired;before=marker.read_bytes();calls=[]
    def child(*args,**kwargs):
        calls.append(1);raise RuntimeError('synthetic interrupted child')
    monkeypatch.setattr(m.offline,'run_child',child)
    with pytest.raises(RuntimeError,match='interrupted'):m.run_stage(**kw,retry_decision=decision)
    assert (old/'retry-claim.json').exists() and (out/'new/inflight.json').exists()
    assert marker.read_bytes()==before
    with pytest.raises(ValueError):m.run_stage(**kw,retry_decision=decision)
    assert calls==[1]


@pytest.mark.parametrize('change',[{'page':True},{'pages':1.5},{'dpi':150.0},{'word_count':True},{'chars':3.0},{'low_confidence_words':False}])
def test_ocr_counts_require_exact_integers(change):
    with pytest.raises(ValueError):
        m.verify_result({**candidate(),**change},SHA,1,CAPTURE,PRIOR)


@pytest.mark.parametrize('damage',['none','marker','claim','retirement','candidate','receipt','inflight','receipt_type','claim_mode'])
def test_completed_retry_history_does_not_block_unrelated_page(retired,monkeypatch,damage):
    out,old,marker,decision,kw=retired
    calls=[]
    def child(args,*,fds,cwd):
        calls.append(1)
        result=candidate()
        result['source_sha256']=args[args.index('--sha256')+1]
        m.host._write_new(Path(args[-1]),result)
    monkeypatch.setattr(m.offline,'run_child',child)
    m.run_stage(**kw,retry_decision=decision)
    before=marker.read_bytes()
    if damage=='marker':
        marker.write_bytes(before+b' ')
    elif damage in ('claim','retirement','receipt','candidate'):
        path={'claim':old/'retry-claim.json','retirement':old/'retirement.json',
              'receipt':out/'new/receipt.json','candidate':out/'new/candidate.json'}[damage]
        r=json.loads(path.read_text())
        if damage=='candidate':
            r['engine_input_sha256']='2'*64
        elif damage=='receipt':
            r['retry_claim_sha256']='0'*64
        else:
            r['production_authorized']=True
        path.write_text(json.dumps(r))
    elif damage=='inflight':
        (out/'new/inflight.json').touch()
    elif damage=='receipt_type':
        path=out/'new/receipt.json';r=json.loads(path.read_text());r['page']=True;path.write_text(json.dumps(r))
    elif damage=='claim_mode':
        (old/'retry-claim.json').chmod(0o644)
    other={**kw,'sha':'2'*64,'stage_id':'unrelated'}
    if damage=='none':
        r=m.run_stage(**other)
        assert r['source_sha256']=='2'*64 and calls==[1,1]
        assert marker.read_bytes()==before
        with pytest.raises(ValueError):
            m.run_stage(**{**kw,'stage_id':'duplicate'})
    else:
        with pytest.raises(ValueError):
            m.run_stage(**other)
        assert calls==[1] and not (out/'unrelated').exists()


@pytest.mark.parametrize('damage',['none','missing','extra','authority','digest','type','orphan_claim','duplicate'])
def test_ordinary_history_validated_before_child(tmp_path,monkeypatch,damage):
    out=tmp_path.resolve()/'ocr';out.mkdir(mode=0o700);worker=tmp_path.resolve()/'worker';worker.mkdir();(worker/'executor.lock').touch(mode=0o600)
    monkeypatch.setattr(m,'OUTPUT_ROOT',out)
    monkeypatch.setattr(m.host,'worker_dir',lambda *_:worker)
    monkeypatch.setattr(m.host,'cooperation_paths',lambda *_:())
    monkeypatch.setattr(m.host,'checked_head',lambda *_:None)
    monkeypatch.setattr(m.host,'preflight',lambda *_:None)
    calls=[]
    def child(args,*,fds,cwd):
        calls.append(1);r=candidate();r['source_sha256']=args[args.index('--sha256')+1];m.host._write_new(Path(args[-1]),r)
    monkeypatch.setattr(m.offline,'run_child',child)
    kw={'sha':SHA,'page':1,'capture_sha':CAPTURE,'prior_sha':PRIOR,'stage_id':'first'}
    m.run_stage(**kw)
    old=out/'first';p=old/'receipt.json';r=json.loads(p.read_text())
    if damage=='missing':(old/'candidate.json').unlink()
    elif damage=='extra':(old/'extra').touch()
    elif damage=='authority':r['index_authorized']=True
    elif damage=='digest':r['candidate_sha256']='0'*64
    elif damage=='type':r['page']=True
    elif damage=='orphan_claim':r['retry_claim_sha256']='0'*64
    elif damage=='duplicate':
        duplicate=out/'duplicate';duplicate.mkdir(mode=0o700)
        for f in old.iterdir():(duplicate/f.name).write_bytes(f.read_bytes())
    p.write_text(json.dumps(r))
    other={**kw,'sha':'2'*64,'stage_id':'other'}
    if damage=='none':
        assert m.run_stage(**other)['source_sha256']=='2'*64 and calls==[1,1]
    else:
        with pytest.raises(ValueError):m.run_stage(**other)
        assert calls==[1] and not (out/'other').exists()
