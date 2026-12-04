"""Materialize member-to-procedure index lineage, without modifying parent DB rows.
The live collector caches its strict metadata importer at startup. Keep the
member registry separate until a coordinated schema/reader upgrade is accepted.
"""
import argparse
import fcntl
import json
import os
import re
import subprocess
from pathlib import Path

from scripts.research.capture_sibur_archive import atomic
from scripts.research.process_sibur_document_batch import (
    COLLECTION as COLLECTION,  # noqa: PLC0414
)
from scripts.research.process_sibur_document_batch import verified_bytes
from scripts.research.reconciled_sibur_index import load_local_index, verify_dp
from scripts.research.report_sibur_coverage import QUERY
from scripts.research.run_sibur_archive_members import eligible
from scripts.research.sibur_archive_expansion import sha, verify_membership

SHA=re.compile('[a-f0-9]{64}')
LEVELS=('committed-members','nested-members','deep-members')

def canonical(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'))

def local_index(docs):
    return load_local_index(docs)


def materialize(plan,base,roots,index,include_unindexed=False,*,source=None):
    if plan.get('schema')!='sibur_member_index_plan_v1':raise ValueError('plan schema')
    result={};cached={};verified_edges=set()
    for row in plan['ready']:
        h=row['sha256'];dp=index.get(h)
        if dp is None and not include_unindexed:continue
        if dp is not None:verify_dp(h,dp)
        if source is None:raise ValueError('root archive source required')
        if row['folder'] not in LEVELS:raise ValueError('unknown source folder')
        p=base/row['folder']/row['file']
        if p.parent!=base/row['folder'] or p.is_symlink() or p.stem!=h or type(row['bytes']) is not int or p.stat().st_size!=row['bytes'] or len(verified_bytes(p,h))!=row['bytes']:raise ValueError('verified member identity mismatch')
        links={}
        for chain in row['chains']:
            root=chain['root_sha256'];steps=chain['members']
            if root not in roots or not 1<=len(steps)<=len(LEVELS):raise ValueError('uncommitted root or invalid depth')
            prev=root;parent=source/roots[root]['file'];parent_size=roots[root]['bytes']
            if parent.parent!=source:raise ValueError('root archive integrity mismatch')
            for depth,step in enumerate(steps):
                if step['archive_sha256']!=prev or not SHA.fullmatch(prev):raise ValueError('broken chain')
                f=base/LEVELS[depth]/(prev+'.inspection.json')
                if f not in cached:
                    if f.is_symlink():raise ValueError('inspection symlink')
                    cached[f]=json.loads(f.read_text())
                ins=cached[f];child=step['member_sha256']
                members=[m for m in ins['members'] if m.get('status')=='captured_member' and m.get('sha256')==child and m['name']==step['member_name']]
                if ins['archive_sha256']!=prev or ins['status']!='inspected' or len(members)!=1:raise ValueError('unverified member chain')
                m=members[0];q=base/LEVELS[depth]/m['file']
                if q.parent!=base/LEVELS[depth] or q.is_symlink() or q.stem!=child or q.stat().st_size!=m['bytes']:raise ValueError('chain member path or size')
                check=(parent,prev,parent_size,q,child,m['bytes'],step['member_name'])
                if check not in verified_edges:
                    verify_membership(*check)
                    verified_edges.add(check)
                parent,prev,parent_size=q,child,m['bytes']
            if prev!=h:raise ValueError('wrong terminal member')
            for rc in roots[root]['receipts']:
                for ref in rc['references']:
                    link={'root_sha256':root,'url':rc['url'],'reference':ref,'members':steps}
                    links[canonical(link)]=link
        if not links:raise ValueError('no committed source lineage')
        result[h]={'sha256':h,'dp_index':dp,'links':[links[k] for k in sorted(links)]}
    return result

def merge(old,new):
    result=dict(old)
    for h,row in new.items():
        prev=result.get(h)
        if prev is None:result[h]=row;continue
        if prev['sha256']!=h or prev['dp_index']!=row['dp_index']:raise ValueError('persistent member index receipt changed')
        links={canonical(x):x for x in prev['links']+row['links']}
        result[h]={**prev,'links':[links[k] for k in sorted(links)]}
    return result

def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--plan',type=Path,required=True);p.add_argument('--digest',required=True);a=p.parse_args();os.umask(0o077);root=a.root
    if sha(a.plan)!=a.digest:raise ValueError('plan digest mismatch')
    plan=json.loads(a.plan.read_text());base=root/'sibur-archive-expansion-v86';source=root/'sibur-archive-discovery/categories/documents';out=base/'member-index-registry-v1.json'
    with (base/'member-index-registry.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        db=json.loads(subprocess.check_output(['docker','exec','arvectum-local-e2e-api-1','python','-c',QUERY],timeout=60));roots=eligible(source,db);index=local_index(root/'documents')
        rows=materialize(plan,base,roots,index,source=source);old=json.loads(out.read_text())['rows'] if out.exists() else {};merged=merge(old,rows)
        if merge(merged,rows)!=merged:raise ValueError('non-idempotent merge')
        result={'schema':'sibur_member_index_registry_v1','rows':merged}
        if merged!=old or not out.exists():atomic(out,result)
        print(json.dumps({'members':len(merged),'updated':sum(old.get(k)!=v for k,v in merged.items()),'procedure_member_pairs':len({(h,x['reference']['external_id']) for h,v in merged.items() for x in v['links']}),'source_links':sum(len(v['links']) for v in merged.values()),'registry_sha256':sha(out)}),flush=True)
if __name__=='__main__':main()
