import hashlib
import zipfile

import pytest

from scripts.research.sibur_archive_expansion import Review, inspect, validate


def test_path_and_limits():
    for n in ('../a','/a','C:/a','a/../b','@a','-a','a\nb'):
        with pytest.raises(Review):validate([(n,1)])
    with pytest.raises(Review):validate([('a',1),('a',2)])
    with pytest.raises(Review):validate([('a',26*1024**2)])

def test_zip_provenance_and_hash(tmp_path):
    p=tmp_path/'raw.zip'
    with zipfile.ZipFile(p,'w') as z:z.writestr('folder/a.docx',b'original')
    h=hashlib.sha256(p.read_bytes()).hexdigest();p=p.rename(tmp_path/(h+'.zip'));d=tmp_path/'members';d.mkdir()
    r={'file':p.name,'sha256':h,'bytes':p.stat().st_size,'url':'source','references':[{'external_id':'A'}]}
    x=inspect(r,tmp_path,d);a=x['members'][0];assert x['archive_sha256']==h and x['references']==r['references'];assert (d/a['file']).read_bytes()==b'original'
    assert inspect(r,tmp_path,d)==x
    with pytest.raises(ValueError):inspect({**r,'bytes':1},tmp_path,d)

def test_zip_rejects_traversal(tmp_path):
    p=tmp_path/'raw.zip'
    with zipfile.ZipFile(p,'w') as z:z.writestr('../escape.docx',b'x')
    h=hashlib.sha256(p.read_bytes()).hexdigest();p=p.rename(tmp_path/(h+'.zip'));d=tmp_path/'members';d.mkdir()
    with pytest.raises(Review):inspect({'file':p.name,'sha256':h,'bytes':p.stat().st_size,'url':'source','references':[]},tmp_path,d)
    assert not list(d.iterdir())


def test_committed_archive_selection_preserves_real_source(tmp_path):
    import json

    from scripts.research.run_sibur_archive_members import eligible, process
    p=tmp_path/'raw.zip'
    with zipfile.ZipFile(p,'w') as z:z.writestr('a.docx',b'example')
    h=hashlib.sha256(p.read_bytes()).hexdigest();p=p.rename(tmp_path/(h+'.zip'))
    u='https://www.sibur.ru/upload/tmp/example/a/a.zip';ref={'external_id':'A','source_sha256':'a'*64,'source_row':'1','source_url':'source'}
    rc={'url':u,'sha256':h,'file':p.name,'bytes':p.stat().st_size,'mime':'application/zip','status':'captured','references':[ref]}
    receipt=tmp_path/(hashlib.sha256(u.encode()).hexdigest()+'.json')
    rc['references'][0]['label']='Техническая документация'
    raw_receipt=(json.dumps(rc,ensure_ascii=False,indent=2).replace('\n','\r\n')+'\r\n').encode('utf-8')
    receipt.write_bytes(raw_receipt)
    assert eligible(tmp_path,[])=={}
    db=[{'external_id':'A','sha256':h,'raw_meta':{'capture_receipts':[{k:rc[k] for k in ('url','bytes','mime','file')}|{'reference':ref}]}}]
    groups=eligible(tmp_path,db);assert list(groups)==[h]
    assert groups[h]['receipts'][0]['receipt_sha256']==hashlib.sha256(raw_receipt).hexdigest()
    dest=tmp_path/'members';dest.mkdir();result=process(tmp_path,dest,groups[h]);assert result['source_receipts'][0]['references']==[ref];assert len(result['members'])==1


def test_member_text_screen_and_integrity(tmp_path):
    from scripts.research.run_sibur_member_text import screen
    class Engine:
        def bounded(self,s):return s
        def matches(self,s):return {'engineering':[]} if 'проектирование' in s else {}
    p=tmp_path/'a.txt';p.write_text('проектирование; протокол подведения итогов',encoding='utf8');h=hashlib.sha256(p.read_bytes()).hexdigest();r=screen(p,h,Engine());assert r['status']=='extracted' and len(r['outcome_markers'])==1 and r['parts'][0]['matches']=={'engineering':[]}
    with pytest.raises(ValueError,match='hash mismatch'):screen(p,'0'*64,Engine())


