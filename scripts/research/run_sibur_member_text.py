"""Read-only source-bound member text evidence. No DP/TA writes or macro execution."""
from __future__ import annotations
import argparse, collections, fcntl, hashlib, importlib.util, json, os, re, subprocess, zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
from scripts.research.capture_sibur_archive import atomic
from scripts.research.sibur_archive_expansion import sha

SUPPORTED={'.docx','.xlsx','.xlsm','.pptx','.pdf','.txt'}
AWARD=re.compile(r'протокол\s+(?:подведения\s+итогов|о\s+результатах)|итогов(?:ый|ого)\s+протокол|победител[её]м\s+(?:признан|определ[её]н)|(?:признать|выбран)\s+победител|договор\s+заключ[её]н|(?:договор|контракт)\s*(?:подряда|поставки)?\s*№\s*[\w/.-]+\s+от\s+\d{1,2}[.]\d{1,2}[.]\d{2,4}|(?:цена|стоимость)\s+(?:договора|контракта)\s+составляет',re.I)

def inventory(folder):
    groups={}
    for f in sorted(folder.glob('*.inspection.json')):
        r=json.loads(f.read_text())
        if r['archive_sha256']!=f.name.split('.')[0]:raise ValueError('inspection identity mismatch')
        if r['status']!='inspected':continue
        for m in r['members']:
            if m.get('status')!='captured_member':continue
            h=m['sha256']; p=folder/m['file']
            if p.parent!=folder or p.is_symlink() or p.stem!=h or p.stat().st_size!=m['bytes']:raise ValueError('member identity mismatch')
            g=groups.setdefault(h,{'file':m['file'],'bytes':m['bytes'],'parents':[]})
            if g['bytes']!=m['bytes']:raise ValueError('member length disagreement')
            g['parents'].append({'archive_sha256':r['archive_sha256'],'member_name':m['name'],'source_receipts':r['source_receipts'],**({'outer_members':r['outer_members']} if 'outer_members' in r else {})})
    return groups

def load_extractor(path):
    spec=importlib.util.spec_from_file_location('sibur_existing_evidence',path);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod

def screen(p,h,engine):
    if sha(p)!=h:raise ValueError('member hash mismatch')
    ext=p.suffix.lower(); result={'source_sha256':h,'format':ext,'status':'review','parts':[],'outcome_markers':[]}
    if ext not in SUPPORTED:return {**result,'reason':'unsupported or nested format'}
    try:
        if ext in {'.docx','.xlsx','.xlsm','.pptx'}:
            parts=engine.office_parts(p.read_bytes(),'.xlsx' if ext=='.xlsm' else ext)
        elif ext=='.pdf':
            raw=p.read_bytes()
            if not raw.startswith(b'%PDF-') or b'%%EOF' not in raw[-4096:]:raise ValueError('invalid PDF')
            text=subprocess.run(['/opt/homebrew/bin/pdftotext','-layout',str(p),'-'],capture_output=True,timeout=15,check=True).stdout.decode('utf8');parts=[('pdf_text_layout',engine.bounded(text))]
        else:parts=[('text',engine.bounded(p.read_text(encoding='utf8')))]
        for part,text in parts:
            if not text.strip():continue
            result['parts'].append({'part':part,'text_sha256':hashlib.sha256(text.encode()).hexdigest(),'chars':len(text),'matches':engine.matches(text)})
            for hit in AWARD.finditer(text):
                if len(result['outcome_markers'])>=15:break
                result['outcome_markers'].append({'part':part,'match':hit.group(),'context':text[max(0,hit.start()-125):hit.end()+180]})
        result['status']='extracted' if result['parts'] else 'review'
        if not result['parts']:result['reason']='no text layer'
    except (ValueError,KeyError,UnicodeError,ET.ParseError,zipfile.BadZipFile,subprocess.SubprocessError,NotImplementedError) as e:
        result['status']='partial_review' if result['parts'] else 'review';result['reason']=str(e)[:200]
    return result

def main():
    p=argparse.ArgumentParser();p.add_argument('--root',required=True,type=Path);p.add_argument('--extractor',required=True,type=Path);p.add_argument('--limit',type=int,default=500);p.add_argument('--nested',action='store_true');p.add_argument('--deep',action='store_true');a=p.parse_args();os.umask(0o077)
    if not 1<=a.limit<=5000:raise ValueError('bounded run')
    folder=a.root/'sibur-archive-expansion-v86'/('deep-members' if a.deep else ('nested-members' if a.nested else 'committed-members'));out=folder.parent/('deep-text' if a.deep else ('nested-text' if a.nested else 'member-text'));out.mkdir(mode=0o700,exist_ok=True);state=out/'state.json'
    with (out/'executor.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            groups=inventory(folder);engine=load_extractor(a.extractor);engine_sha=sha(a.extractor);todo=[(h,g) for h,g in groups.items() if not (out/(h+'.text.json')).exists()];todo.sort(key=lambda x:(Path(x[1]['file']).suffix not in SUPPORTED,Path(x[1]['file']).suffix=='.pdf',x[1]['bytes']))
            atomic(state,{'status':'running','pid':os.getpid(),'eligible':len(groups),'pending':len(todo),'extractor_sha256':engine_sha})
            for h,g in todo[:a.limit]:
                if (out/'STOP').exists():break
                prior=folder.parent/'member-text'/(h+'.text.json')
                result=None
                if a.nested and prior.exists():
                    candidate=json.loads(prior.read_text())
                    if (candidate.get('source_sha256')==h and candidate.get('extractor_sha256')==engine_sha
                            and candidate.get('format')==Path(g['file']).suffix.lower()):
                        if sha(folder/g['file'])!=h:raise ValueError('member hash mismatch')
                        result={**candidate,'reused_exact_sha256':True}
                if result is None:result=screen(folder/g['file'],h,engine)
                result['extractor_sha256']=engine_sha;atomic(out/(h+'.text.json'),result)
            rows=[json.loads(f.read_text()) for f in out.glob('*.text.json')];summary={'status':'finished','eligible':len(groups),'processed':len(rows),'statuses':dict(collections.Counter(r['status'] for r in rows)),'outcome_candidate_files':sum(bool(r['outcome_markers']) for r in rows),'technical_candidate_files':dict(collections.Counter(k for r in rows for k in {k for p in r['parts'] for k in p['matches']})),'extractor_sha256':engine_sha};atomic(state,summary);print(summary,flush=True)
        except Exception as e:atomic(state,{'status':'blocked','error':str(e)[:300]});raise
if __name__=='__main__':main()
