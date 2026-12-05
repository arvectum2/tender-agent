import hashlib
import io
import zipfile
from unittest.mock import patch

import pytest

from scripts.research import technical_document_evidence as m


def office():
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w') as z:z.writestr('word/document.xml','<document><p><t>АСУ ТП</t></p></document>')
    return b.getvalue()


@pytest.mark.parametrize('ext,signature', [('.rar',b'Rar!\x1a\x07\x01\x00'),('.7z',b'7z\xbc\xaf\x27\x1c')])
def test_stream_exact_member(tmp_path,ext,signature):
    data=office();p=tmp_path/('input'+ext);p.write_bytes(signature+b'x'*1000)
    name='ТЗ.docx';fmt='RAR5' if ext=='.rar' else '7-Zip'
    verbose=f'-rw-r--r-- 0 0 0 {len(data)} Nov 27 12:00 {name}\nArchive Format: {fmt},  Compression: none\n'
    with patch.object(m,'archive_stream',side_effect=[(name+'\n').encode(),verbose.encode(),data]) as stream:
        r=m.extract(p,hashlib.sha256(p.read_bytes()).hexdigest())
    assert r['status']=='extracted' and r['parts'][0]['member']==name
    assert r['parts'][0]['member_sha256']==hashlib.sha256(data).hexdigest()
    assert stream.call_args.args[0][-2:]==['--',name]


@pytest.mark.parametrize('name', ['../a.docx','/a.docx','C:/a.docx','a*.docx','a[1].docx'])
def test_bad_member_name(name):
    assert not m.safe_archive_name(name)


def test_unsafe_special_member_is_rejected(tmp_path):
    p=tmp_path/'input.rar';raw=b'Rar!\x1a\x07\x00'+b'x'*100;p.write_bytes(raw)
    with patch.object(m,'archive_stream',side_effect=[b'link.docx\n',b'lrwxrwxrwx 0 0 0 10 Nov 27 12:00 link.docx -> foo\nArchive Format: RAR,  Compression: none\n']), pytest.raises(ValueError,match='special member'):
        list(m.external_archive_members(p,raw,'.rar'))


def test_bad_member_size_is_partial(tmp_path):
    p=tmp_path/'input.7z';raw=b'7z\xbc\xaf\x27\x1c'+b'x'*100;p.write_bytes(raw)
    with patch.object(m,'archive_stream',side_effect=[b'a.docx\n',b'-rw-r--r-- 0 0 0 5 Nov 27 12:00 a.docx\nArchive Format: 7-Zip,  Compression: none\n',b'abc']):
        assert list(m.external_archive_members(p,raw,'.7z'))==[('a.docx',None,'archive member size mismatch')]

@pytest.mark.parametrize('ext,real_ext', [('.doc','.docx'),('.xls','.xlsx')])
def test_mislabeled_ooxml_uses_internal_format(ext,real_ext):
    raw=b'PK\x03\x04fixture'
    with patch.object(m,'office_parts',return_value=iter([('part','text')])) as parser:
        assert list(m.document_parts(raw,ext))==[('part','text')]
    parser.assert_called_once_with(raw,real_ext)

@pytest.mark.parametrize('ext', ['.doc','.xls','.pdf'])
def test_invalid_legacy_signature_rejected(ext):
    with pytest.raises(ValueError):list(m.document_parts(b'<html>not original</html>',ext))


def test_unavailable_backend_is_review(tmp_path):
    from scripts.research.run_technical_evidence import review_extract
    p=tmp_path/'doc.doc';p.write_bytes((bytes.fromhex('d0cf11e0a1b11ae1')+b'fake').ljust(512,b'\0'))
    with patch.object(m,'archive_stream',side_effect=FileNotFoundError('backend')):
        r=review_extract(p,hashlib.sha256(p.read_bytes()).hexdigest())
    assert r['status']=='review' and not r['parts']


def stored_rar(name, data):
    """Minimal synthetic RAR4 stored member; no third-party fixtures."""
    import struct
    import zlib

    def header(kind, flags, tail):
        body = struct.pack('<BHH', kind, flags, 7 + len(tail)) + tail
        return struct.pack('<H', zlib.crc32(body) & 0xffff) + body

    return (b'Rar!\x1a\x07\x00' + header(0x73, 0, b'\0'*6)
            + header(0x74, 0x8000, struct.pack('<IIBIIBBHI', len(data), len(data), 3,
                zlib.crc32(data), 0, 20, 0x30, len(name), 0o100644) + name)
            + data + header(0x7b, 0, b''))


def test_real_rar_backend_preserves_outer_docx_identity(tmp_path):
    from pathlib import Path

    if not Path('/usr/bin/bsdtar').is_file():
        pytest.skip('installed bsdtar required')
    data = office()
    raw = stored_rar(b'fixture.docx', data)
    path = tmp_path/'fixture.rar'
    path.write_bytes(raw)
    result = m.extract(path, m.digest(raw))
    assert result['status'] == 'extracted'
    assert len(result['parts']) == 1
    assert result['parts'][0]['member'] == 'fixture.docx'
    assert result['parts'][0]['member_sha256'] == m.digest(data)
    assert path.read_bytes() == raw


def test_backend_wrong_container_format_refused(tmp_path):
    raw = b'Rar!\x1a\x07\x00' + b'x'*100
    path = tmp_path/'fixture.rar'
    path.write_bytes(raw)
    with patch.object(m, 'archive_stream', side_effect=[
        b'a.docx\n', b'-rw-r--r-- 0 0 0 1 Nov 27 12:00 a.docx\nArchive Format: ZIP,  Compression: none\n',
    ]) as backend, pytest.raises(ValueError, match='format identity'):
        list(m.external_archive_members(path, raw, '.rar'))
    assert backend.call_count == 2


def test_real_rar_pipe_handles_large_stored_member(tmp_path):
    from pathlib import Path

    if not Path('/usr/bin/bsdtar').is_file():
        pytest.skip('installed bsdtar required')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('word/document.xml', '<document><p><t>' + 'a'*131072 + '</t></p></document>')
    data = buf.getvalue()
    raw = stored_rar(b'fixture.docx', data)
    path = tmp_path/'fixture.rar'
    path.write_bytes(raw)
    result = m.extract(path, m.digest(raw))
    assert result['status'] == 'extracted'
    assert result['parts'][0]['member_sha256'] == m.digest(data)
    assert result['parts'][0]['chars'] == 131072


def test_real_7z_backend_preserves_outer_docx_identity(tmp_path):
    import shutil
    import subprocess
    from pathlib import Path

    tool = shutil.which('7z')
    if not tool or not Path('/usr/bin/bsdtar').is_file():
        pytest.skip('installed 7z and bsdtar required')
    data = office()
    doc = tmp_path/'fixture.docx'
    doc.write_bytes(data)
    path = tmp_path/'fixture.7z'
    subprocess.run([tool, 'a', '-t7z', '-mx=0', str(path), doc.name], cwd=tmp_path,
                   capture_output=True, check=True, timeout=10)
    raw = path.read_bytes()
    result = m.extract(path, m.digest(raw))
    assert result['status'] == 'extracted'
    assert result['parts'][0]['member'] == doc.name
    assert result['parts'][0]['member_sha256'] == m.digest(data)