def test_nested_member_keeps_outer_source(tmp_path):
    import json

    from scripts.research.run_sibur_member_text import inventory
    from scripts.research.run_sibur_nested_members import nested_groups, process
    source=tmp_path/'source';source.mkdir();dest=tmp_path/'nested';dest.mkdir()
    p=source/'inner.zip'
    with zipfile.ZipFile(p,'w') as z:z.writestr('scope.txt','test')
    h=hashlib.sha256(p.read_bytes()).hexdigest();p=p.rename(source/(h+'.zip'))
    outer='a'*64;rc={'url':'https://www.sibur.ru/a.7z','references':[{'external_id':'A'}]}
    (source/(outer+'.inspection.json')).write_text(json.dumps({'archive_sha256':outer,'status':'inspected','source_receipts':[rc],'members':[{'name':'folder/inner.zip','file':p.name,'bytes':p.stat().st_size,'sha256':h,'status':'captured_member'}]}))
    groups=nested_groups(source);assert list(groups)==[h]
    result=process(source,dest,h,groups[h]);assert result['depth']==1 and result['source_receipts']==[rc] and result['outer_members'][0]['archive_sha256']==outer
    (dest/(h+'.inspection.json')).write_text(json.dumps(result));g=next(iter(inventory(dest).values()));assert g['parents'][0]['outer_members'][0]['member_name']=='folder/inner.zip'


def test_legacy_rejects_invalid_signature(tmp_path):
    from scripts.research.run_sibur_legacy_doc import legacy
    p=tmp_path/'a.doc';p.write_bytes(b'not an OLE file');h=hashlib.sha256(p.read_bytes()).hexdigest()
    assert legacy(p,h,None)['reason']=='not an OLE Word container'
    with pytest.raises(ValueError,match='hash mismatch'):legacy(p,'0'*64,None)


def test_legacy_sheet_integrity_and_unsupported_format(tmp_path):
    from scripts.research.sibur_legacy_sheet_worker import read
    p=tmp_path/'a.xls';p.write_bytes(b'not a workbook');h=hashlib.sha256(p.read_bytes()).hexdigest()
    with pytest.raises(ValueError,match='integrity'):read(p,'0'*64)
    p=p.rename(tmp_path/'a.txt')
    with pytest.raises(ValueError,match='unsupported'):read(p,h)


