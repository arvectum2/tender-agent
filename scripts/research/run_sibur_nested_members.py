"""One bounded nested archive level. Retain outer archive and public source lineage."""
import argparse,collections,fcntl,json,os,shutil,zipfile
from pathlib import Path
from scripts.research.run_sibur_member_text import inventory
from scripts.research.sibur_archive_expansion import inspect,Review,sha
from scripts.research.capture_sibur_archive import atomic

FORMATS={'.zip','.7z','.rar'}

def nested_groups(source):
    return {h:g for h,g in inventory(source).items() if Path(g['file']).suffix.lower() in FORMATS}

def process(source,dest,h,g,depth=1):
    parents=g['parents'];receipts={}
    for parent in parents:
        for rc in parent['source_receipts']:receipts[json.dumps(rc,sort_keys=True,ensure_ascii=False)]=rc
    if not receipts:raise ValueError('missing outer source provenance')
    sources=list(receipts.values());first=sources[0]
    # inspect() verifies file identity and digest before reading any member.
    try:
        result=inspect({'sha256':h,'file':g['file'],'bytes':g['bytes'],'url':first['url'],'references':first['references']},source,dest)
    except (Review,zipfile.BadZipFile,NotImplementedError,UnicodeError,KeyError) as e:
        result={'archive_sha256':h,'status':'review','reason':str(e)[:220],'members':[]}
    result.pop('url',None);result.pop('references',None)
    result.update(depth=depth,outer_members=parents,source_receipts=sources)
    return result

def main():
    p=argparse.ArgumentParser();p.add_argument('--root',required=True,type=Path);p.add_argument('--limit',type=int,default=50);p.add_argument('--depth',type=int,choices=(1,2),default=1);a=p.parse_args();os.umask(0o077)
    if not 1<=a.limit<=200:raise ValueError('bounded nested batch')
    base=a.root/'sibur-archive-expansion-v86';source=base/('committed-members' if a.depth==1 else 'nested-members');dest=base/('nested-members' if a.depth==1 else 'deep-members');dest.mkdir(mode=0o700,exist_ok=True);state=dest/'state.json'
    with (dest/'executor.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            groups=nested_groups(source);todo=[(h,g) for h,g in groups.items() if not (dest/(h+'.inspection.json')).exists()][:a.limit]
            atomic(state,{'status':'running','pid':os.getpid(),'eligible':len(groups),'pending_batch':len(todo)})
            for h,g in todo:
                if (dest/'STOP').exists():break
                if shutil.disk_usage(dest).free<15*1024**3:raise ValueError('disk safety threshold')
                row=process(source,dest,h,g,a.depth);atomic(dest/(h+'.inspection.json'),row)
            rows=[json.loads(p.read_text()) for p in dest.glob('*.inspection.json')];members=[m for row in rows for m in row['members']];summary={'status':'finished','eligible':len(groups),'processed':len(rows),'statuses':dict(collections.Counter(x['status'] for x in rows)),'members':len(members),'unique_member_hashes':len({m['sha256'] for m in members if 'sha256' in m}),'deeper_archives':len({m['sha256'] for m in members if m.get('status')=='captured_member' and Path(m['file']).suffix in FORMATS})};atomic(state,summary);print(summary,flush=True)
        except Exception as e:atomic(state,{'status':'blocked','error':str(e)[:300]});raise
if __name__=='__main__':main()
