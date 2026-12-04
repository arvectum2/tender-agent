"""Explicit single retained-page OCR stage, no automatic invocation or live writes."""
from __future__ import annotations

import hashlib
import os
import re
from contextlib import ExitStack

from scripts.ops import geh_ocr_reconciliation as reconciliation
from scripts.ops import geh_reprojection_stage as offline
from scripts.ops import geh_technical_recurrence as host

OCR_REPO = host.SAFE / 'worktrees/ta-geh-ocr-review-20261128'
OCR_SHA = '981b0791c25a8d05091469ff79d9a82aaca269b6'
OUTPUT_ROOT = host.SAFE / 'ocr-review-candidates'


def verify_result(result, sha, page, capture_sha, prior_sha):
    if (type(page) is not int or not 1<=page<=20
            or any(type(result.get(k)) is not int for k in
                   ('page','pages','dpi','width','height','word_count','chars','low_confidence_words'))):
        raise ValueError('OCR counts must be exact integers')
    if (result.get('schema')!='technical_ocr_page_review_v1'
            or result.get('source_sha256')!=sha or result.get('page')!=page
            or result.get('capture_receipt_sha256')!=capture_sha
            or result.get('prior_evidence_sha256')!=prior_sha
            or result.get('status')!='needs_review' or result.get('production_authorized') is not False
            or result.get('complete_extraction') is not False):
        raise ValueError('OCR identity or authority mismatch')
    if result.get('raster_format')!='png' or result.get('engine_transport')!='stdin':
        raise ValueError('OCR transport identity mismatch')
    for k in ('raster_sha256','engine_input_sha256','text_sha256'):
        if not re.fullmatch(r'[a-f0-9]{64}',result.get(k,'')):
            raise ValueError('OCR digest missing')
    languages=result.get('languages')
    if (not isinstance(result.get('engine'),str) or not re.fullmatch(r'tesseract [0-9]+\.[0-9]+\.[0-9]+(?:[-+][a-zA-Z0-9.]+)?',result['engine'])
            or not isinstance(languages,dict) or set(languages)!={'rus','eng'}
            or any(not isinstance(v,str) or not re.fullmatch(r'[a-f0-9]{64}',v) for v in languages.values())):
        raise ValueError('OCR engine or language evidence missing')
    w,h=result.get('width'),result.get('height')
    if (type(w) is not int or type(h) is not int or min(w,h)<1 or w*h>4_000_000
            or result.get('dpi')!=150 or not page<=result.get('pages',0)<=20):
        raise ValueError('OCR raster bounds')
    words=result.get('words')
    if not isinstance(words,list) or len(words)!=result.get('word_count') or len(words)>20000:
        raise ValueError('OCR word count mismatch')
    for word in words:
        if not isinstance(word,dict):
            raise TypeError('invalid OCR word')
        box,line,confidence,token=(word.get(k) for k in ('box','line','confidence','text'))
        if (not isinstance(box,list) or len(box)!=4 or any(type(x) is not int for x in box)
                or not isinstance(line,list) or len(line)!=3 or any(type(x) is not int or x<1 for x in line)
                or type(confidence) not in (int,float) or not 0<=confidence<=100
                or not isinstance(token,str) or not token.strip() or any(ord(c)<32 for c in token)):
            raise ValueError('invalid OCR word evidence')
        x,y,bw,bh=box
        if min(x,y)<0 or min(bw,bh)<1 or x+bw>w or y+bh>h:
            raise ValueError('OCR word outside raster')
    text=' '.join(x['text'] for x in words)
    if (len(text)!=result.get('chars') or len(text)>100000
            or hashlib.sha256(text.encode()).hexdigest()!=result['text_sha256']
            or sum(x['confidence']<80 for x in words)!=result.get('low_confidence_words')):
        raise ValueError('OCR text reconciliation failed')
    return {k:result[k] for k in ('source_sha256','page','chars','word_count','low_confidence_words','raster_sha256','engine_input_sha256','raster_format','engine_transport','text_sha256')}


def _receipt(summary, candidate_sha, capture_sha, prior_sha, retry_claim=None):
    receipt={**summary,'status':'review_only','production_authorized':False,'research_sha':OCR_SHA,
             'capture_receipt_sha256':capture_sha,'prior_evidence_sha256':prior_sha,'candidate_sha256':candidate_sha,
             'quality_status':'no_text' if summary['word_count']==0 else ('low_confidence_present' if summary['low_confidence_words'] else 'human_review_required'),
             'index_authorized':False}
    if retry_claim is not None:
        receipt['retry_claim_sha256']=reconciliation.canonical_sha(retry_claim)
    return receipt


def _completed_retry(root, old):
    claim=reconciliation.read_consumed_claim(root,old,research_sha=OCR_SHA)
    d=claim['decision']
    new=root/d['new_stage_id']
    if (not new.is_dir() or new.is_symlink() or new.resolve()!=new
            or new.stat().st_uid!=os.getuid() or new.stat().st_mode&0o077
            or {p.name for p in new.iterdir()}!={'receipt.json','candidate.json'}):
        raise ValueError('unreconciled retry successor')
    result,digest=host._json_digest(new/'candidate.json')
    summary=verify_result(result,d['source_sha256'],d['page'],d['capture_receipt_sha256'],d['prior_evidence_sha256'])
    receipt=_receipt(summary,digest,d['capture_receipt_sha256'],d['prior_evidence_sha256'],claim)
    if reconciliation.canonical_sha(host._json(new/'receipt.json',65536))!=reconciliation.canonical_sha(receipt):
        raise ValueError('completed retry evidence mismatch')
    return receipt


