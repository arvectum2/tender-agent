import hashlib
import io
import zipfile

import pytest

from scripts.research import nested_technical_review as m


def zipped(entries):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        for name, data in entries:
            z.writestr(name, data)
    return out.getvalue()


def office():
    return zipped([('word/document.xml', '<document><p><t>УКРМ</t></p></document>')])


def run(tmp_path, raw):
    p = tmp_path/'outer.zip'
    p.write_bytes(raw)
    result = m.extract(p, hashlib.sha256(raw).hexdigest())
    assert p.read_bytes() == raw
    return result


def test_nested_chain_exact(tmp_path):
    doc = office()
    inner = zipped([('doc.docx', doc)])
    r = run(tmp_path, zipped([('inner.zip', inner)]))
    assert r['status']=='extracted' and len(r['parts'])==1
    p = r['parts'][0]
    assert p['member_chain']==[{'name':'inner.zip','sha256':hashlib.sha256(inner).hexdigest()},
                               {'name':'doc.docx','sha256':hashlib.sha256(doc).hexdigest()}]
    assert 'pq_equipment' in p['matches']


@pytest.mark.parametrize('names', [['../bad.docx'], ['a.docx','A.DOCX'], ['/bad.docx']])
def test_bad_root_rejected(tmp_path,names):
    with pytest.raises(ValueError,match='unsafe'):
        run(tmp_path,zipped([(name,office()) for name in names]))


def test_unsafe_nested_does_not_promote(tmp_path):
    r = run(tmp_path,zipped([('bad.zip',zipped([('../bad.docx',office())])),('good.docx',office())]))
    assert r['status']=='partial_review' and len(r['parts'])==1 and len(r['review'])==1


def test_depth_and_unknown_remain_review(tmp_path):
    raw = zipped([('a.docx',office())])
    for _ in range(3):
        raw = zipped([('nested.zip',raw)])
    r = run(tmp_path,zipped([('deep.zip',raw),('a.rar',b'unknown'),('good.docx',office())]))
    assert r['status']=='partial_review' and len(r['parts'])==1 and len(r['review'])==2


def test_cumulative_budget(tmp_path,monkeypatch):
    monkeypatch.setattr(m,'MAX_ENTRIES',2)
    r=run(tmp_path,zipped([('nested.zip',zipped([('a.docx',office()),('b.docx',office())])),('c.docx',office())]))
    assert r['status']=='partial_review' and len(r['parts'])==1


def test_empty_nested_zip_remains_review(tmp_path):
    r=run(tmp_path,zipped([('empty.zip',zipped([])),('good.docx',office())]))
    assert r['status']=='partial_review' and len(r['parts'])==1


def test_symlink_member_rejected(tmp_path):
    import stat
    info=zipfile.ZipInfo('link.docx');info.create_system=3;info.external_attr=(stat.S_IFLNK|0o777)<<16
    with pytest.raises(ValueError,match='unsafe'):
        run(tmp_path,zipped([(info,b'outside')]))


@pytest.mark.parametrize('extension,signature',[('.rar',b'Rar!\x1a\x07\x00'),('.7z',b'7z\xbc\xaf\x27\x1c')])
def test_nested_external_chain(tmp_path,monkeypatch,extension,signature):
    doc=office(); raw=signature+b'x'*1024; name='file with spaces.docx'
    outputs=iter([(name+'\n').encode(),f'-rw-r--r--  0 0 0 {len(doc)} Nov 28 21:51 {name}\n'.encode(),doc])
    monkeypatch.setattr(m.base,'archive_stream',lambda *args,**kwargs:next(outputs))
    r=run(tmp_path,zipped([('inner'+extension,raw)]))
    assert r['status']=='extracted' and r['entry_count']==2
    assert r['parts'][0]['member_chain']==[{'name':'inner'+extension,'sha256':hashlib.sha256(raw).hexdigest()},
                                         {'name':name,'sha256':hashlib.sha256(doc).hexdigest()}]


@pytest.mark.parametrize('verbose',['-rw-r--r-- 0 0 0 1 Nov 28 21:51 other.docx',
    '-rw-r--r-- 0 0 0 1 Nov 28 21:51 a.docx link to b.docx',
    'lrwxrwxrwx 0 0 0 1 Nov 28 21:51 a.docx -> target'])
def test_external_listing_rejects_unbound_or_special(tmp_path,monkeypatch,verbose):
    values=iter([b'a.docx\n',(verbose+'\n').encode()]);monkeypatch.setattr(m.base,'archive_stream',lambda *a,**k:next(values))
    r=run(tmp_path,zipped([('inner.7z',b'7z\xbc\xaf\x27\x1c'+b'x'*100)]))
    assert r['status']=='partial_review' and not r['parts']


def test_external_budget_before_member_stream(tmp_path,monkeypatch):
    values=iter([b'a.docx\n',b'-rw-r--r-- 0 0 0 99999999 Nov 28 21:51 a.docx\n'])
    monkeypatch.setattr(m.base,'archive_stream',lambda *a,**k:next(values))
    r=run(tmp_path,zipped([('inner.7z',b'7z\xbc\xaf\x27\x1c'+b'x'*100)]))
    assert r['status']=='partial_review' and not r['parts']