def test_member_index_plan_source_chain(tmp_path):
    import hashlib
    import json
    import zipfile

    from scripts.research.prepare_sibur_member_index import build
    source=tmp_path/'source';source.mkdir();base=tmp_path/'base';base.mkdir();folder=base/'committed-members';folder.mkdir()
    raw=folder/'a.docx'
    with zipfile.ZipFile(raw,'w') as z:z.writestr('word/document.xml','<document/>')
    h=hashlib.sha256(raw.read_bytes()).hexdigest();p=raw.rename(folder/(h+'.docx'))
    archive=source/'a.zip'
    with zipfile.ZipFile(archive,'w') as z:z.write(p,'a.docx')
    ah=hashlib.sha256(archive.read_bytes()).hexdigest();archive=archive.rename(source/(ah+'.zip'))
    u='https://www.sibur.ru/upload/tmp/example/a/a.zip';ref={'external_id':'A','source_sha256':'b'*64,'source_row':'1','source_url':'source'}
    rc={'url':u,'sha256':ah,'file':archive.name,'bytes':archive.stat().st_size,'mime':'application/zip','status':'captured','references':[ref]};(source/(hashlib.sha256(u.encode()).hexdigest()+'.json')).write_text(json.dumps(rc))
    (folder/(ah+'.inspection.json')).write_text(json.dumps({'archive_sha256':ah,'status':'inspected','members':[{'sha256':h,'file':p.name,'bytes':p.stat().st_size,'name':'a.docx','status':'captured_member'}]}))
    db=[{'external_id':'A','sha256':ah,'raw_meta':{'capture_receipts':[{k:rc[k] for k in ('url','bytes','mime','file')}|{'reference':ref}]}}]
    assert build(base,source,[],{},10)['counts']['verified_batch']==0
    events=[];result=build(base,source,db,{},10,trace=events.append)
    assert result==build(base,source,db,{},10)
    assert [(e['phase'],e['event']) for e in events]==[(name,event) for name in ('build.eligible','build.committed-members','build.nested-members','build.deep-members','build.supported','build.registry_lineage','build.rank','build.verify') for event in ('phase_start','phase_end')]
    assert all(e['seconds']>=0 for e in events if e['event']=='phase_end')
    assert result['counts']['new_preflight']==1 and result['ready'][0]['chains'][0]['root_sha256']==ah
    idx={h:{'canonical_uri':'content-sha256://'+h,'collection_id':'tender-agent:sibur-public-research','extraction_status':'extracted','chunks':1,'embeddings':1,'resource_id':'synthetic-resource','document_id':'synthetic-document'}}
    assert build(base,source,db,idx,10)['counts']['reuse']==1
    chain=result['ready'][0]['chains'][0]
    link={'root_sha256':ah,'url':u,'reference':ref,'members':chain['members']}
    registry={h:{'sha256':h,'dp_index':idx[h],'links':[link]}}
    assert build(base,source,db,idx,10,registry=registry)['counts']['verified_batch']==0
    ref2={**ref,'external_id':'B'};rc['references'].append(ref2)
    (source/(hashlib.sha256(u.encode()).hexdigest()+'.json')).write_text(json.dumps(rc))
    # Uncommitted references never trigger refresh.
    assert build(base,source,db,idx,10,registry=registry)['counts']['verified_batch']==0
    db.append({'external_id':'B','sha256':ah,'raw_meta':{'capture_receipts':[{k:rc[k] for k in ('url','bytes','mime','file')}|{'reference':ref2}]}})
    refreshed=build(base,source,db,idx,10,registry=registry)
    assert refreshed['counts']['registered_lineage_refresh_candidates']==1 and refreshed['counts']['reuse']==1
    ranked=build(base,source,db,idx,10,registry=registry,priorities={'B':{'p0':True,'project_ids':['AGHK']}})
    assert ranked['ready'][0]['commercial_priority_rank']==0 and ranked['counts']['verified_priority_tiers']=={'0':1}
    assert build(base,source,db,idx,10,registry=registry,priorities={'X':{'p0':True,'project_ids':['AGHK']}})['ready'][0]['commercial_priority_rank']==4
    registry[h]['links'].append({**link,'reference':ref2})
    assert build(base,source,db,idx,10,registry=registry)['counts']['verified_batch']==0
    saved=p.read_bytes();p.unlink();alternate=folder/'other.docx';alternate.write_bytes(saved);p.symlink_to(alternate)
    with pytest.raises(ValueError,match='member identity mismatch'):build(base,source,db,idx,10)
    p.unlink();p.write_bytes(saved+b'x')
    with pytest.raises(ValueError,match='member identity mismatch'):build(base,source,db,idx,10)
    p.write_bytes(saved)
    archive.write_bytes(b'bad')
    with pytest.raises(ValueError,match='root archive integrity'):build(base,source,db,idx,10)


def test_member_registry_merge_idempotent_and_fail_closed():
    from scripts.research.link_sibur_member_index import merge
    h='a'*64;row={'sha256':h,'dp_index':{'document_id':'1'},'links':[{'url':'source','reference':{'external_id':'A'}}]}
    once=merge({}, {h:row});assert merge(once,{h:row})==once
    extra={**row,'links':[{'url':'source','reference':{'external_id':'B'}}]};twice=merge(once,{h:extra});assert len(twice[h]['links'])==2
    with pytest.raises(ValueError,match='receipt changed'):merge(twice,{h:{**row,'dp_index':{'document_id':'2'}}})


def test_member_stage_exact_replay(tmp_path):
    from scripts.research.member_index_batch import stage
    base=tmp_path/'base';base.mkdir();folder=base/'committed-members';folder.mkdir();docs=tmp_path/'docs';docs.mkdir();p=folder/'a.docx'
    with zipfile.ZipFile(p,'w') as z:z.writestr('word/document.xml','<document/>')
    h=hashlib.sha256(p.read_bytes()).hexdigest();p=p.rename(folder/(h+'.docx'));r={'folder':folder.name,'file':p.name,'sha256':h,'bytes':p.stat().st_size}
    stage(base,docs,r);stage(base,docs,r);assert (docs/p.name).read_bytes()==p.read_bytes()
    (docs/p.name).write_bytes(b'bad')
    with pytest.raises(ValueError):stage(base,docs,r)


