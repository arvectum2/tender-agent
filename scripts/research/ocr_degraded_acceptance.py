"""Deterministic synthetic OCR degradation cases; one explicit case per run."""
from __future__ import annotations

import argparse
import io
import json
import tempfile
from pathlib import Path

from scripts.research.ocr_page_review import review_page
from scripts.research.ocr_synthetic_acceptance import FONT, edit_distance
from scripts.research.technical_document_evidence import digest

LINES = ('Техническое задание УКРМ 400 кВАр', 'STATCOM 10 kV 50 Hz',
         'Коэффициент мощности 0,95 THD 5%')
REFERENCE = ' '.join(LINES)
CRITICAL = ('УКРМ', '400', 'кВАр', 'STATCOM', '10', 'kV', '50', 'Hz', '0,95', 'THD', '5%')
CASES = ('low_resolution', 'low_contrast', 'skew', 'jpeg')


def fixture(case):
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    if case not in CASES:
        raise ValueError('unknown fixture')
    image = Image.new('RGB', (1200, 480), 'white')
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(str(FONT), 37)
    for i, line in enumerate(LINES):
        draw.text((45, 50+i*85), line, fill='black', font=font)
    if case == 'low_resolution':
        return image.resize((600,240),Image.Resampling.BILINEAR).resize(image.size,Image.Resampling.BILINEAR)
    if case == 'low_contrast':
        return Image.blend(image,Image.new('RGB',image.size,(200,200,200)),0.55).filter(ImageFilter.GaussianBlur(0.6))
    if case == 'skew':
        return image.rotate(2.0, resample=Image.Resampling.BICUBIC, fillcolor='white')
    stream = io.BytesIO()
    image.save(stream,'JPEG',quality=15)
    stream.seek(0)
    with Image.open(stream) as compressed:
        return compressed.convert('RGB')


def assess(text):
    errors = edit_distance(REFERENCE,text)
    tokens = text.split()
    critical = {word:word in tokens for word in CRITICAL}
    return {'reference_chars':len(REFERENCE),'recognized_chars':len(text),'edit_distance':errors,
            'cer':errors/len(REFERENCE),'critical_exact':critical,
            'passed':errors/len(REFERENCE)<=0.05 and all(critical.values())}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--case',choices=CASES,required=True)
    p.add_argument('--raster-format',choices=('ppm','png'),default='ppm')
    p.add_argument('--engine-transport',choices=('file','stdin'),default='file');a=p.parse_args()
    if a.engine_transport=='stdin' and a.raster_format!='png':
        raise ValueError('explicit PNG stdin transport required')
    with tempfile.TemporaryDirectory(prefix='ta-ocr-degraded-') as tmp:
        path=Path(tmp)/'fixture.pdf';image=fixture(a.case);image.save(path,'PDF',resolution=150.0)
        sha=digest(path.read_bytes());r=review_page(path,sha,1,raster_format=a.raster_format,engine_transport=a.engine_transport)
        text=' '.join(w['text'] for w in r['words'])
        result={'schema':'synthetic_ocr_degraded_acceptance_v1','case':a.case,'source_sha256':sha,
                'raster_sha256':r['raster_sha256'],'raster_format':r['raster_format'],
                'engine_transport':r['engine_transport'],'engine_input_sha256':r['engine_input_sha256'],'engine':r['engine'],'languages':r['languages'],
                'low_confidence_words':r['low_confidence_words'],'word_count':r['word_count'],
                'recognized_synthetic_text':text,'production_authorized':False,**assess(text)}
        print(json.dumps(result,ensure_ascii=False))
        return 0 if result['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
