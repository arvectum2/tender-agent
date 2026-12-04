import hashlib
import json

import pytest

from scripts.ops import geh_reprojection_stage as stage
from scripts.ops import geh_review_inventory as m


def digest(raw):return hashlib.sha256(raw).hexdigest()


def put(path,value):
    path.write_text(json.dumps(value));return digest(path.read_bytes())


@pytest.fixture
def saved(tmp_path):
    root=tmp_path.resolve()/'candidates';root.mkdir(mode=0o700)
    src=tmp_path.resolve()/'source';src.mkdir();(src/'originals').mkdir()
    raw=b'fixture';sha=digest(raw);(src/'originals'/(sha+'.zip')).write_bytes(raw)
    capture=put(src/'capture-receipts.json',[])
    evidence={'source_sha256':sha,'status':'partial_review','parts':[],'review':[{'reason':'fixture'}]}
    prior=put(src/(sha+'.evidence.json'),evidence)
    task={'sha256':sha,'prior_evidence_sha256':prior,'extension':'.zip','action':'small_office_pdf','entry_count':1,'declared_expanded_bytes':10,'bytes':len(raw)}
    plan={'schema':'technical_reprojection_plan_v1','production_authorized':False,'capture_receipt_sha256':capture,'tasks':[task]}
    plan_sha=stage.plan_digest(plan)
    out=root/'stage';out.mkdir(mode=0o700);put(out/'observed-plan.json',plan)
    current={**evidence,'status':'extracted','parts':[{'chars':4,'matches':{}}],'review':[]}
    candidate={'schema':'technical_reprojection_review_v1','source_sha256':sha,'prior_evidence_sha256':prior,'capture_receipt_sha256':capture,'production_authorized':False,'lexical_hits_confirmed_scope':False,'candidate_evidence':current,'before':m.metrics(evidence),'after':m.metrics(current)}
    candidate_sha=put(out/(sha+'.json'),candidate)
    put(out/'receipt.json',{'status':'review_only','production_authorized':False,'research_sha':stage.REVIEW_SHA,'plan_sha256':plan_sha,'results':[{'sha256':sha,'before':candidate['before'],'after':candidate['after'],'candidate_sha256':candidate_sha}]})
    return root,src,out,sha,{'expected_plan_sha':plan_sha,'expected_capture_sha':capture}


def test_actual_candidate_reconciles_without_writes(saved):
    root,src,_out,sha,kw=saved
    paths=[p for parent in (root,src) for p in parent.rglob('*') if p.is_file()];before={p:p.read_bytes() for p in paths}
    r=m.reconcile(root,src,**kw)
    assert r['verified_candidates'][0]['sha256']==sha and r['next_small']==[]
    assert r['production_authorized'] is False and before=={p:p.read_bytes() for p in paths}


@pytest.mark.parametrize('change',['inflight','extra','source','prior','metrics','capture','plan'])
def test_reconcile_fails_closed(saved,change):
    root,src,out,sha,kw=saved
    if change=='inflight':(out/'inflight.json').touch()
    elif change=='extra':(out/'extra').touch()
    elif change=='source':(src/'originals'/(sha+'.zip')).write_bytes(b'wrong')
    elif change=='prior':(src/(sha+'.evidence.json')).write_text('{}')
    elif change=='capture':(src/'capture-receipts.json').write_text('[1]')
    elif change=='plan':(out/'observed-plan.json').write_text('{}')
    else:
        p=out/(sha+'.json');r=json.loads(p.read_text());r['candidate_evidence']['parts'][0]['chars']=5;put(p,r)
    with pytest.raises(ValueError):m.reconcile(root,src,**kw)


def test_equal_metrics_changed_candidate_is_rejected(saved):
    root,src,out,sha,kw=saved
    candidate_path=out/(sha+'.json')
    candidate=json.loads(candidate_path.read_text())
    receipt_path=out/'receipt.json'
    receipt=json.loads(receipt_path.read_text())
    receipt['results'][0]['candidate_sha256']=digest(candidate_path.read_bytes())
    put(receipt_path,receipt)
    candidate['candidate_evidence']['parts'][0]['text_sha256']='e'*64
    put(candidate_path,candidate)
    with pytest.raises(ValueError):
        m.reconcile(root,src,**kw)

def test_historical_receipt_without_candidate_sha_requires_reconciliation(saved):
    root,src,out,_sha,kw=saved
    path=out/'receipt.json'
    receipt=json.loads(path.read_text());receipt['results'][0].pop('candidate_sha256');put(path,receipt)
    with pytest.raises(ValueError):
        m.reconcile(root,src,**kw)
