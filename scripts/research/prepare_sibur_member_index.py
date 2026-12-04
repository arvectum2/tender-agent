"""Read-only normalized member index plan. No staging, DP write or synthetic URL."""
import argparse
import collections
import json
import os
import re
import stat
import subprocess
from pathlib import Path
from time import perf_counter

from scripts.research.process_sibur_document_batch import (
    COLLECTION as COLLECTION,  # noqa: PLC0414
)
from scripts.research.process_sibur_document_batch import (
    UnsupportedOriginalStructure,
    verified_bytes,
)
from scripts.research.reconciled_sibur_index import load_local_index, verify_dp
from scripts.research.report_sibur_coverage import QUERY
from scripts.research.run_sibur_archive_members import eligible
from scripts.research.sibur_archive_expansion import sha, verify_membership

LEVELS=('committed-members','nested-members','deep-members')
FORMATS={'.docx','.xlsx','.pptx','.pdf'}

def has_new_lineage(group,roots,registered):
    """Compare current committed root references, retaining the full member path."""
    def key(link):return json.dumps(link,sort_keys=True,ensure_ascii=False,separators=(',',':'))
    old={key(x) for x in registered['links']}
    return any(key({'root_sha256':c['root_sha256'],'url':rc['url'],'reference':ref,'members':c['members']}) not in old
               for c in group['chains'] for rc in roots[c['root_sha256']]['receipts'] for ref in rc['references'])


def append_unique_chains(chains, seen, lineage):
    """Deduplicate generated lineage in original encounter order (string fields only)."""
    for chain in lineage:
        if any(not isinstance(m['member_name'], str) for m in chain['members']):
            raise ValueError('invalid lineage member name type')
        identity = (chain['root_sha256'], tuple(
            (m['archive_sha256'], m['member_name'], m['member_sha256'])
            for m in chain['members']))
        if identity not in seen:
            seen.add(identity)
            chains.append(chain)


def priority_rank(row):
    """Commercial scope only, not evidence of an award."""
    if row.get('p0') is True:return 0 if row.get('project_ids') else 1
    if row.get('project_ids'):return 2
    return 3


