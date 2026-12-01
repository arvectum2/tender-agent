"""Synthetic-only deskew comparison. No retained-page caller or index authority."""
from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path

from scripts.research import ocr_degraded_acceptance as degraded
from scripts.research.ocr_page_review import MAX_PIXELS, review_page
from scripts.research.ocr_synthetic_acceptance import FONT, edit_distance

HOLDOUTS={'holdout_negative':-1.5,'holdout_positive':2.5,'holdout_straight':0.0}
LINES=('Трансформатор ТМГ 630 кВА','Напряжение 6 kV 50 Hz','Ток 125 A IP54')
CRITICAL=('ТМГ','630','кВА','6','kV','50','Hz','125','A','IP54')


def deskew(image):
    """Frozen diagnostic grid; never use confidence or reference text to select."""
    from PIL import Image

    if image.mode!='RGB' or min(image.size)<1 or image.width*image.height>MAX_PIXELS:
        raise ValueError('bounded RGB raster required')
    small=image.convert('L');small.thumbnail((600,240))
    def score(angle):
        g=small.rotate(angle,resample=Image.Resampling.BILINEAR,fillcolor=255)
        w,h=g.size;b=g.tobytes()
        rows=[sum(255-x for x in b[y*w:(y+1)*w]) for y in range(h)]
        return sum(v*v for v in rows)/max(1,sum(rows)**2)
    base=score(0);best=max((i/2 for i in range(-6,7)),key=lambda a:(score(a),-abs(a)))
    gain=score(best)/max(base,1e-12)
    if gain<1.05:best=0
    fixed=image.rotate(best,resample=Image.Resampling.BICUBIC,fillcolor='white') if best else image
    return fixed,{'angle_degrees':best,'projection_gain':gain,'coordinate_space':'corrected_raster' if best else 'original_raster',
                  'original_rgb_sha256':hashlib.sha256(image.tobytes()).hexdigest(),
                  'corrected_rgb_sha256':hashlib.sha256(fixed.tobytes()).hexdigest()}


def holdout(case):
    from PIL import Image, ImageDraw, ImageFont

    image=Image.new('RGB',(1200,480),'white');draw=ImageDraw.Draw(image);font=ImageFont.truetype(str(FONT),37)
    for i,line in enumerate(LINES):draw.text((45,50+i*85),line,fill='black',font=font)
    return image.rotate(HOLDOUTS[case],resample=Image.Resampling.BICUBIC,fillcolor='white')


def compare(case):
    if case in HOLDOUTS:
        image=holdout(case);reference=' '.join(LINES);critical=CRITICAL
    elif case in degraded.CASES:
        image=degraded.fixture(case);reference=degraded.REFERENCE;critical=degraded.CRITICAL
    else:raise ValueError('unknown synthetic case')
    fixed,transform=deskew(image);arms={}
    with tempfile.TemporaryDirectory(prefix='geh-deskew-ab-') as tmp:
        for name,im in (('baseline',image),('candidate',fixed)):
            p=Path(tmp)/(name+'.pdf');im.save(p,'PDF',resolution=150.0)
            r=review_page(p,hashlib.sha256(p.read_bytes()).hexdigest(),1,raster_format='png',engine_transport='stdin')
            text=' '.join(w['text'] for w in r['words']);cer=edit_distance(reference,text)/len(reference)
            exact={k:k in text.split() for k in critical}
            arms[name]={'cer':cer,'critical_exact':exact,'passed':cer<=.05 and all(exact.values()),
                        'source_sha256':r['source_sha256'],'raster_sha256':r['raster_sha256'],
                        'engine_input_sha256':r['engine_input_sha256'],'low_confidence_words':r['low_confidence_words'],
                        'engine':r['engine'],'languages':r['languages']}
    b,c=arms['baseline'],arms['candidate']
    passed=c['passed'] and c['cer']<=b['cer'] and all(not v or c['critical_exact'][k] for k,v in b['critical_exact'].items())
    return {'schema':'synthetic_deskew_comparison_v1','case':case,'transform':transform,'arms':arms,
            'passed':passed,'production_authorized':False,'index_authorized':False}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--case',choices=(*degraded.CASES,*HOLDOUTS),required=True)
    r=compare(p.parse_args().case);print(json.dumps(r,sort_keys=True));return 0 if r['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
