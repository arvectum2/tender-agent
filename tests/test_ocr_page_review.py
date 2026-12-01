import hashlib

import pytest

from scripts.research import ocr_page_review as m

INFO='Pages:           1\nEncrypted:       no\nPage    1 size:  72 x 72 pts\nPage    1 rot:   0\n'
HEADER='level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n'


def test_metadata():
    assert m.parse_metadata(INFO,1)==(1,150,150)


@pytest.mark.parametrize('bad',[INFO.replace('no','yes'),INFO.replace('rot:   0','rot:   90'),
    INFO.replace('72 x 72','2500 x 2500'),INFO.replace('Pages:           1','Pages:           21'),
    INFO.replace('Page    1 size','Page    2 size'),INFO.replace('72 x 72','0 x 72')])
def test_metadata_refuses_unsafe_pages(bad):
    with pytest.raises(ValueError):m.parse_metadata(bad,1)


def test_ppm_exact():
    raw=b'P6\n2 3\n255\n'+b'x'*18
    assert m.parse_ppm(raw,(2,3))==(2,3)
    for value in (raw+b'x',raw[:-1],raw.replace(b'P6',b'P3')):
        with pytest.raises(ValueError):m.parse_ppm(value,(2,3))


def test_tsv_bilingual_and_confidence():
    t=HEADER+'5\t1\t1\t1\t1\t1\t0\t0\t10\t10\t92.5\tУКРМ\n5\t1\t1\t1\t1\t2\t20\t0\t10\t10\t70\tSTATCOM\n'
    r=m.parse_tsv(t.encode(),150,150)
    assert r['word_count']==2 and r['low_confidence_words']==1
    assert r['text_sha256']==hashlib.sha256('УКРМ STATCOM'.encode()).hexdigest()
    assert 'pq_equipment' in r['matches']
    with pytest.raises(ValueError):m.parse_tsv(t.replace('92.5','nan').encode(),150,150)
    with pytest.raises(ValueError):m.parse_tsv(t.encode(),5,5)


def test_one_page_review_mocked_tools(tmp_path,monkeypatch):
    p=tmp_path/'original.pdf';raw=b'%PDF-1.7\n%%EOF';p.write_bytes(raw);sha=hashlib.sha256(raw).hexdigest()
    for lang in ('rus','eng'):(tmp_path/(lang+'.traineddata')).write_bytes(lang.encode())
    monkeypatch.setattr(m,'LANG_DIR',tmp_path)
    calls=[]
    def stream(args,cap,timeout):
        calls.append(args)
        assert cap>0 and 0<timeout<=12
        if args[0]==m.OCR and '--version' in args:return b'tesseract fixture\n'
        if args[0]==m.PDFINFO:return INFO.encode()
        if args[0]==m.RENDER:return b'P6\n150 150\n255\n'+b'x'*(150*150*3)
        return (HEADER+'5\t1\t1\t1\t1\t1\t0\t0\t10\t10\t95\tУКРМ\n').encode()
    r=m.review_page(p,sha,1,stream=stream)
    assert r['status']=='needs_review' and r['production_authorized'] is False and r['complete_extraction'] is False
    assert r['word_count']==1 and len(calls)==4 and p.read_bytes()==raw
    with pytest.raises(ValueError):m.review_page(p,'0'*64,1,stream=stream)
    assert len(calls)==4


