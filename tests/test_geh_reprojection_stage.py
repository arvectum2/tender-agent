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


@pytest.mark.parametrize('fail',['none','changed_plan','child_failure'])
def test_stage_orchestration(tmp_path,monkeypatch,fail):
    import json
    from pathlib import Path

    root=tmp_path.resolve();out=root/'candidates';out.mkdir(mode=0o700)
    worker=root/'worker';worker.mkdir();(worker/'executor.lock').touch(mode=0o600)
    monkeypatch.setattr(m,'OUTPUT_ROOT',out)
    monkeypatch.setattr(m.host,'worker_dir',lambda *_:worker)
    monkeypatch.setattr(m.host,'cooperation_paths',lambda *_:())
    monkeypatch.setattr(m.host,'preflight',lambda *_:None)
    monkeypatch.setattr(m.host,'checked_head',lambda *_:None)
    import hashlib

    from scripts.ops.geh_review_inventory import metrics
    raw=b'synthetic archive';sha=hashlib.sha256(raw).hexdigest()
    (worker/'originals').mkdir();(worker/'originals'/(sha+'.zip')).write_bytes(raw)
    (worker/'capture-receipts.json').write_text('[]')
    evidence={'source_sha256':sha,'status':'partial_review','parts':[],'review':[]}
    prior=worker/(sha+'.evidence.json');prior.write_text(json.dumps(evidence))
    p=plan();p['capture_receipt_sha256']=hashlib.sha256(b'[]').hexdigest();task=p['tasks'][0]
    task.update(sha256=sha,bytes=len(raw),prior_evidence_sha256=hashlib.sha256(prior.read_bytes()).hexdigest())
    calls=[]
    def fake(args,*,fds,cwd,stdout=None):
        assert len(fds)==1
        calls.append(args[1])
        if 'plan_technical_reprojection' in args[1]:
            observed={**p,'production_authorized':True} if fail=='changed_plan' else p
            stdout.write(json.dumps(observed).encode())
        else:
            if fail=='child_failure':raise RuntimeError('child failed')
            result={'schema':'technical_reprojection_review_v1','source_sha256':sha,
                'prior_evidence_sha256':task['prior_evidence_sha256'],'capture_receipt_sha256':p['capture_receipt_sha256'],
                'production_authorized':False,'lexical_hits_confirmed_scope':False,
                'candidate_evidence':evidence,'before':metrics(evidence),'after':metrics(evidence)}
            Path(args[-1]).write_text(json.dumps(result))
    monkeypatch.setattr(m,'run_child',fake)
    kwargs={'expected_plan_sha256':m.plan_digest(p),'stage_id':'first'}
    if fail=='none':
        r=m.run_stage(p,(sha,),**kwargs);assert r['status']=='review_only' and len(calls)==2
        assert not (out/'first/inflight.json').exists()
        with pytest.raises(ValueError,match='already reviewed'):
            m.run_stage(p,(sha,),**{**kwargs,'stage_id':'another'})
        receipt=out/'first/receipt.json';r=json.loads(receipt.read_text());r['results']=[];receipt.write_text(json.dumps(r))
        with pytest.raises(ValueError):
            m.run_stage(p,(sha,),**{**kwargs,'stage_id':'tampered'})
        assert len(calls)==2 and not (out/'tampered').exists()
    else:
        with pytest.raises((ValueError,RuntimeError)):m.run_stage(p,(sha,),**kwargs)
        assert (out/'first/inflight.json').exists() and not (out/'first/receipt.json').exists()
        with pytest.raises(ValueError,match='unreconciled'):
            m.run_stage(p,(sha,),**{**kwargs,'stage_id':'another'})


def test_boolean_size_is_not_a_byte_count():
    p=plan();t=p['tasks'][0];t['bytes']=True
    with pytest.raises(ValueError):
        m.select_tasks(p,(t['sha256'],),m.plan_digest(p))
