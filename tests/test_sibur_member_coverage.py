import pytest
from scripts.research import reconcile_sibur_member_coverage as m

A,B,C,D,E,F,G=[c*64 for c in 'abcdef0']

def group(h,suffix='.pdf',size=1,alias=False):
    return {'sha256':h,'file':h+suffix,'bytes':size,'chains':[{'root_sha256':'1'*64,'members':[]}],'extension_alias_review':alias}

def dp(h):
    return dict(resource_id='r'+h,document_id='d'+h,canonical_uri='content-sha256://'+h,collection_id=m.COLLECTION,extraction_status='extracted',chunks=3,embeddings=3)

def test_partition_and_unknown_not_hidden():
    g={h:group(h) for h in (A,B,C,D,E)};g[F]=group(F,'.zip');g[G]=group(G,alias=True)
    r=m.reconcile(g,[g[h] for h in (A,B,C,D,E)],[g[B],g[C]], [g[B]],[],index={A:dp(A),D:dp(D)},registry={A:{'sha256':A,'dp_index':dp(A)}},live_dp={A:dp(A)|{'source_binding_verified':True}},structural_reviews={E:{'sha256':E,'reason':'invalid OOXML archive'}},dp_reviews={},pending={C})
    assert r['counts']=={'indexed':1,'pending':2,'unknown':1,'blocked':1}
    assert r['eligible']==5 and r['observed']==7 and r['excluded']==2 and not r['all_eligible_classified']
    assert {x['sha256']:x['reason'] for x in r['rows']}[D]=='index_or_registry_binding_mismatch'
    assert not r['production_authorized'] and not r['index_authorized']

@pytest.mark.parametrize('bad',[{'chunks':True},{'resource_id':'other'},{'embeddings':2},{'collection_id':'other'}])
def test_mismatch_is_unknown(bad):
    g={A:group(A)};r=m.reconcile(g,list(g.values()),[],[],[],index={A:dp(A)},registry={},live_dp={A:dp(A)|{'source_binding_verified':True}|bad},structural_reviews={},dp_reviews={},pending=set())
    assert r['unexplained']==1 and not r['all_eligible_classified']


def test_unexplained_omission_and_scope_error():
    g={A:group(A)};kw=dict(index={},registry={},live_dp={},structural_reviews={},dp_reviews={},pending=set())
    assert m.reconcile(g,list(g.values()),[],[],[],**kw)['unexplained']==1
    with pytest.raises(ValueError,match='scope'):m.reconcile(g,[],[],[],[],**kw)


def test_live_adapter_keeps_broken_embedding_visible():
    row=dp(A)|dict(content_hash=A,embedded=3,ordinals=3,hashed_chunks=3,expected_embeddings=3)
    assert m.normalize_live_dp([row])[A]['source_binding_verified'] is True
    assert m.normalize_live_dp([row|{'embedded':2}])[A]['source_binding_verified'] is False
    with pytest.raises(ValueError,match='duplicate'):m.normalize_live_dp([row,row])
    g={A:group(A)}
    r=m.reconcile(g,list(g.values()),[],[],[],index={A:dp(A)},registry={},live_dp=m.normalize_live_dp([row|{'embedded':2}]),structural_reviews={},dp_reviews={},pending=set())
    assert r['unexplained']==1


@pytest.mark.parametrize('name',[None,1,True,1.0,[],{}])
def test_lineage_rejects_nonstring_member_names(name):
    from scripts.research.prepare_sibur_member_index import append_unique_chains
    chains=[];seen=set()
    with pytest.raises(ValueError,match='member name type'):
        append_unique_chains(chains,seen,[{'root_sha256':A,'members':[{'archive_sha256':A,'member_name':name,'member_sha256':B}]}])
    assert not chains and not seen


@pytest.mark.parametrize('receipt',[{'sha256':A,'reason':'anything'}, {'sha256':B,'reason':'invalid OOXML archive'}, {'sha256':A,'reason':'auto_deferred_file_processing_failure'}, {'sha256':A,'reason':[]}])
def test_unverified_review_not_a_completed_blocker(receipt):
    g={A:group(A)}
    r=m.reconcile(g,list(g.values()),[],[],[],index={},registry={},live_dp={},structural_reviews={A:receipt},dp_reviews={},pending=set())
    assert r['unexplained']==1 and r['rows'][0]['reason']=='unverified_blocking_receipt'


def test_deferred_receipt_requires_scope_and_preserved_source():
    receipt={'sha256':A,'reason':'auto_deferred_file_processing_failure','review_required':True,'source_preserved':True,'scope':'member','attempts':1,'phase':'index','plan_sha256':B}
    assert m.valid_review(A,receipt,'structural')
    assert not m.valid_review(A,receipt|{'source_preserved':False},'structural')
    assert not m.valid_review(A,receipt|{'attempts':True},'structural')
    assert not m.valid_review(A,receipt,'selected')


def test_contradictory_candidate_and_exclusion_remains_unknown():
    g={A:group(A)}
    r=m.reconcile(g,list(g.values()),list(g.values()),[],[],index={},registry={},live_dp={},structural_reviews={A:{'sha256':A,'reason':'invalid OOXML archive'}},dp_reviews={},pending=set())
    assert r['unexplained']==1 and r['rows'][0]['reason']=='contradictory_planning_or_review_state'


def test_boolean_embedding_count_not_accepted():
    row=dp(A)|dict(chunks=1,embeddings=1,content_hash=A,embedded=True,ordinals=1,hashed_chunks=1,expected_embeddings=1)
    assert m.normalize_live_dp([row])[A]['source_binding_verified'] is False
