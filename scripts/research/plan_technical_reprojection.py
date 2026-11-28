"""Read-only, digest-bound inventory for staged reprojection; no extraction."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path

from scripts.research.review_technical_reprojection import MAX_RECEIPT, read_pinned

SMALL_BYTES = 1024**2
SMALL_FILES = 5
SUPPORTED = {'.doc', '.xls', '.docx', '.xlsx', '.pdf', '.zip', '.rar', '.7z'}


def plan(source: Path, *, exclude: frozenset[str] = frozenset()) -> dict:
    source = source.resolve(strict=True)
    raw = read_pinned(source/'capture-receipts.json',MAX_RECEIPT)
    receipts = json.loads(raw)
    if not isinstance(receipts,list) or len(receipts)>10000:
        raise ValueError('receipt inventory bound')
    unique = {}
    for row in receipts:
        if row.get('capture_status') != 'captured':
            continue
        sha = row.get('sha256',''); name = row.get('file','')
        if (not re.fullmatch(r'[a-f0-9]{64}',sha) or Path(name).suffix.lower() not in SUPPORTED
                or name != sha + Path(name).suffix.lower() or type(row.get('bytes')) is not int):
            raise ValueError('invalid captured identity')
        identity = (name,row['bytes'])
        if sha in unique and unique[sha]!=identity:
            raise ValueError('conflicting captured identity')
        unique[sha]=identity
    tasks=[]
    for sha,(name,size) in sorted(unique.items()):
        prior_raw=read_pinned(source/(sha+'.evidence.json'),MAX_RECEIPT)
        prior=json.loads(prior_raw)
        if prior.get('source_sha256')!=sha:
            raise ValueError('prior evidence identity mismatch')
        p=source/'originals'/name
        if p.is_symlink() or p.resolve()!=p or not p.is_file() or p.stat().st_size!=size or not 0<size<=25*1024**2:
            raise ValueError('retained original size/path mismatch')
        reasons=prior.get('review',[])
        ext=Path(name).suffix.lower()
        action='manual_review'; expanded=None; count=None
        if sha in exclude:
            action='previously_verified'
        elif prior.get('status')=='extracted':
            action='already_extracted'
        elif ext=='.zip':
            with zipfile.ZipFile(p) as z:
                infos=z.infolist()
                count=len(infos);expanded=sum(i.file_size for i in infos)
                suffixes={Path(i.filename).suffix.lower() for i in infos if not i.is_dir()}
                if (count<=SMALL_FILES and expanded<=SMALL_BYTES and expanded<=size*200
                        and not any(i.flag_bits&1 for i in infos)
                        and suffixes<={'.doc','.docx','.xls','.xlsx','.pdf'}):
                    action='small_office_pdf'
                elif '.zip' in suffixes:
                    action='nested_zip_review'
                elif suffixes & {'.rar','.7z'}:
                    action='nested_external_review'
                else:
                    action='larger_zip_review'
        elif ext=='.pdf':
            action='pdf_text_review'
        tasks.append({'sha256':sha,'prior_evidence_sha256':hashlib.sha256(prior_raw).hexdigest(),
                      'extension':ext,'bytes':size,'declared_expanded_bytes':expanded,'entry_count':count,
                      'prior_status':prior.get('status'),'review_count':len(reasons),'action':action})
    if read_pinned(source/'capture-receipts.json',MAX_RECEIPT)!=raw:
        raise ValueError('capture inventory changed')
    tasks.sort(key=lambda x:(x['action'],x['declared_expanded_bytes'] or x['bytes'],x['sha256']))
    return {'schema':'technical_reprojection_plan_v1','capture_receipt_sha256':hashlib.sha256(raw).hexdigest(),
            'tasks':tasks,'production_authorized':False,'original_hashes_verified':False}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True)
    p.add_argument('--exclude',action='append',default=[]);args=p.parse_args()
    print(json.dumps(plan(args.source,exclude=frozenset(args.exclude))))


if __name__=='__main__':main()