def run_stage(*, sha, page, capture_sha, prior_sha, stage_id, retry_decision=None):
    """Explicit owner approval required; retry decision hashes bind, not authenticate."""
    if (not all(re.fullmatch(r'[a-f0-9]{64}',x) for x in (sha,capture_sha,prior_sha))
            or type(page) is not int or not 1<=page<=20
            or not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',stage_id)):
        raise ValueError('exact OCR stage identity required')
    host.preflight(host.ROOT,host.RESOURCE,host.DAILY_ROOT,host.DEPLOY)
    host.checked_head(OCR_REPO,OCR_SHA)
    out=host.worker_dir(host.ROOT)
    with ExitStack() as stack:
        paths=(*host.cooperation_paths(host.ROOT,host.RESOURCE,host.DAILY_ROOT),out/'executor.lock')
        fds=tuple(stack.enter_context(host.existing_lease(p)) for p in paths)
        host.preflight(host.ROOT,host.RESOURCE,host.DAILY_ROOT,host.DEPLOY)
        if not OUTPUT_ROOT.is_dir() or OUTPUT_ROOT.resolve()!=OUTPUT_ROOT or OUTPUT_ROOT.is_symlink():
            raise ValueError('private OCR root must be provisioned separately')
        st=OUTPUT_ROOT.stat()
        if st.st_uid!=os.getuid() or st.st_mode&0o077:
            raise ValueError('unsafe OCR root')
        previous=list(OUTPUT_ROOT.iterdir())
        if len(previous)>=256:
            raise ValueError('OCR stage inventory limit')
        retry_claim=None
        if retry_decision is not None:
            retry_claim=reconciliation.verify_retry_decision(OUTPUT_ROOT,decision=retry_decision,sha=sha,page=page,
                capture_sha=capture_sha,prior_sha=prior_sha,research_sha=OCR_SHA,stage_id=stage_id)
        # Retired markers are not completed stages. Verify their successor chains first,
        # then check each completed stage exactly once, including ordinary receipts.
        successors={}
        completed=[]
        for old in previous:
            if retry_claim is not None and old.name==retry_decision['old_stage_id']:
                continue
            if (not old.is_dir() or old.is_symlink() or old.resolve()!=old
                    or old.stat().st_uid!=os.getuid() or old.stat().st_mode&0o077
                    or not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',old.name)):
                raise ValueError('unreconciled or unsafe OCR stage')
            if host._present(old/'inflight.json'):
                if not host._present(old/'retry-claim.json'):
                    raise ValueError('unreconciled OCR stage')
                r=_completed_retry(OUTPUT_ROOT,old)
                claim=reconciliation.read_consumed_claim(OUTPUT_ROOT,old,research_sha=OCR_SHA)
                successor=claim['decision']['new_stage_id']
                if successor in successors:
                    raise ValueError('duplicate retry successor')
                successors[successor]=r
            else:
                completed.append(old)
        seen=set()
        for old in completed:
            if {p.name for p in old.iterdir()}!={'receipt.json','candidate.json'}:
                raise ValueError('invalid prior OCR stage inventory')
            r=host._json(old/'receipt.json',65536)
            if old.name in successors:
                expected=successors[old.name]
            else:
                result,digest=host._json_digest(old/'candidate.json')
                identity=tuple(result.get(k) for k in ('source_sha256','capture_receipt_sha256','prior_evidence_sha256'))
                if any(not isinstance(x,str) or not re.fullmatch(r'[a-f0-9]{64}',x) for x in identity):
                    raise ValueError('invalid prior OCR source identity')
                source,capture,prior=identity
                summary=verify_result(result,source,result.get('page'),capture,prior)
                expected=_receipt(summary,digest,capture,prior)
            if reconciliation.canonical_sha(r)!=reconciliation.canonical_sha(expected):
                raise ValueError('invalid prior OCR receipt')
            key=(expected['source_sha256'],expected['page'])
            if key in seen:
                raise ValueError('duplicate completed OCR page')
            seen.add(key)
        if not set(successors)<={old.name for old in completed}:
            raise ValueError('missing retry successor')
        if (sha,page) in seen:
            raise ValueError('OCR page already reviewed')
        stage=OUTPUT_ROOT/stage_id
        if retry_claim is not None:
            if host._present(stage):
                raise ValueError('retry target already exists')
            old=OUTPUT_ROOT/retry_decision['old_stage_id']
            host._write_new(old/'retry-claim.json',retry_claim)
            fd=os.open(old,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:os.fsync(fd)
            finally:os.close(fd)
            if host._json(old/'retry-claim.json',65536)!=retry_claim:
                raise ValueError('retry claim readback mismatch')
        stage.mkdir(mode=0o700,exist_ok=False)
        host._sync_directory(OUTPUT_ROOT)
        host._write_new(stage/'inflight.json',{'source_sha256':sha,'page':page,'capture_receipt_sha256':capture_sha,
            'prior_evidence_sha256':prior_sha,'research_sha':OCR_SHA,'production_authorized':False})
        target=stage/'candidate.json'
        offline.run_child(['-m','scripts.research.ocr_page_review','--source',str(out),'--sha256',sha,
                           '--capture-sha',capture_sha,'--prior-sha',prior_sha,'--page',str(page),
                           '--raster-format','png','--engine-transport','stdin','--output',str(target)],fds=fds,cwd=OCR_REPO)
        result,candidate_sha=host._json_digest(target,durable=True)
        summary=verify_result(result,sha,page,capture_sha,prior_sha)
        host.checked_head(OCR_REPO,OCR_SHA)
        receipt=_receipt(summary,candidate_sha,capture_sha,prior_sha,retry_claim)
        host._write_new(stage/'receipt.json',receipt)
        (stage/'inflight.json').unlink()
        host._sync_directory(stage)
        return receipt
