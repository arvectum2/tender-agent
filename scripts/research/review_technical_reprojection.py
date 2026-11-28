"""One explicit retained original, offline comparison only; never replaces live evidence."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

from scripts.research.technical_document_evidence import extract

MAX_ORIGINAL = 25 * 1024**2
MAX_RECEIPT = 16 * 1024**2


def read_pinned(path, limit):
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise ValueError('invalid retained file')
    with path.open('rb') as f:
        raw = f.read(limit+1)
    if len(raw) > limit:
        raise ValueError('retained file exceeds limit')
    return raw


def compare(out, sha, *, extractor=extract):
    if not re.fullmatch(r'[0-9a-f]{64}', sha):
        raise ValueError('exact original SHA required')
    out = out.resolve(strict=True)
    inventory = out/'capture-receipts.json'
    receipts = read_pinned(inventory, MAX_RECEIPT)
    rows = [r for r in json.loads(receipts) if r.get('capture_status')=='captured' and r.get('sha256')==sha]
    if not rows or len({r.get('file') for r in rows})!=1:
        raise ValueError('original source receipt unavailable or ambiguous')
    filename = rows[0]['file']
    if not re.fullmatch(re.escape(sha)+r'\.(zip|rar|7z|doc|docx|xls|xlsx|pdf)',filename):
        raise ValueError('invalid original filename')
    original=out/'originals'/filename
    prior_path=out/(sha+'.evidence.json')
    raw=read_pinned(original,MAX_ORIGINAL)
    if hashlib.sha256(raw).hexdigest()!=sha or any(r.get('bytes')!=len(raw) for r in rows):
        raise ValueError('original identity mismatch')
    prior_raw=read_pinned(prior_path,MAX_RECEIPT)
    prior=json.loads(prior_raw)
    if prior.get('source_sha256')!=sha:
        raise ValueError('prior evidence source mismatch')
    current=extractor(original,sha)
    if current.get('source_sha256')!=sha:
        raise ValueError('candidate evidence source mismatch')
    if (read_pinned(inventory,MAX_RECEIPT)!=receipts or read_pinned(prior_path,MAX_RECEIPT)!=prior_raw
            or read_pinned(original,MAX_ORIGINAL)!=raw):
        raise ValueError('retained evidence changed during comparison')
    def metrics(e):
        parts=e['parts']
        return {'status':e['status'],'parts':len(parts),'chars':sum(p['chars'] for p in parts),
                'review':len(e['review']), 'lexical_hits':sum(len(hits) for p in parts for hits in p['matches'].values())}
    return {'schema':'technical_reprojection_review_v1','source_sha256':sha,
            'prior_evidence_sha256':hashlib.sha256(prior_raw).hexdigest(),
            'capture_receipt_sha256':hashlib.sha256(receipts).hexdigest(),
            'before':metrics(prior),'after':metrics(current),'candidate_evidence':current,
            'production_authorized':False,'lexical_hits_confirmed_scope':False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--sha256',required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--nested-archive-review','--nested-zip-review',dest='nested_archive_review',action='store_true')
    a=p.parse_args()
    source=a.source.resolve(strict=True)
    output=a.output.resolve()
    if output.is_relative_to(source) or a.output.is_symlink():
        raise ValueError('output must be outside live evidence')
    if a.nested_archive_review:
        from scripts.research.nested_technical_review import extract as nested_extract

        result=compare(source,a.sha256,extractor=nested_extract)
    else:
        result=compare(source,a.sha256)
    with a.output.open('x',encoding='utf8') as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
    print(json.dumps({k:v for k,v in result.items() if k!='candidate_evidence'}))


if __name__=='__main__':main()