def test_retained_pin_and_no_text_gate(tmp_path):
    import json
    data=b'%PDF-1.7\n%%EOF';sha=hashlib.sha256(data).hexdigest()
    (tmp_path/'originals').mkdir();p=tmp_path/'originals'/(sha+'.pdf');p.write_bytes(data)
    r=tmp_path/'capture-receipts.json';r.write_text(json.dumps([{'capture_status':'captured','sha256':sha,'file':p.name,'bytes':len(data)}]))
    e=tmp_path/(sha+'.evidence.json');e.write_text(json.dumps({'source_sha256':sha,'status':'partial_review','parts':[],'review':[{'member':None,'reason':'no text layer'}]}))
    kwargs={'capture_sha':hashlib.sha256(r.read_bytes()).hexdigest(),'prior_sha':hashlib.sha256(e.read_bytes()).hexdigest()}
    def fake(path,sha,page):
        assert path==p
        return {'schema':'technical_ocr_page_review_v1','source_sha256':sha,'page':page,'production_authorized':False,'complete_extraction':False,'status':'needs_review'}
    result=m.review_retained_page(tmp_path,sha,1,**kwargs,reviewer=fake)
    assert result['prior_evidence_sha256']==kwargs['prior_sha']
    with pytest.raises(ValueError,match='pin mismatch'):
        m.review_retained_page(tmp_path,sha,1,**{**kwargs,'prior_sha':'0'*64},reviewer=fake)
    def changed(path,sha,page):
        e.write_text('{}');return fake(path,sha,page)
    with pytest.raises(ValueError,match='source changed'):
        m.review_retained_page(tmp_path,sha,1,**kwargs,reviewer=changed)


def test_character_error_distance():
    from scripts.research.ocr_synthetic_acceptance import edit_distance

    assert edit_distance('УКРМ 400', 'УКРМ 400')==0
    assert edit_distance('УКРМ 400', 'УКРМ 40')==1
    assert edit_distance('STATCOM', 'STATKOM')==1
    assert edit_distance('', '10')==2


def test_cli_exclusive_output(tmp_path,monkeypatch):
    import sys
    source=tmp_path/'source';source.mkdir();output=tmp_path/'output.json'
    monkeypatch.setattr(sys,'argv',['ocr','--source',str(source),'--sha256','a'*64,'--capture-sha','b'*64,'--prior-sha','c'*64,'--page','1','--output',str(output)])
    calls=[]
    def fake(*args,**kwargs):
        calls.append(1);return {'status':'needs_review'}
    monkeypatch.setattr(m,'review_retained_page',fake)
    m.main();assert output.stat().st_mode&0o777==0o600
    with pytest.raises(FileExistsError):m.main()
    assert calls==[1]
    monkeypatch.setattr(sys,'argv',sys.argv[:-1]+[str(source/'forbidden.json')])
    with pytest.raises(ValueError):m.main()
    assert calls==[1]


def test_degraded_acceptance_checks_critical_exactly():
    from scripts.research.ocr_degraded_acceptance import REFERENCE, assess

    assert assess(REFERENCE)['passed']
    r=assess(REFERENCE.replace('400','401'))
    assert r['cer']<0.05 and not r['passed'] and not r['critical_exact']['400']
    assert not assess(REFERENCE.replace('0,95','0.95'))['passed']
    assert not assess('')['passed']


@pytest.mark.parametrize('case',['low_resolution','low_contrast','skew','jpeg'])
def test_degraded_fixture_is_bounded(case):
    from scripts.research.ocr_degraded_acceptance import fixture

    image=fixture(case)
    assert image.size==(1200,480) and image.mode=='RGB'
    assert image.tobytes()==fixture(case).tobytes()


def test_png_roundtrip_is_lossless():
    import io

    from PIL import Image

    pixels=bytes(range(18));raw=b'P6\n2 3\n255\n'+pixels
    encoded=m.encode_png(raw,(2,3))
    with Image.open(io.BytesIO(encoded)) as image:
        assert image.size==(2,3) and image.mode=='RGB' and image.tobytes()==pixels
    assert m.encode_png(raw,(2,3))==encoded
    with pytest.raises(ValueError):m.encode_png(raw[:-1],(2,3))


