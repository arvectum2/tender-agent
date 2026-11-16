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
