"""Inspect committed compressed originals offline; preserve URL and member lineage."""
import argparse, collections, fcntl, hashlib, json, os, re, shutil, subprocess, time, zipfile
from pathlib import Path
from scripts.research.sibur_archive_expansion import inspect, Review
from scripts.research.capture_sibur_archive import atomic
from scripts.research.report_sibur_coverage import QUERY

FORMATS={'.zip','.7z','.rar'}

def eligible(source, db):
    known={(x['external_id'],x['sha256']):x['raw_meta'] or {} for x in db}; groups={}
    for f in sorted(source.glob('*.json')):
        if not re.fullmatch('[a-f0-9]{64}',f.stem):continue
        # Parse and attest the same bytes; do not reopen the receipt to hash it.
        raw=f.read_bytes();x=json.loads(raw.decode('utf-8'))
        if x.get('status')!='captured' or Path(x['file']).suffix.lower() not in FORMATS:continue
        if hashlib.sha256(x['url'].encode()).hexdigest()!=f.stem:raise ValueError('URL receipt identity mismatch')
        refs=[r for r in x['references'] if {'url':x['url'],'bytes':x['bytes'],'mime':x['mime'],'file':x['file'],'reference':r} in known.get((r['external_id'],x['sha256']),{}).get('capture_receipts',[])]
        if not refs:continue
        h=x['sha256']; g=groups.setdefault(h,{'file':x['file'],'sha256':h,'bytes':x['bytes'],'receipts':[]})
        if g['file']!=x['file'] or g['bytes']!=x['bytes']:raise ValueError('original identity disagreement')
        g['receipts'].append({'url':x['url'],'references':refs,'receipt_sha256':hashlib.sha256(raw).hexdigest()})
    return groups

def process(source,dest,group):
    x=group['receipts'][0]; r={**group,'url':x['url'],'references':x['references']}
    try: result=inspect(r,source,dest)
    except (Review,zipfile.BadZipFile,NotImplementedError,UnicodeError,KeyError) as e:
        result={'archive_sha256':group['sha256'],'status':'review','reason':str(e)[:220],'members':[]}
    result.pop('url',None);result.pop('references',None);result['source_receipts']=group['receipts']
    return result

def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--limit',type=int,default=30);p.add_argument('--batches',type=int,default=1);a=p.parse_args();os.umask(0o077)
    if not 1<=a.limit<=100 or not 1<=a.batches<=100:raise ValueError('batch bound')
    root=a.root;source=root/'sibur-archive-discovery/categories/documents';dest=root/'sibur-archive-expansion-v86/committed-members';dest.mkdir(mode=0o700,exist_ok=True);state=dest/'state.json'
    with (dest/'executor.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            for cycle in range(a.batches):
                if (dest/'STOP').exists():break
                if shutil.disk_usage(dest).free<15*1024**3:raise ValueError('disk safety threshold')
                db=json.loads(subprocess.check_output(['docker','exec','arvectum-local-e2e-api-1','python','-c',QUERY],timeout=60));groups=eligible(source,db)
                done={f.name.split('.')[0] for f in dest.glob('*.inspection.json')};todo=[g for h,g in groups.items() if h not in done][:a.limit]
                atomic(state,{'status':'running','pid':os.getpid(),'eligible':len(groups),'processed':len(done),'cycle':cycle})
                for g in todo:
                    if (dest/'STOP').exists():break
                    result=process(source,dest,g);atomic(dest/(g['sha256']+'.inspection.json'),result)
                    print(g['sha256'][:12],result['status'],len(result['members']),flush=True)
                if not todo:break
            results=[json.loads(f.read_text()) for f in dest.glob('*.inspection.json')];m=[x for z in results for x in z['members']];atomic(state,{'status':'finished','eligible':len(groups),'processed':len(results),'statuses':dict(collections.Counter(z['status'] for z in results)),'members':len(m),'unique_member_hashes':len({x['sha256'] for x in m if 'sha256' in x})});print(state.read_text(),flush=True)
        except Exception as e:
            atomic(state,{'status':'blocked','error':str(e)[:300]});raise
if __name__=='__main__':main()
