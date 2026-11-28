import hashlib
import io
import json
import zipfile

import pytest

from scripts.research.review_technical_reprojection import compare


@pytest.fixture
def saved(tmp_path):
    out=tmp_path/'live'; (out/'originals').mkdir(parents=True)
    inner=io.BytesIO()
    with zipfile.ZipFile(inner,'w') as z:
        z.writestr('word/document.xml','<document><p><t>УКРМ</t></p></document>')
    raw=io.BytesIO()
    with zipfile.ZipFile(raw,'w') as z:
        z.writestr('legacy.doc',inner.getvalue())
    data=raw.getvalue();sha=hashlib.sha256(data).hexdigest();name=sha+'.zip'
    (out/'originals'/name).write_bytes(data)
    (out/'capture-receipts.json').write_text(json.dumps([{'capture_status':'captured','sha256':sha,'file':name,'bytes':len(data)}]))
    (out/(sha+'.evidence.json')).write_text(json.dumps({'source_sha256':sha,'status':'partial_review','parts':[],'review':[{'reason':'unsupported or oversized member'}]}))
    return out,sha


def test_reproject_mislabeled_office_without_live_write(saved):
    out,sha=saved;before={p:p.read_bytes() for p in out.rglob('*') if p.is_file()}
    r=compare(out,sha)
    assert r['before']['review']==1 and r['after']['status']=='extracted'
    assert r['after']['parts']==1 and r['after']['lexical_hits']>0
    assert r['production_authorized'] is False
    assert before=={p:p.read_bytes() for p in out.rglob('*') if p.is_file()}


@pytest.mark.parametrize('target',['original','evidence','receipt'])
def test_changed_source_rejected(saved,target):
    out,sha=saved
    if target=='original':(out/'originals'/(sha+'.zip')).write_bytes(b'changed')
    elif target=='evidence':(out/(sha+'.evidence.json')).write_text('{"source_sha256":"wrong"}')
    else:(out/'capture-receipts.json').write_text('[]')
    with pytest.raises(ValueError):compare(out,sha)


def test_concurrent_change_blocks_result(saved):
    out,sha=saved
    def fake(*args):
        (out/'capture-receipts.json').write_text('[]')
        return {'source_sha256':sha}
    with pytest.raises(ValueError,match='changed during'):compare(out,sha,extractor=fake)
