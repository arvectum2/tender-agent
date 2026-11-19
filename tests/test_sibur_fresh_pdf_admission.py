import hashlib,json
import pytest
from scripts.research.prepare_sibur_archive_index import prepare,ADMITTED_FORMATS
from scripts.research.archive_index_batch import bridge_rows,stage_selected
from tests.test_sibur_archive_index_bridge import fixture


def pdf_fixture(tmp_path):
    queue,db,old,file=fixture(tmp_path)
    data=b'%PDF-1.4\nexample\n%%EOF\n'
    sha=hashlib.sha256(data).hexdigest()
    new=tmp_path/(sha+'.pdf')
    new.write_bytes(data);file.unlink()
    receipt=next(tmp_path.glob('*.json'))
    r=json.loads(receipt.read_text())
    r.update(sha256=sha,file=new.name,bytes=len(data))
    receipt.write_text(json.dumps(r))
    queue['rows'][0].update(sha256=sha,file=new.name,size_bytes=len(data))
    db[0]['sha256']=sha
    db[0]['raw_meta']['capture_receipts'][0].update(file=new.name,bytes=len(data))
    return queue,db,sha,new


def test_pdf_explicit_admission_and_verified_staging(tmp_path):
    src=tmp_path/'sibur-archive-discovery/categories/documents';src.mkdir(parents=True)
    q,db,h,f=pdf_fixture(src)
    assert prepare(q,src,db,set())['review'][0]['reason']=='format_review'
    admitted=prepare(q,src,db,set(),formats=ADMITTED_FORMATS)
    assert admitted['counts']['ready']==1
    b=tmp_path/'sibur-sales-map-20261115';b.mkdir()
    (tmp_path/'documents').mkdir()
    p=b/'archive-index-bridge-v1.json'
    p.write_text(json.dumps(admitted))
    rows,_=bridge_rows(tmp_path,hashlib.sha256(p.read_bytes()).hexdigest())
    stage_selected(tmp_path,list(rows.values()))
    assert (tmp_path/'documents'/f.name).read_bytes()==f.read_bytes()
    f.write_bytes(b'corrupt')
    with pytest.raises(ValueError,match='hash mismatch'):stage_selected(tmp_path,list(rows.values()))


def test_format_not_supported_cannot_be_enabled(tmp_path):
    with pytest.raises(ValueError,match='unsupported admission'):prepare({},tmp_path,[],set(),formats={'.xlsb'})