def test_engine_step_failure_is_typed(tmp_path,monkeypatch):
    p=tmp_path/'original.pdf';raw=b'%PDF-1.7\n%%EOF';p.write_bytes(raw)
    for lang in ('rus','eng'):(tmp_path/(lang+'.traineddata')).write_bytes(lang.encode())
    monkeypatch.setattr(m,'LANG_DIR',tmp_path)
    def stream(args,cap,timeout):
        if args[0]==m.OCR and '--version' in args:return b'tesseract fixture\n'
        if args[0]==m.PDFINFO:return INFO.encode()
        if args[0]==m.RENDER:return b'P6\n150 150\n255\n'+b'x'*(150*150*3)
        assert args[1].endswith('.png')
        with open(args[1],'rb') as f:
            assert f.read(8)==b'\x89PNG\r\n\x1a\n'
        raise ValueError('private engine output')
    with pytest.raises(m.OCRStepError,match='engine_recognition') as exc:
        m.review_page(p,hashlib.sha256(raw).hexdigest(),1,stream=stream,raster_format='png')
    assert 'private engine output' not in str(exc.value)


def test_png_stdin_transport_is_explicit_and_byte_bound(tmp_path,monkeypatch):
    raw=b'%PDF-1.7\n%%EOF';p=tmp_path/'original.pdf';p.write_bytes(raw)
    for lang in ('rus','eng'):(tmp_path/(lang+'.traineddata')).write_bytes(lang.encode())
    monkeypatch.setattr(m,'LANG_DIR',tmp_path)
    raster=b'P6\n150 150\n255\n'+b'x'*(150*150*3)
    seen=[]
    def stream(args,cap,timeout,**kwargs):
        if args[0]==m.OCR and '--version' in args:return b'tesseract fixture\n'
        if args[0]==m.PDFINFO:return INFO.encode()
        if args[0]==m.RENDER:return raster
        assert args[1]=='stdin' and cap==m.MAX_TSV and 0<timeout<=12
        seen.append(kwargs['stdin'].read())
        return HEADER.encode()
    with pytest.raises(ValueError,match='explicit PNG'):
        m.review_page(p,hashlib.sha256(raw).hexdigest(),1,stream=stream,engine_transport='stdin')
    r=m.review_page(p,hashlib.sha256(raw).hexdigest(),1,stream=stream,raster_format='png',engine_transport='stdin')
    assert seen==[m.encode_png(raster,(150,150))]
    assert r['engine_input_sha256']==hashlib.sha256(seen[0]).hexdigest()
    assert r['engine_transport']=='stdin' and r['production_authorized'] is False
    assert p.read_bytes()==raw


def test_stream_stdin_retains_output_and_exit_bounds(tmp_path):
    import sys

    p=tmp_path/'input';p.write_bytes(b'abc')
    args=[sys.executable,'-c','import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())']
    with p.open('rb') as f:
        assert m.base.archive_stream(args,3,timeout=3,stdin=f)==b'abc'
    with p.open('rb') as f, pytest.raises(ValueError,match='size bound'):
        m.base.archive_stream(args,2,timeout=3,stdin=f)
    with p.open('rb') as f, pytest.raises(ValueError,match='read failed'):
        m.base.archive_stream([sys.executable,'-c','raise SystemExit(1)'],3,timeout=3,stdin=f)


def test_retained_cli_binds_explicit_transport(tmp_path,monkeypatch):
    import sys

    source=tmp_path/'source';source.mkdir();output=tmp_path/'out.json';calls=[]
    def fake(*args,**kwargs):
        calls.append(kwargs['reviewer'].keywords)
        return {'status':'needs_review'}
    monkeypatch.setattr(m,'review_retained_page',fake)
    argv=['ocr','--source',str(source),'--sha256','a'*64,'--capture-sha','b'*64,'--prior-sha','c'*64,'--page','1','--output',str(output),'--engine-transport','stdin']
    monkeypatch.setattr(sys,'argv',argv)
    with pytest.raises(ValueError,match='explicit PNG'):
        m.main()
    assert not calls and not output.exists()
    monkeypatch.setattr(sys,'argv',argv+['--raster-format','png'])
    m.main()
    assert calls==[{'raster_format':'png','engine_transport':'stdin'}]
