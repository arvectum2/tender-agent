"""Bounded member preflight/ingest adapter, invoked only by guarded executor."""
import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path

from scripts.research.archive_index_batch import execute_selected
from scripts.research.link_sibur_member_index import LEVELS, local_index, materialize
from scripts.research.process_sibur_document_batch import (
    bounded_adaptive_index_batch,
    known_indexed_sources,
    load_extraction_receipts,
    require_prewrite,
    select_batch,
    verified_bytes,
)
from scripts.research.report_sibur_coverage import QUERY
from scripts.research.run_sibur_archive_members import eligible
from scripts.research.sibur_archive_expansion import sha


def read(p):return json.loads(p.read_text())

def stage(base,docs,row):
    h=row['sha256'];p=base/row['folder']/row['file'];target=docs/p.name
    if row['folder'] not in LEVELS or p.parent!=base/row['folder'] or p.is_symlink() or p.stem!=h or target.is_symlink():raise ValueError('member identity')
    raw=verified_bytes(p,h)
    if len(raw)!=row['bytes']:raise ValueError('member size')
    if target.exists():
        if verified_bytes(target,h)!=raw:raise ValueError('staged identity mismatch')
        return
    if shutil.disk_usage(docs).free<15*1024**3:raise ValueError('disk threshold')
    tmp=target.with_suffix(target.suffix+'.member-partial')
    with tmp.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
    os.link(tmp,target);tmp.unlink()

def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--plan',type=Path,required=True);p.add_argument('--digest',required=True);p.add_argument('--gate',type=Path,required=True);p.add_argument('--mode',choices=('extract','index'),required=True);p.add_argument('--limit',type=int,default=3);a=p.parse_args();os.umask(0o077)
    if not 1<=a.limit<=10 or sha(a.plan)!=a.digest:raise ValueError('plan or batch bound')
    require_prewrite(read(a.gate));root=a.root;base=root/'sibur-archive-expansion-v86';docs=root/'documents';plan=read(a.plan);idx=local_index(docs)
    # Only explicitly verified plan rows; original receipt information stays out of synthetic URLs.
    db=json.loads(subprocess.check_output(['docker','exec','arvectum-local-e2e-api-1','python','-c',QUERY],timeout=60));source=root/'sibur-archive-discovery/categories/documents';roots=eligible(source,db)
    links=materialize(plan,base,roots,idx,include_unindexed=True,source=source);rows={};priority=set()
    for r in plan['ready']:
        h=r['sha256'];refs=[x['reference'] for x in links[h]['links']];rows[h]={**r,'references':refs};priority.update(x['external_id'] for x in refs)
    os.environ['TA_BATCH_REQUEST_TIMEOUT']='180'
    indexed=known_indexed_sources(docs,idx)
    receipts=load_extraction_receipts(docs,queue_indexed=indexed,queue_candidates=rows)
    selected=select_batch(docs,rows,priority,a.mode,a.limit,100,total_chunk_budget=200,heavy_fallback_max=120 if a.mode=='index' else None,extraction_receipts=receipts,indexed_sources=indexed)
    if a.mode=="index":selected=bounded_adaptive_index_batch(docs,selected,receipts)
    for r in selected:stage(base,docs,r)
    execute_selected(docs,selected,a.mode,a.gate);print('planned',len(selected),flush=True)
if __name__=='__main__':main()
