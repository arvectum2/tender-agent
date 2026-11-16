"""Separate review-preserving legacy Word extraction; no office automation."""
import argparse,collections,fcntl,hashlib,json,os,subprocess,tempfile
from pathlib import Path
from scripts.research.run_sibur_member_text import inventory,load_extractor,AWARD
from scripts.research.sibur_archive_expansion import sha,limited_run,Review
from scripts.research.capture_sibur_archive import atomic

SIGNATURE=bytes.fromhex('d0cf11e0a1b11ae1')
def legacy(p,h,engine):
    if sha(p)!=h:raise ValueError('member hash mismatch')
    r={'source_sha256':h,'format':'.doc','status':'review','parts':[],'outcome_markers':[],'method':'textutil_offline_legacy_doc'}
    with p.open('rb') as f:
        if f.read(8)!=SIGNATURE:return {**r,'reason':'not an OLE Word container'}
    try:
        with tempfile.TemporaryFile() as f:
            limited_run(['/usr/bin/textutil','-convert','txt','-stdout','-noload','-nostore','--',str(p)],f,4*1024**2)
            f.seek(0);text=engine.bounded(f.read().decode('utf8'))
        if not text.strip() or '\x00' in text:return {**r,'reason':'empty or invalid text'}
        r['parts']=[{'part':'legacy_word_text','text_sha256':hashlib.sha256(text.encode()).hexdigest(),'chars':len(text),'matches':engine.matches(text)}]
        r['outcome_markers']=[{'part':'legacy_word_text','match':m.group(),'context':text[max(0,m.start()-125):m.end()+180]} for m in list(AWARD.finditer(text))[:15]]
        r['status']='extracted';return r
    except (Review,ValueError,UnicodeError) as e:return {**r,'reason':str(e)[:200]}

def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--extractor',type=Path,required=True);p.add_argument('--limit',type=int,default=200);a=p.parse_args();os.umask(0o077)
    if not 1<=a.limit<=500:raise ValueError('bounded batch')
    base=a.root/'sibur-archive-expansion-v86';out=base/'legacy-doc-text';out.mkdir(mode=0o700,exist_ok=True)
    with (out/'executor.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);engine=load_extractor(a.extractor);groups={}
        for folder in ('committed-members','nested-members','deep-members'):
            d=base/folder
            if not d.exists():continue
            for h,g in inventory(d).items():
                if Path(g['file']).suffix.lower()=='.doc':groups.setdefault(h,d/g['file'])
        atomic(out/'state.json',{'status':'running','eligible':len(groups),'pid':os.getpid()})
        for h,p in [(h,p) for h,p in groups.items() if not (out/(h+'.text.json')).exists()][:a.limit]:
            if (out/'STOP').exists():break
            r=legacy(p,h,engine);r['extractor_sha256']=sha(a.extractor);atomic(out/(h+'.text.json'),r)
        rows=[json.loads(p.read_text()) for p in out.glob('*.text.json')];s={'status':'finished','eligible':len(groups),'processed':len(rows),'statuses':dict(collections.Counter(r['status'] for r in rows)),'outcome_candidates':sum(bool(r['outcome_markers']) for r in rows)};atomic(out/'state.json',s);print(s,flush=True)
if __name__=='__main__':main()
