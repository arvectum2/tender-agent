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
