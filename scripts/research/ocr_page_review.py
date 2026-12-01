"""Candidate one-page local OCR projection. No automatic caller or live writes."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import struct
import tempfile
import time
import zlib
from functools import partial
from pathlib import Path

from scripts.research import technical_document_evidence as base
from scripts.research.review_technical_reprojection import (
    MAX_ORIGINAL,
    MAX_RECEIPT,
    read_pinned,
)

PDFINFO = '/opt/homebrew/bin/pdfinfo'
RENDER = '/opt/homebrew/bin/pdftoppm'
OCR = '/opt/homebrew/bin/tesseract'
LANG_DIR = Path('/opt/homebrew/share/tessdata')
DPI = 150
MAX_PIXELS = 4_000_000
MAX_PAGES = 20
MAX_TEXT = 100_000
MAX_TSV = 2 * 1024**2


def parse_metadata(raw: str, page: int) -> tuple[int,int,int]:
    pages = re.findall(r'^Pages:\s*(\d+)\s*$',raw,re.MULTILINE)
    encrypted = re.findall(r'^Encrypted:\s*(\w+).*$',raw,re.MULTILINE)
    sizes = re.findall(r'^Page\s+(\d+)\s+size:\s*([\d.]+) x ([\d.]+) pts(?:\s+.*)?$',raw,re.MULTILINE)
    rotations = re.findall(r'^Page\s+(\d+)\s+rot:\s*(-?\d+)\s*$',raw,re.MULTILINE)
    if (len(pages)!=1 or encrypted!=['no'] or len(sizes)!=1 or len(rotations)!=1
            or int(sizes[0][0])!=page or int(rotations[0][0])!=page or int(rotations[0][1])!=0):
        raise ValueError('PDF metadata ambiguous, encrypted or rotated')
    total=int(pages[0]);w,h=map(float,sizes[0][1:])
    if not 1<=page<=total<=MAX_PAGES or not all(math.isfinite(n) and 0<n<=3000 for n in (w,h)):
        raise ValueError('PDF page metadata outside bounds')
    width,height=math.ceil(w*DPI/72),math.ceil(h*DPI/72)
    if width*height>MAX_PIXELS:
        raise ValueError('raster pixel budget')
    return total,width,height


def parse_ppm(raw: bytes, expected: tuple[int,int]) -> tuple[int,int]:
    # pdftoppm emits binary P6, fixed three-channel eight-bit pixels.
    m=re.match(rb'P6\n([0-9]{1,6}) ([0-9]{1,6})\n255\n',raw)
    if not m:
        raise ValueError('unexpected raster header')
    w,h=map(int,m.groups())
    if (w,h)!=expected or w*h>MAX_PIXELS or len(raw)-m.end()!=3*w*h:
        raise ValueError('raster dimensions or length mismatch')
    return w,h


def encode_png(raw: bytes, expected: tuple[int,int]) -> bytes:
    """Lossless bounded RGB re-encoding of an already validated P6 raster."""
    w,h=parse_ppm(raw,expected)
    offset=raw.index(b'\n',raw.index(b'\n',raw.index(b'\n')+1)+1)+1
    pixels=memoryview(raw)[offset:]
    def chunk(kind,data):
        return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data)&0xffffffff)
    compressor=zlib.compressobj(level=1)
    compressed=bytearray();stride=w*3
    for row in range(h):
        compressed.extend(compressor.compress(b'\x00'+pixels[row*stride:(row+1)*stride].tobytes()))
    compressed.extend(compressor.flush())
    if len(compressed)>MAX_PIXELS*3+MAX_PIXELS//100+65536:
        raise ValueError('PNG byte budget')
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,2,0,0,0))
            +chunk(b'IDAT',bytes(compressed))+chunk(b'IEND',b''))


class OCRStepError(ValueError):
    def __init__(self,step: str):
        self.step=step
        super().__init__('OCR step failed: '+step)


def parse_tsv(raw: bytes, width: int, height: int) -> dict:
    text=raw.decode('utf8',errors='strict')
    header='level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext'
    lines=text.splitlines()
    if not lines or lines[0]!=header or len(lines)>20000:
        raise ValueError('unexpected OCR TSV')
    words=[];chars=0
    for line in lines[1:]:
        f=line.split('\t',11)
        if len(f)!=12:
            raise ValueError('invalid OCR TSV row')
        if f[0]!='5':
            continue
        page,block,para,ln,word,x,y,w,h=map(int,f[1:10]);confidence=float(f[10]);token=f[11]
        if (page!=1 or min(block,para,ln,word)<1 or min(x,y)<0 or min(w,h)<1
                or x+w>width or y+h>height or not 0<=confidence<=100 or not token.strip()):
            raise ValueError('invalid OCR word geometry or confidence')
        chars+=len(token)+1
        if chars>MAX_TEXT:
            raise ValueError('OCR text budget')
        words.append({'text':token,'confidence':confidence,'box':[x,y,w,h],'line':[block,para,ln]})
    value=' '.join(w['text'] for w in words)
    return {'text_sha256':base.digest(value.encode()),'chars':len(value),'word_count':len(words),
            'low_confidence_words':sum(w['confidence']<80 for w in words),
            'words':words,'matches':base.matches(value)}


def review_page(path: Path, expected_sha: str, page: int, *, stream=base.archive_stream, raster_format='ppm', engine_transport='file') -> dict:
    """Explicit direct PDF only; host admission and immutable output are external gates."""
    if type(page) is not int or not 1<=page<=MAX_PAGES or path.suffix.lower()!='.pdf':
        raise ValueError('one explicit PDF page required')
    if raster_format not in ('ppm','png'):
        raise ValueError('explicit supported raster format required')
    if engine_transport not in ('file','stdin') or (engine_transport=='stdin' and raster_format!='png'):
        raise ValueError('explicit PNG stdin transport required')
    raw=read_pinned(path,MAX_ORIGINAL)
    if base.digest(raw)!=expected_sha or not raw.startswith(b'%PDF-') or b'%%EOF' not in raw[-4096:]:
        raise ValueError('original identity or format mismatch')
    deadline=time.monotonic()+25
    def call(step,args,cap,**kwargs):
        left=deadline-time.monotonic()
        if left<=0:
            raise ValueError('OCR deadline')
        try:
            return stream(args,cap,timeout=min(12,left),**kwargs)
        except (OSError,ValueError,RuntimeError) as exc:
            raise OCRStepError(step) from exc
    languages={}
    for name in ('rus','eng'):
        data=read_pinned((LANG_DIR/(name+'.traineddata')).resolve(strict=True),64*1024**2)
        languages[name]=hashlib.sha256(data).hexdigest()
    version=call('engine_version',[OCR,'--version'],4096).decode('utf8').splitlines()[0]
    with tempfile.TemporaryDirectory(prefix='ta-ocr-review-') as tmp:
        pdf=Path(tmp)/'source.pdf';pdf.write_bytes(raw)
        info=call('pdf_metadata',[PDFINFO,'-f',str(page),'-l',str(page),str(pdf)],32768).decode('utf8')
        total,w,h=parse_metadata(info,page)
        raster=call('pdf_render',[RENDER,'-f',str(page),'-l',str(page),'-r',str(DPI),'-singlefile',str(pdf)],MAX_PIXELS*3+128)
        parse_ppm(raster,(w,h))
        engine_input=encode_png(raster,(w,h)) if raster_format=='png' else raster
        image=Path(tmp)/('page.'+raster_format);image.write_bytes(engine_input)
        args=[OCR,str(image),'stdout','--tessdata-dir',str(LANG_DIR),'-l','rus+eng','--psm','6','tsv']
        if engine_transport=='stdin':
            args[1]='stdin'
            with image.open('rb') as source:
                result=parse_tsv(call('engine_recognition',args,MAX_TSV,stdin=source),w,h)
        else:
            result=parse_tsv(call('engine_recognition',args,MAX_TSV),w,h)
    if read_pinned(path,MAX_ORIGINAL)!=raw:
        raise ValueError('original changed during OCR')
    return {'schema':'technical_ocr_page_review_v1','source_sha256':expected_sha,'page':page,'pages':total,
            'dpi':DPI,'width':w,'height':h,'raster_sha256':base.digest(raster),
            'engine':version,'languages':languages,'raster_format':raster_format,
            'engine_input_sha256':base.digest(engine_input),'engine_transport':engine_transport,'status':'needs_review',
            'production_authorized':False,'complete_extraction':False,**result}


def review_retained_page(source: Path, sha: str, page: int, *, capture_sha: str, prior_sha: str, reviewer=review_page) -> dict:
    """Require exact retained original, receipt and no-text evidence; no write."""
    if not all(re.fullmatch(r'[0-9a-f]{64}', x) for x in (sha, capture_sha, prior_sha)):
        raise ValueError('exact digest pins required')
    source=source.resolve(strict=True)
    inventory=source/'capture-receipts.json'
    prior_path=source/(sha+'.evidence.json')
    raw=read_pinned(inventory,MAX_RECEIPT)
    prior_raw=read_pinned(prior_path,MAX_RECEIPT)
    if base.digest(raw)!=capture_sha or base.digest(prior_raw)!=prior_sha:
        raise ValueError('source receipt pin mismatch')
    rows=[r for r in json.loads(raw) if r.get('capture_status')=='captured' and r.get('sha256')==sha]
    original=source/'originals'/(sha+'.pdf')
    if not rows or original.resolve()!=original or any(r.get('file')!=original.name for r in rows):
        raise ValueError('direct PDF source identity mismatch')
    original_bytes=read_pinned(original,MAX_ORIGINAL)
    if base.digest(original_bytes)!=sha or any(r.get('bytes')!=len(original_bytes) for r in rows):
        raise ValueError('original bytes mismatch')
    prior=json.loads(prior_raw)
    if (prior.get('source_sha256')!=sha or prior.get('parts')!=[]
            or prior.get('status')!='partial_review'
            or prior.get('review')!=[{'member':None,'reason':'no text layer'}]):
        raise ValueError('exact no-text review required')
    result=reviewer(original,sha,page)
    if (result.get('source_sha256')!=sha or result.get('page')!=page
            or result.get('schema')!='technical_ocr_page_review_v1'
            or result.get('production_authorized') is not False
            or result.get('complete_extraction') is not False or result.get('status')!='needs_review'):
        raise ValueError('OCR result identity or authority mismatch')
    if (read_pinned(inventory,MAX_RECEIPT)!=raw or read_pinned(prior_path,MAX_RECEIPT)!=prior_raw
            or read_pinned(original,MAX_ORIGINAL)!=original_bytes):
        raise ValueError('retained source changed')
    return {**result,'capture_receipt_sha256':capture_sha,'prior_evidence_sha256':prior_sha}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--sha256',required=True)
    parser.add_argument('--capture-sha',required=True)
    parser.add_argument('--prior-sha',required=True)
    parser.add_argument('--page',type=int,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--raster-format',choices=('ppm','png'),default='ppm')
    parser.add_argument('--engine-transport',choices=('file','stdin'),default='file')
    a=parser.parse_args()
    source=a.source.resolve(strict=True)
    output=a.output.absolute()
    if output.resolve()!=output or output.is_relative_to(source) or not output.parent.is_dir():
        raise ValueError('dedicated output required')
    if output.exists():
        raise FileExistsError('candidate already exists')
    if a.engine_transport=='stdin' and a.raster_format!='png':
        raise ValueError('explicit PNG stdin transport required')
    reviewer=partial(review_page,raster_format=a.raster_format,engine_transport=a.engine_transport)
    result=review_retained_page(source,a.sha256,a.page,capture_sha=a.capture_sha,prior_sha=a.prior_sha,reviewer=reviewer)
    fd=os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w',encoding='utf8') as f:
        json.dump(result,f,ensure_ascii=False,sort_keys=True)
        f.flush();os.fsync(f.fileno())


if __name__=='__main__':main()
