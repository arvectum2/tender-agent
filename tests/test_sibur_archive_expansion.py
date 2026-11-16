import hashlib,zipfile
import pytest
from scripts.research.sibur_archive_expansion import inspect,validate,Review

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
    from scripts.research.run_sibur_archive_members import eligible,process
    p=tmp_path/'raw.zip'
    with zipfile.ZipFile(p,'w') as z:z.writestr('a.docx',b'example')
    h=hashlib.sha256(p.read_bytes()).hexdigest();p=p.rename(tmp_path/(h+'.zip'))
    u='https://www.sibur.ru/upload/tmp/example/a/a.zip';ref={'external_id':'A','source_sha256':'a'*64,'source_row':'1','source_url':'source'}
    rc={'url':u,'sha256':h,'file':p.name,'bytes':p.stat().st_size,'mime':'application/zip','status':'captured','references':[ref]}
    (tmp_path/(hashlib.sha256(u.encode()).hexdigest()+'.json')).write_text(json.dumps(rc))
    assert eligible(tmp_path,[])=={}
    db=[{'external_id':'A','sha256':h,'raw_meta':{'capture_receipts':[{k:rc[k] for k in ('url','bytes','mime','file')}|{'reference':ref}]}}]
    groups=eligible(tmp_path,db);assert list(groups)==[h]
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
    from scripts.research.run_sibur_nested_members import nested_groups,process
    from scripts.research.run_sibur_member_text import inventory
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
