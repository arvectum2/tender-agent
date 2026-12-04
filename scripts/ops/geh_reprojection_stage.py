"""Source-only small offline stage; no schedule or live evidence replacement."""
from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import subprocess
from contextlib import ExitStack

from scripts.ops import geh_technical_recurrence as host

REVIEW_REPO = host.SAFE / 'worktrees/ta-geh-technical-extraction-20261128'
REVIEW_SHA = 'f8114719271eb5bd9ce881d0bff20c7a7d95c39a'
OUTPUT_ROOT = host.SAFE / 'reprojection-candidates'
MAX_BATCH = 3
MAX_SECONDS = 30
MAX_STAGES = 256
VERIFIED = frozenset({'d684aaf3fe566f43d6beac31c83da516ccd7bcd7c3604634f71c271efe64bf09',
                      '7a5113665d563caeed893574a08067d381c60d42065ad3615eb3d36b919f5a9a'})


def plan_digest(plan: dict) -> str:
    return hashlib.sha256(json.dumps(plan,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def select_tasks(plan: dict, requested: tuple[str,...], expected_plan_sha256: str) -> list[dict]:
    if (plan.get('schema') != 'technical_reprojection_plan_v1' or plan.get('production_authorized') is not False
            or plan_digest(plan) != expected_plan_sha256 or not 1<=len(requested)<=MAX_BATCH
            or len(set(requested)) != len(requested)):
        raise ValueError('exact small-stage plan required')
    tasks = {x['sha256']:x for x in plan['tasks']}
    if len(tasks)!=len(plan['tasks']):
        raise ValueError('duplicate task identity')
    selected=[]
    for sha in requested:
        t=tasks.get(sha,{})
        if (not re.fullmatch(r'[a-f0-9]{64}',sha) or sha in VERIFIED or t.get('action')!='small_office_pdf'
                or t.get('extension')!='.zip' or type(t.get('entry_count')) is not int
                or not 1<=t['entry_count']<=5 or type(t.get('declared_expanded_bytes')) is not int
                or not 0<t['declared_expanded_bytes']<=1024**2 or type(t.get('bytes')) is not int
                or not 0<t['bytes']<=25*1024**2):
            raise ValueError('task outside small stage')
        selected.append(t)
    return selected


def run_child(args, *, fds, cwd, stdout=subprocess.DEVNULL):
    env={'HOME':str(host.HOME),'PATH':'/opt/homebrew/bin:/usr/bin:/bin',
         'PYTHONDONTWRITEBYTECODE':'1','PYTHONNOUSERSITE':'1'}
    with subprocess.Popen([str(host.PYTHON),*args],cwd=cwd,env=env,pass_fds=fds,
                          start_new_session=True,stdout=stdout,stderr=subprocess.DEVNULL) as proc:
        try:
            code=proc.wait(timeout=MAX_SECONDS)
        except subprocess.TimeoutExpired:
            try: os.killpg(proc.pid,signal.SIGKILL)
            except ProcessLookupError: pass
            proc.wait()
            raise
        if code:
            raise RuntimeError('offline child failed; reconcile stage')


def verify_candidate(result: dict, task: dict, capture_sha: str) -> dict:
    if (result.get('schema')!='technical_reprojection_review_v1'
            or result.get('source_sha256')!=task['sha256']
            or result.get('prior_evidence_sha256')!=task['prior_evidence_sha256']
            or result.get('capture_receipt_sha256')!=capture_sha
            or result.get('production_authorized') is not False
            or result.get('lexical_hits_confirmed_scope') is not False
            or result.get('candidate_evidence',{}).get('source_sha256')!=task['sha256']):
        raise ValueError('candidate source or authority mismatch')
    return {'sha256':task['sha256'],'before':result['before'],'after':result['after']}


def run_stage(plan: dict, requested: tuple[str,...], *, expected_plan_sha256: str, stage_id: str) -> dict:
    """Explicit operator-only call; requires separate execution approval."""
    selected=select_tasks(plan,requested,expected_plan_sha256)
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',stage_id):
        raise ValueError('invalid stage identity')
    host.preflight(host.ROOT,host.RESOURCE,host.DAILY_ROOT,host.DEPLOY)
    host.checked_head(REVIEW_REPO,REVIEW_SHA)
    out=host.worker_dir(host.ROOT)
    with ExitStack() as stack:
        paths=(*host.cooperation_paths(host.ROOT,host.RESOURCE,host.DAILY_ROOT),out/'executor.lock')
        fds=tuple(stack.enter_context(host.existing_lease(p)) for p in paths)
        host.preflight(host.ROOT,host.RESOURCE,host.DAILY_ROOT,host.DEPLOY)
        if not OUTPUT_ROOT.is_dir() or OUTPUT_ROOT.resolve()!=OUTPUT_ROOT or OUTPUT_ROOT.is_symlink():
            raise ValueError('dedicated stage root must be provisioned separately')
        st=OUTPUT_ROOT.stat()
        if st.st_uid!=os.getuid() or st.st_mode&0o077:
            raise ValueError('unsafe stage root')
        previous=list(OUTPUT_ROOT.iterdir())
        if len(previous)>MAX_STAGES:
            raise ValueError('stage inventory exceeds bound')
        for old in previous:
            if not old.is_dir() or old.is_symlink() or old.resolve()!=old:
                raise ValueError('unexpected prior stage path')
            if host._present(old/'inflight.json'):
                raise ValueError('unreconciled previous stage')
            receipt=host._json(old/'receipt.json',65536)
            if receipt.get('status')!='review_only' or receipt.get('production_authorized') is not False:
                raise ValueError('unverified prior stage receipt')
            for row in receipt['results']:
                sha=row['sha256']
                if not re.fullmatch(r'[a-f0-9]{64}',sha):
                    raise ValueError('invalid prior candidate identity')
                _,actual=host._json_digest(old/(sha+'.json'))
                if row.get('candidate_sha256')!=actual:
                    raise ValueError('prior candidate digest requires reconciliation')
            if set(requested)&{x['sha256'] for x in receipt['results']}:
                raise ValueError('already reviewed in prior stage')
        stage=OUTPUT_ROOT/stage_id
        stage.mkdir(mode=0o700,exist_ok=False)
        host._sync_directory(OUTPUT_ROOT)
        host._write_new(stage/'inflight.json',{'plan_sha256':expected_plan_sha256,'requested':list(requested),
                                               'research_sha':REVIEW_SHA,'production_authorized':False})
        plan_path=stage/'observed-plan.json'
        with plan_path.open('xb') as stream:
            run_child(['-m','scripts.research.plan_technical_reprojection','--source',str(out),
                       *[arg for sha in sorted(VERIFIED) for arg in ('--exclude',sha)]],fds=fds,cwd=REVIEW_REPO,stdout=stream)
        observed,_=host._json_digest(plan_path,durable=True)
        if plan_digest(observed)!=expected_plan_sha256:
            raise ValueError('actual plan differs; reconcile')
        results=[]
        for task in selected:
            host.preflight(host.ROOT,host.RESOURCE,host.DAILY_ROOT,host.DEPLOY)
            host.checked_head(REVIEW_REPO,REVIEW_SHA)
            path=stage/(task['sha256']+'.json')
            run_child(['-m','scripts.research.review_technical_reprojection','--source',str(out),
                       '--sha256',task['sha256'],'--output',str(path)],fds=fds,cwd=REVIEW_REPO)
            result,sha=host._json_digest(path,durable=True)
            results.append({**verify_candidate(result,task,plan['capture_receipt_sha256']),'candidate_sha256':sha})
        receipt={'status':'review_only','plan_sha256':expected_plan_sha256,'research_sha':REVIEW_SHA,
                 'results':results,'production_authorized':False}
        host._write_new(stage/'receipt.json',receipt)
        (stage/'inflight.json').unlink()
        host._sync_directory(stage)
        return receipt
