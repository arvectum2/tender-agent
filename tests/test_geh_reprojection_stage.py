import pytest

from scripts.ops import geh_reprojection_stage as m


def plan(n=3):
    return {'schema':'technical_reprojection_plan_v1','production_authorized':False,'tasks':[
        {'sha256':f'{i:064x}','prior_evidence_sha256':'f'*64,'extension':'.zip','action':'small_office_pdf',
         'entry_count':2,'declared_expanded_bytes':1000,'bytes':500} for i in range(n)]}


def test_exact_small_plan():
    p=plan();sha=p['tasks'][0]['sha256'];assert m.select_tasks(p,(sha,),m.plan_digest(p))==p['tasks'][:1]


@pytest.mark.parametrize('change',['wrong_digest','duplicate','too_many','large','nested','verified','unknown'])
def test_refuses_outside_scope(change):
    p=plan(4);requested=(p['tasks'][0]['sha256'],)
    if change=='duplicate': requested*=2
    elif change=='too_many': requested=tuple(x['sha256'] for x in p['tasks'])
    elif change=='large': p['tasks'][0]['declared_expanded_bytes']=1024**2+1
    elif change=='nested': p['tasks'][0]['action']='nested_zip_review'
    elif change=='verified': requested=(next(iter(m.VERIFIED)),);p['tasks'][0]['sha256']=requested[0]
    elif change=='unknown': requested=('f'*64,)
    with pytest.raises(ValueError):m.select_tasks(p,requested,'0'*64 if change=='wrong_digest' else m.plan_digest(p))


def test_receipt_authority_and_digest():
    t=plan()['tasks'][0];r={'schema':'technical_reprojection_review_v1','source_sha256':t['sha256'],
        'prior_evidence_sha256':t['prior_evidence_sha256'],'capture_receipt_sha256':'a'*64,
        'production_authorized':False,'lexical_hits_confirmed_scope':False,
        'candidate_evidence':{'source_sha256':t['sha256']},'before':{},'after':{}}
    assert m.verify_candidate(r,t,'a'*64)['sha256']==t['sha256']
    for change in ({'production_authorized':True},{'capture_receipt_sha256':'b'*64},{'prior_evidence_sha256':'c'*64}):
        with pytest.raises(ValueError):m.verify_candidate({**r,**change},t,'a'*64)


def test_denied_admission_no_stage(monkeypatch,tmp_path):
    p=plan();sha=p['tasks'][0]['sha256'];monkeypatch.setattr(m,'OUTPUT_ROOT',tmp_path/'not-created')
    def denied(*args):raise RuntimeError('denied')
    monkeypatch.setattr(m.host,'preflight',denied)
    with pytest.raises(RuntimeError):m.run_stage(p,(sha,),expected_plan_sha256=m.plan_digest(p),stage_id='test')
    assert not m.OUTPUT_ROOT.exists()
