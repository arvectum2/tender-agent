"""Advance bounded member queue from durable content receipts, never blind retry."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

from scripts.research.capture_sibur_archive import atomic
from scripts.research.link_sibur_member_index import local_index
from scripts.research.prepare_sibur_member_index import build
from scripts.research.process_sibur_document_batch import (
    capped_preview,
    load_extraction_receipts,
)
from scripts.research.reconciled_sibur_index import verify_dp
from scripts.research.refresh_sibur_archive_index import approved_queue
from scripts.research.report_sibur_coverage import QUERY
from scripts.research.sibur_archive_expansion import sha


def classify(receipts,index):
    for h,dp in index.items():verify_dp(h,dp)
    pending=set();review={}
    for h,r in receipts.items():
        if h in index:continue
        p=r['result'];n=len(p.get('chunks',[]));reason=None
        if p.get('extraction_status')!='extracted':reason='dp_extraction_review'
        elif capped_preview(r):
            if r.get('extraction_max_chars',200000)==200000:continue
            reason='dp_extraction_capped'
        elif not n:reason='dp_no_chunks'
        elif n>120:reason='dp_chunk_cap'
        if reason:review[h]={'sha256':h,'reason':reason,'chunks':n}
        else:pending.add(h)
    return pending,review

def collector_waiting(root):
    """Yield the shared lock via the executor's existing idle branch.

    The collector must be explicitly waiting on a nonempty unsynced spool.
    Merely downloading documents is not a reason to throttle indexing.
    """
    path=root/'sibur-archive-discovery/categories/documents/state.json'
    if not path.exists():return False
    state=json.loads(path.read_text())
    return (state.get('status')=='running' and state.get('step')=='wait shared mutation lock'
            and type(state.get('pending_batches')) is int and state['pending_batches']>0
            and bool(state.get('pending_sha')) and state['pending_sha']!=state.get('sync_sha'))


def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument('--root',required=True,type=Path);p.add_argument('--limit',type=int,default=10);p.add_argument('--check-only',action='store_true',help='Compute plan and timings without publishing files; external admission still required');a=p.parse_args(argv);os.umask(0o077);root=a.root;docs=root/'documents';base=root/'sibur-archive-expansion-v86';folder=root/'sibur-sales-map-20261115';reg=base/'member-index-registry-v1.json';ledger=base/'member-index-queue-reviews-v1.json'
    if collector_waiting(root):
        print(json.dumps({'file':None,'digest':None,'new_review':0,'deferred':'collector_waiting_for_shared_mutation_lock'}),flush=True)
        return
    started=perf_counter(); phases={}
    def begin(name):
        if a.check_only:print(json.dumps({'event':'phase_start','phase':name}),file=sys.stderr,flush=True)
        return perf_counter()
    def end(name,t):
        phases[name]=perf_counter()-t
        if a.check_only:print(json.dumps({'event':'phase_end','phase':name,'seconds':round(phases[name],6)}),file=sys.stderr,flush=True)
    t=begin('local_index');idx=local_index(docs);end('local_index',t)
    t=begin('registry');registry=json.loads(reg.read_text())['rows'] if reg.exists() else {};old=json.loads(ledger.read_text())['rows'] if ledger.exists() else {};end('registry',t)
    t=begin('preflight_receipts');pending,dp_review=classify(load_extraction_receipts(docs,queue_indexed=idx),idx);end('preflight_receipts',t)
    # Structural reviews durable. DP-derived reviews recomputed from current receipts.
    known_review={h:r for h,r in old.items() if h not in idx};exclude=set(known_review)|set(dp_review)
    t=begin('priorities');priority_file,priority_sha=approved_queue(Path(__file__).resolve().parents[2]/'.agent/checkpoints/TA-SIBUR-SIONIKA-SALES-MAP-20261115.yaml',folder)
    priorities={x['external_id']:x for x in json.loads(priority_file.read_text())['rows']}
    end('priorities',t)
    t=begin('db_readonly');db=json.loads(subprocess.check_output(['docker','exec','arvectum-local-e2e-api-1','python','-c',QUERY],timeout=60));end('db_readonly',t)
    def trace(event):print(json.dumps(event),file=sys.stderr,flush=True)
    t=begin('build');plan=build(base,root/'sibur-archive-discovery/categories/documents',db,idx,a.limit,exclude,pending,registry,priorities,**({'trace':trace} if a.check_only else {}));end('build',t)
    plan['priority_source']={'file':priority_file.name,'sha256':priority_sha}
    structure={x['sha256']:x for x in plan['review']};merged={**known_review,**structure}
    if not a.check_only and merged!=old:atomic(ledger,{'schema':'sibur_member_queue_structural_reviews_v1','rows':merged})
    plan['queue']={'structural_review_total':len(merged),'dp_review_total':len(dp_review),'already_registered':len(registry),'pending_preflight_receipts':len(pending),'dp_reviews':list(dp_review.values())}
    path=None;digest=None
    if a.check_only:
        data=json.dumps(plan,ensure_ascii=False,indent=2).encode()
        print(json.dumps({'file':None,'digest':None,'check_only':True,'plan_sha256':hashlib.sha256(data).hexdigest(),'counts':plan['counts'],'new_review':len(structure),'structural_review_total':len(merged),'dp_review_total':len(dp_review),'phase_seconds':{k:round(v,6) for k,v in phases.items()},'total_seconds':round(perf_counter()-started,6)}),flush=True)
        return
    if plan['ready']:
        stamp=datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ');path=folder/('member-index-auto-'+stamp+'.json')
        with path.open('x') as f:json.dump(plan,f,ensure_ascii=False,indent=2);f.flush();os.fsync(f.fileno())
        digest=sha(path)
    print(json.dumps({'file':path.name if path else None,'digest':digest,'counts':plan['counts'],'new_review':len(structure),'structural_review_total':len(merged),'dp_review_total':len(dp_review)}),flush=True)
if __name__=='__main__':main()
