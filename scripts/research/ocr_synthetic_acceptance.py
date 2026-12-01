"""Disposable bilingual image-only PDF fixture; no retained inputs or writes."""
from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from scripts.research.ocr_page_review import review_page
from scripts.research.technical_document_evidence import digest

REFERENCE = 'Техническое задание УКРМ 400 кВАр STATCOM 10 kV 50 Hz'
CRITICAL = ('УКРМ', '400', 'кВАр', 'STATCOM', '10', 'kV', '50', 'Hz')
FONT = Path('/System/Library/Fonts/Supplemental/Arial Unicode.ttf')


def edit_distance(a: str, b: str) -> int:
    row = list(range(len(b)+1))
    for i, x in enumerate(a, 1):
        nxt = [i]
        for j, y in enumerate(b, 1):
            nxt.append(min(nxt[-1]+1,row[j]+1,row[j-1]+(x!=y)))
        row=nxt
    return row[-1]


def main(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument('--raster-format',choices=('ppm','png'),default='ppm')
    parser.add_argument('--engine-transport',choices=('file','stdin'),default='file')
    args=parser.parse_args(argv)
    from PIL import Image, ImageDraw, ImageFont

    with tempfile.TemporaryDirectory(prefix='ta-ocr-fixture-') as tmp:
        p=Path(tmp)/'image-only.pdf'
        image=Image.new('RGB',(1000,400),'white')
        draw=ImageDraw.Draw(image);font=ImageFont.truetype(str(FONT),40)
        draw.text((35,45),'Техническое задание',fill='black',font=font)
        draw.text((35,110),'УКРМ 400 кВАр',fill='black',font=font)
        draw.text((35,175),'STATCOM 10 kV 50 Hz',fill='black',font=font)
        image.save(p,'PDF',resolution=150.0)
        sha=digest(p.read_bytes());r=review_page(p,sha,1,raster_format=args.raster_format,engine_transport=args.engine_transport)
        text=' '.join(w['text'] for w in r['words'])
        errors=edit_distance(REFERENCE,text)
        terms={term:term in text.split() for term in CRITICAL}
        result={'schema':'synthetic_ocr_acceptance_v1','source_sha256':sha,
                'raster_sha256':r['raster_sha256'],'raster_format':r['raster_format'],'engine_transport':r['engine_transport'],'engine_input_sha256':r['engine_input_sha256'],'engine':r['engine'],'languages':r['languages'],
                'reference_chars':len(REFERENCE),'recognized_chars':len(text),'edit_distance':errors,
                'cer':errors/len(REFERENCE),'critical_exact':terms,'low_confidence_words':r['low_confidence_words'],
                'word_count':r['word_count'],'recognized_synthetic_text':text,
                'passed':errors/len(REFERENCE)<=0.05 and all(terms.values()),
                'production_authorized':False}
        print(json.dumps(result,ensure_ascii=False))
        return 0 if result['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
