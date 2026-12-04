"""Run isolated parsers under per-document limits; preserve failed records."""
import argparse,collections,fcntl,hashlib,json,os,tempfile,itertools
from pathlib import Path
from scripts.research.run_sibur_member_text import inventory,load_extractor,AWARD
from scripts.research.sibur_archive_expansion import sha,limited_run,Review
from scripts.research.capture_sibur_archive import atomic

def screen(p,h,engine,python):
    if sha(p)!=h:raise ValueError('member hash mismatch')
    result={'source_sha256':h,'format':p.suffix,'status':'review','parts':[],'outcome_markers':[],'method':'isolated_xlrd_2.0.2_pyxlsb_1.0.10_values'}
    try:
        with tempfile.TemporaryFile() as f:
            limited_run([str(python),str(Path(__file__).with_name('sibur_legacy_sheet_worker.py')),str(p),h],f,8*1024**2)
            f.seek(0);r=json.load(f)
        for name,text in r['parts']:
            if not text.strip():continue
            result['parts'].append({'part':name,'chars':len(text),'text_sha256':hashlib.sha256(text.encode()).hexdigest(),'matches':engine.matches(text)})
            for m in itertools.islice(AWARD.finditer(text),max(0,15-len(result['outcome_markers']))):result['outcome_markers'].append({'part':name,'match':m.group(),'context':text[max(0,m.start()-125):m.end()+180]})
        if result['parts']:result['status']='extracted'
        else:result['reason']=r.get('reason','empty workbook')
    except (Review,ValueError,UnicodeError) as e:result['reason']=str(e)[:200]
    return result

def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--extractor',type=Path,required=True);p.add_argument('--python',type=Path,required=True);p.add_argument('--limit',type=int,default=300);a=p.parse_args();os.umask(0o077)
    if not 1<=a.limit<=500:raise ValueError('batch bound')
    base=a.root/'sibur-archive-expansion-v86';out=base/'legacy-sheet-text';out.mkdir(mode=0o700,exist_ok=True)
    with (out/'executor.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);engine=load_extractor(a.extractor);groups={}
        for folder in ('committed-members','nested-members','deep-members'):
            d=base/folder
            if not d.exists():continue
            for h,g in inventory(d).items():
                if Path(g['file']).suffix.lower() in {'.xls','.xlsb'}:groups.setdefault(h,d/g['file'])
        todo=[(h,p) for h,p in groups.items() if not (out/(h+'.text.json')).exists()];todo.sort(key=lambda x:(x[1].suffix,x[1].stat().st_size))
        atomic(out/'state.json',{'status':'running','eligible':len(groups),'pid':os.getpid()})
        for h,p in todo[:a.limit]:
            if (out/'STOP').exists():break
            r=screen(p,h,engine,a.python);r['extractor_sha256']=sha(a.extractor);atomic(out/(h+'.text.json'),r)
        rows=[json.loads(p.read_text()) for p in out.glob('*.text.json')];s={'status':'finished','eligible':len(groups),'processed':len(rows),'statuses':dict(collections.Counter(r['status'] for r in rows)),'formats':dict(collections.Counter(r['format'] for r in rows)),'outcome_candidates':sum(bool(r['outcome_markers']) for r in rows)};atomic(out/'state.json',s);print(s,flush=True)
if __name__=='__main__':main()