def test_queue_classifies_only_terminal_preflight_reviews():
    from scripts.research.prepare_sibur_member_queue import classify
    def r(n,text='',status='extracted',cap=2000000):return {'extraction_max_chars':cap,'result':{'chunks':[{}]*n,'text':text,'extraction_status':status}}
    from tests.test_sibur_dp_receipt_contract import receipt
    h='a'*64
    pending,review=classify({'ok':r(2),'heavy':r(121),'empty':r(0),'oldcap':r(2,'a'*200000,cap=200000),h:r(0),'review':r(1,status='review')},{h:receipt(h)})
    assert pending=={'ok'} and set(review)=={'heavy','empty','review'}


def test_member_queue_yields_only_for_unsynced_waiting_collector(tmp_path,monkeypatch,capsys):
    import json
    import sys

    from scripts.research import prepare_sibur_member_queue as m
    d=tmp_path/'sibur-archive-discovery/categories/documents';d.mkdir(parents=True);p=d/'state.json'
    assert not m.collector_waiting(tmp_path)
    state={'status':'running','step':'wait shared mutation lock','pending_batches':3,'pending_sha':'new','sync_sha':'old'}
    p.write_text(json.dumps(state));assert m.collector_waiting(tmp_path)
    monkeypatch.setattr(m,'local_index',lambda _:pytest.fail('must yield before index planning'))
    monkeypatch.setattr(sys,'argv',['planner','--root',str(tmp_path)])
    m.main();result=json.loads(capsys.readouterr().out);assert result['file'] is None and result['new_review']==0 and result['deferred']=='collector_waiting_for_shared_mutation_lock'
    for patch in ({'step':'acquire archive documents'},{'pending_batches':0},{'sync_sha':'new'},{'status':'finished'}):
        p.write_text(json.dumps({**state,**patch}));assert not m.collector_waiting(tmp_path)


def test_member_lineage_dedup_preserves_order_and_full_path():
    from scripts.research.prepare_sibur_member_index import append_unique_chains
    def chain(root, name, inner=None):
        members = [{'archive_sha256': root, 'member_name': name, 'member_sha256': 'b'*64}]
        if inner is not None:
            members.append({'archive_sha256': 'b'*64, 'member_name': inner, 'member_sha256': 'c'*64})
        return {'root_sha256': root, 'members': members}
    first = chain('a'*64, 'А.docx')
    rows = [first, chain('d'*64, 'А.docx'), chain('a'*64, 'а.docx'), chain('a'*64, 'А.docx', 'nested'), first]
    expected = []
    for row in rows:
        if row not in expected:
            expected.append(row)
    actual, seen = [], set()
    append_unique_chains(actual, seen, rows[:3])
    append_unique_chains(actual, seen, rows[3:])
    assert actual == expected and len(seen) == 4