def build(base,source,db,index,limit,exclude=frozenset(),pending=frozenset(),registry=None,priorities=None,*,trace=None,coverage_observer=None):
    if not 1<=limit<=500:raise ValueError('bounded verification batch')
    for h,dp in index.items():verify_dp(h,dp)
    def begin(name):
        if trace is not None:trace({'event':'phase_start','phase':name})
        return perf_counter()
    def end(name,t):
        if trace is not None:trace({'event':'phase_end','phase':name,'seconds':round(perf_counter()-t,6)})
    t=begin('build.eligible');roots=eligible(source,db);end('build.eligible',t);groups={};seen_chains={};previous={};current={};used=set();reviews=collections.Counter();edge_files={};verified_edges=set()
    for level,folder in enumerate(LEVELS):
        phase='build.'+folder;t=begin(phase);current={};directory=base/folder
        for f in sorted(directory.glob('*.inspection.json')):
            r=json.loads(f.read_text());h=r['archive_sha256']
            if h!=f.name.split('.')[0] or not re.fullmatch('[a-f0-9]{64}',h):raise ValueError('inspection identity mismatch')
            if r['status']!='inspected':continue
            if level==0:
                if h not in roots:reviews['uncommitted_parent']+=1;continue
                chains=[{'root_sha256':h,'members':[]}]
            else:
                if h not in previous:reviews['missing_outer_membership']+=1;continue
                chains=previous[h]
            for m in r['members']:
                if m.get('status')!='captured_member':continue
                child=m['sha256'];p=directory/m['file']
                if not re.fullmatch('[a-f0-9]{64}',child) or p.parent!=directory or p.stem!=child:raise ValueError('member identity mismatch')
                # One no-follow metadata lookup, preserving size and symlink checks.
                st=p.lstat()
                if not stat.S_ISREG(st.st_mode) or type(m['bytes']) is not int or st.st_size!=m['bytes']:raise ValueError('member identity mismatch')
                path={'archive_sha256':h,'member_name':m['name'],'member_sha256':child}
                edge=(level,h,m['name'],child)
                if edge in edge_files and edge_files[edge]!=(p,m['bytes']):
                    raise ValueError('archive membership receipt conflict')
                edge_files[edge]=(p,m['bytes'])
                lineage=[{'root_sha256':c['root_sha256'],'members':c['members']+[path]} for c in chains]
                g=groups.setdefault(child,{'sha256':child,'folder':folder,'file':m['file'],'bytes':m['bytes'],'chains':[]})
                if g['bytes']!=m['bytes']:raise ValueError('member size disagreement')
                if g['file']!=m['file']:g['extension_alias_review']=True
                append_unique_chains(g['chains'],seen_chains.setdefault(child,set()),lineage)
                if p.suffix in {'.zip','.7z','.rar'}:current.setdefault(child,[]).extend(lineage)
        previous=current;end(phase,t)
    t=begin('build.supported');ready=[];review=[];supported=[]
    for h,g in groups.items():
        if not g['bytes']:reviews['empty_member']+=1
        elif g.get('extension_alias_review'):reviews['extension_alias_review']+=1
        elif Path(g['file']).suffix in FORMATS:supported.append(g)
        else:reviews['format_review']+=1
    end('build.supported',t)
    # Preserve reuse and pending-preflight precedence; then rank by committed
    # procedure identity and size within the same commercial tier.
    t=begin('build.registry_lineage');registry=registry or {};candidates=[];refresh_count=0
    for g in supported:
        h=g['sha256']
        if h in exclude:continue
        if h in registry:
            if h not in index or registry[h]['dp_index']!=index[h]:raise ValueError('registered index receipt mismatch')
            if not has_new_lineage(g,roots,registry[h]):continue
            refresh_count+=1
        candidates.append(g)
    end('build.registry_lineage',t)
    t=begin('build.rank');priorities=priorities or {};root_ranks={}
    for h,r in roots.items():
        root_ranks[h]=min((priority_rank(priorities[i['external_id']]) for rc in r['receipts'] for i in rc['references'] if i['external_id'] in priorities),default=4)
    for g in candidates:g['commercial_priority_rank']=min(root_ranks[c['root_sha256']] for c in g['chains'])
    chosen=sorted(candidates,key=lambda g:(g['sha256'] not in index,g['sha256'] not in pending,g['commercial_priority_rank'],g['bytes'],g['sha256']))[:limit]
    end('build.rank',t)
    t=begin('build.verify');
    for g in chosen:
        h=g['sha256'];p=base/g['folder']/g['file']
        try:raw=verified_bytes(p,h)
        except UnsupportedOriginalStructure as exc:review.append({'sha256':h,'reason':str(exc)});continue
        if len(raw)!=g['bytes']:raise ValueError('member size mismatch')
        for c in g['chains']:
            root=c['root_sha256']
            parent=source/roots[root]['file']
            if parent.parent!=source:
                raise ValueError('root archive integrity mismatch')
            prev=root; parent_size=roots[root]['bytes']
            for depth,step in enumerate(c['members']):
                if step['archive_sha256']!=prev:
                    raise ValueError('broken chain')
                child=step['member_sha256'];name=step['member_name']
                edge=(depth,prev,name,child)
                q,size=edge_files[edge]
                check=(parent,prev,parent_size,q,child,size,name)
                if check not in verified_edges:
                    verify_membership(*check)
                    verified_edges.add(check)
                parent,prev,parent_size=q,child,size
            if prev!=h:
                raise ValueError('wrong terminal member')
            used.add(root)
        dp=index.get(h)
        if dp is not None:verify_dp(h,dp)
        ready.append({**g,'action':'reuse_verified_receipt' if dp else 'extract_preflight','dp_receipt':dp})
    end('build.verify',t)
    if coverage_observer is not None:
        coverage_observer(groups, supported, candidates, ready, review)
    return {'schema':'sibur_member_index_plan_v1','status':'prepared_read_only','root_sources':{h:roots[h] for h in sorted(used)},'ready':ready,'review':review,'counts':{'unique_members':len(groups),'supported_candidates':len(supported),'eligible_after_exclusion':len(candidates),'registered_lineage_refresh_candidates':refresh_count,'eligible_priority_tiers':dict(collections.Counter(str(g['commercial_priority_rank']) for g in candidates)),'verified_priority_tiers':dict(collections.Counter(str(g['commercial_priority_rank']) for g in ready)),'existing_index_overlap':sum(g['sha256'] in index for g in supported),'verified_batch':len(ready),'reuse':sum(g['action']=='reuse_verified_receipt' for g in ready),'new_preflight':sum(g['action']=='extract_preflight' for g in ready),'batch_review':len(review),'other_reviews':dict(reviews)}}

def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--limit',type=int,default=200);a=p.parse_args();os.umask(0o077);root=a.root;docs=root/'documents';idx={}
    idx=load_local_index(docs);db=json.loads(subprocess.check_output(['docker','exec','arvectum-local-e2e-api-1','python','-c',QUERY],timeout=60));out=build(root/'sibur-archive-expansion-v86',root/'sibur-archive-discovery/categories/documents',db,idx,a.limit)
    with a.output.open('x') as f:json.dump(out,f,ensure_ascii=False,indent=2)
    print(out['counts'],sha(a.output),flush=True)
if __name__=='__main__':main()
