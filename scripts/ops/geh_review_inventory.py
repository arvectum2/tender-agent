"""Read-only reconciliation of completed offline review stages, never executes work."""
from __future__ import annotations

import hashlib
import os
import re
from collections import Counter
from pathlib import Path

from scripts.ops import geh_reprojection_stage as offline
from scripts.ops import geh_technical_recurrence as host


def file_sha(path, limit=host.MAX_RECEIPTS_BYTES):
    host._trusted_file(path,limit=limit)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        raw=f.read(limit+1)
    if len(raw)>limit:
        raise ValueError('file exceeds digest bound')
    return hashlib.sha256(raw).hexdigest()


def metrics(evidence):
    parts=evidence['parts']
    return {'status':evidence['status'],'parts':len(parts),'chars':sum(p['chars'] for p in parts),
            'review':len(evidence['review']),
            'lexical_hits':sum(len(v) for p in parts for v in p['matches'].values())}


def reconcile(root: Path, source: Path, *, expected_plan_sha: str, expected_capture_sha: str):
    if root.resolve()!=root or root.is_symlink() or not root.is_dir() or root.stat().st_uid!=os.getuid() or root.stat().st_mode&0o077:
        raise ValueError('unsafe private stage root')
    stages=sorted(root.iterdir())
    if not 1<=len(stages)<=offline.MAX_STAGES:
        raise ValueError('stage inventory bound')
    capture=source/'capture-receipts.json'
    if file_sha(capture)!=expected_capture_sha:
        raise ValueError('capture inventory pin changed')
    seen=set(offline.VERIFIED);verified=[];reference_plan=None
    for stage in stages:
        if (stage.resolve()!=stage or not stage.is_dir() or stage.is_symlink()
                or stage.stat().st_uid!=os.getuid() or stage.stat().st_mode&0o077
                or not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',stage.name) or host._present(stage/'inflight.json')):
            raise ValueError('unsafe or incomplete stage')
        receipt=host._json(stage/'receipt.json',65536)
        plan=host._json(stage/'observed-plan.json')
        if (receipt.get('status')!='review_only' or receipt.get('production_authorized') is not False
                or receipt.get('research_sha')!=offline.REVIEW_SHA or receipt.get('plan_sha256')!=expected_plan_sha
                or offline.plan_digest(plan)!=expected_plan_sha or plan.get('capture_receipt_sha256')!=expected_capture_sha):
            raise ValueError('stage plan or authority mismatch')
        if reference_plan is None:reference_plan=plan
        requested=tuple(x['sha256'] for x in receipt['results'])
        selected=offline.select_tasks(plan,requested,expected_plan_sha)
        if seen.intersection(requested):
            raise ValueError('duplicate reviewed original')
        expected_files={'receipt.json','observed-plan.json',*(sha+'.json' for sha in requested)}
        if {p.name for p in stage.iterdir()}!=expected_files:
            raise ValueError('unexpected stage file inventory')
        for task,row in zip(selected,receipt['results'],strict=True):
            sha=task['sha256'];path=stage/(sha+'.json');r=host._json(path)
            old_path=source/(sha+'.evidence.json');original=source/'originals'/(sha+task['extension'])
            if (file_sha(old_path)!=task['prior_evidence_sha256'] or file_sha(original,25*1024**2)!=sha
                    or original.stat().st_size!=task['bytes']):
                raise ValueError('retained source pin changed')
            if (offline.verify_candidate(r,task,expected_capture_sha)!=row
                    or metrics(host._json(old_path))!=r['before'] or metrics(r['candidate_evidence'])!=r['after']):
                raise ValueError('candidate metric mismatch')
            verified.append({'sha256':sha,'stage':stage.name,'status':r['after']['status'],
                             'candidate_sha256':file_sha(path),'before':r['before'],'after':r['after']})
        seen.update(requested)
    if file_sha(capture)!=expected_capture_sha:
        raise ValueError('capture inventory changed during reconciliation')
    queue=[t for t in reference_plan['tasks'] if t['sha256'] not in seen and t['action']!='already_extracted']
    return {'schema':'geh_review_inventory_v1','stage_count':len(stages),'verified_candidates':verified,
            'remaining_by_action':dict(Counter(t['action'] for t in queue)),
            'next_small':[t['sha256'] for t in queue if t['action']=='small_office_pdf'][:offline.MAX_BATCH],
            'production_authorized':False,'historical_probes_count':len(offline.VERIFIED)}