@pytest.mark.parametrize("variant", ["valid","valid_extract","valid_index","wrong_name","wrong_bytes","forged_nested"])
def test_real_archive_membership_in_plan_and_materialize(tmp_path,variant,monkeypatch):
    import io
    import json

    from scripts.research.link_sibur_member_index import materialize
    from scripts.research.prepare_sibur_member_index import build
    from scripts.research.run_sibur_archive_members import eligible

    def archive(name,data):
        b=io.BytesIO()
        with zipfile.ZipFile(b,"w") as z:z.writestr(name,data)
        return b.getvalue()
    def save(folder,raw,ext):
        h=hashlib.sha256(raw).hexdigest()
        path=folder/(h+ext);path.write_bytes(raw)
        return h,path
    def record(h,path,name):
        return {"sha256":h,"file":path.name,"bytes":path.stat().st_size,"name":name,"status":"captured_member"}
    def inspection(folder,h,member):
        (folder/(h+".inspection.json")).write_text(json.dumps({"archive_sha256":h,"status":"inspected","members":[member]}))
    source=tmp_path/"sibur-archive-discovery/categories/documents";source.mkdir(parents=True);base=tmp_path/"sibur-archive-expansion-v86"
    first=base/"committed-members";first.mkdir(parents=True);second=base/"nested-members";second.mkdir()
    original=archive("word/document.xml",b"<document/>")
    ch,cp=save(second,original,".docx")
    inner=archive("doc.docx",original if variant!="wrong_bytes" else b"z"*len(original))
    ih,ip=save(first,inner,".zip")
    root_bytes=archive("inner.zip",inner if variant!="forged_nested" else b"z"*len(inner))
    rh,rp=save(source,root_bytes,".zip")
    r1=record(ih,ip,"inner.zip");r2=record(ch,cp,"never-present.docx" if variant=="wrong_name" else "doc.docx")
    inspection(first,rh,r1);inspection(second,ih,r2)
    url="https://example.invalid/synthetic.zip";ref={"external_id":"synthetic","source_sha256":"a"*64,"source_row":"1","source_url":"synthetic"}
    rc={"url":url,"sha256":rh,"file":rp.name,"bytes":len(root_bytes),"mime":"application/zip","status":"captured","references":[ref]}
    (source/(hashlib.sha256(url.encode()).hexdigest()+".json")).write_text(json.dumps(rc))
    db=[{"external_id":"synthetic","sha256":rh,"raw_meta":{"capture_receipts":[{k:rc[k] for k in ("url","bytes","mime","file")}|{"reference":ref}]}}]
    roots=eligible(source,db)
    steps=[{"archive_sha256":rh,"member_name":r1["name"],"member_sha256":ih},
           {"archive_sha256":ih,"member_name":r2["name"],"member_sha256":ch}]
    forged={"schema":"sibur_member_index_plan_v1","ready":[{"sha256":ch,"file":cp.name,"folder":second.name,"bytes":len(original),
            "chains":[{"root_sha256":rh,"members":steps}]}]}
    if variant.startswith("valid"):
        plan=build(base,source,db,{},10)
        assert plan["counts"]["verified_batch"]==1
        assert ch in materialize(plan,base,roots,{},include_unindexed=True,source=source)
        if variant != "valid":
            import sys

            from scripts.research import member_index_batch as batch

            plan_path=tmp_path/"plan.json";plan_path.write_text(json.dumps(plan))
            gate=tmp_path/"gate.json";gate.write_text("{}")
            docs=tmp_path/"documents";docs.mkdir()
            mode=variant.removeprefix("valid_")
            monkeypatch.setattr(sys,"argv",["member_index_batch","--root",str(tmp_path),"--plan",str(plan_path),
                "--digest",hashlib.sha256(plan_path.read_bytes()).hexdigest(),"--gate",str(gate),"--mode",mode])
            monkeypatch.setattr(batch.os,"umask",lambda _:None)
            monkeypatch.setattr(batch,"require_prewrite",lambda _:None)
            monkeypatch.setattr(batch.subprocess,"check_output",lambda *a,**kw:json.dumps(db).encode())
            monkeypatch.setattr(batch,"local_index",lambda _: {})
            monkeypatch.setattr(batch,"known_indexed_sources",lambda *a: set())
            monkeypatch.setattr(batch,"load_extraction_receipts",lambda *a,**kw: {})
            seen=[]
            def select(d,rows,priority,actual_mode,*a,**kw):
                assert d==docs and actual_mode==mode and priority=={"synthetic"}
                assert rows[ch]["references"]==[ref]
                seen.append("lineage_verified")
                return []
            monkeypatch.setattr(batch,"select_batch",select)
            monkeypatch.setattr(batch,"bounded_adaptive_index_batch",lambda d,s,r:s)
            monkeypatch.setattr(batch,"execute_selected",lambda *a:seen.append("mock_executor"))
            batch.main()
            assert seen==["lineage_verified","mock_executor"]

    else:
        with pytest.raises(ValueError,match="membership"):
            build(base,source,db,{},10)
        with pytest.raises(ValueError,match="membership"):
            materialize(forged,base,roots,{},include_unindexed=True,source=source)
