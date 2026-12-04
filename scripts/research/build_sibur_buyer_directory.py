"""Read-only, source-bound directory of published corporate procurement contacts.
Keep separate from the privacy-minimal procurement parser and DB; no mobile/private
addresses, no inferred identities or current employment from historical listings.
"""
import argparse,collections,hashlib,json,os,re
from datetime import datetime
from pathlib import Path
from src.modules.tender_connectors.sibur.parser import _Table,HEADERS,_ID
from src.modules.tender_connectors.sibur.archive_parser import archive_url,CATEGORIES
from scripts.research.refresh_sibur_archive_index import approved_queue
from scripts.research.capture_sibur_archive import atomic

EMAIL=re.compile(r'[a-z0-9._%+\-]+@(?:[a-z0-9\-]+\.)*sibur\.ru',re.I)
# Separate organizer-bound corporate domains corroborated by public notices.
ORGANIZER_DOMAINS={'амурский гхк':'amur-gcc.ru','новые ресурсы':'newresources.ru'}
LANDLINE=re.compile(r'\+7\s*\([348]\d{2}\)\s*\d[\d\- ]{5,12}(?:\s*доб\.\s*\d{1,8})?')
NAME=re.compile(r'[А-ЯЁA-Z][А-ЯЁа-яёA-Za-z\-]+(?:\s+[А-ЯЁA-Z][А-ЯЁа-яёA-Za-z\-]+){1,3}')

def contacts(cells):
    name,phone,email=cells[8:11]
    organizer=re.sub(r'[^а-яёa-z0-9 ]','',cells[6].casefold())
    organizer=' '.join(organizer.split()).removeprefix('ооо ')
    domain=ORGANIZER_DOMAINS.get(organizer)
    extra_ok=bool(domain and re.fullmatch(r'[a-z0-9._%+\-]+@'+re.escape(domain),email,re.I))
    if not NAME.fullmatch(name) or not (EMAIL.fullmatch(email) or extra_ok):return None
    return {'name_as_published':name,'email':email.lower(),'phone':phone if LANDLINE.fullmatch(phone) else None}

def receipt_rows(path,receipt,priority):
    raw=path.read_bytes();digest=hashlib.sha256(raw).hexdigest()
    if path.is_symlink() or digest!=receipt['sha256'] or receipt['url']!=archive_url(receipt['category'],receipt['page']):raise ValueError('receipt identity')
    table=_Table();table.feed(json.loads(raw)['content']);table.close()
    if table.tables!=1 or table.active or tuple(table.rows[0])!=HEADERS or [c[0] for c in table.rows[1:]]!=receipt['ids']:raise ValueError('table identity')
    for ordinal,c in enumerate(table.rows[1:],1):
        if len(c)!=len(HEADERS) or not _ID.fullmatch(c[0]) or c[11]!=CATEGORIES[receipt['category']][1]:raise ValueError('row identity')
        if c[0] not in priority:continue
        p=priority[c[0]];contact=contacts(c);dt=datetime.strptime(c[4],'%d.%m.%Y').date().isoformat()
        yield {'external_id':c[0],'published':dt,'title':c[1],'organizer_as_published':c[6],'category':c[11],'status_as_published':c[7],'project_ids':p.get('project_ids',[]),'p0':p.get('p0') is True,'source_url':receipt['url'],'source_sha256':digest,'source_row':ordinal,'observed_at':receipt['observed_at'],'contact':contact}

def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();os.umask(0o077);root=a.root;folder=root/'sibur-sales-map-20261115';q,qd=approved_queue(Path(__file__).resolve().parents[2]/'.agent/checkpoints/TA-SIBUR-SIONIKA-SALES-MAP-20261115.yaml',folder);priority={x['external_id']:x for x in json.loads(q.read_text())['rows']};rows=[];seen=set();pages=0;errors=[]
    for base in ('categories','support-services-20261115'):
        for f in sorted((root/'sibur-archive-discovery'/base).glob('*/p[0-9][0-9][0-9][0-9][0-9].json')):
            rec=json.loads(f.read_text());path=f.parent/rec['file']
            if path.parent!=f.parent:raise ValueError('invalid receipt path')
            for row in receipt_rows(path,rec,priority):
                key=(row['external_id'],row['source_sha256'],row['source_row'])
                if key not in seen:rows.append(row);seen.add(key)
            pages+=1
    by={};byid=collections.defaultdict(set)
    for row in rows:
        c=row['contact']
        if not c:continue
        # Resolve by exact published corporate mailbox; differing names visible as conflict, never merged as person identity.
        key=(c['email'],c['name_as_published'].casefold());g=by.setdefault(key,{'name_as_published':c['name_as_published'],'email':c['email'],'phones':set(),'procedure_ids':set(),'organizers':set(),'project_ids':set(),'categories':set(),'latest_publication':'','latest_source':None,'p0_ids':set()})
        if c['phone']:g['phones'].add(c['phone'])
        g['procedure_ids'].add(row['external_id']);g['organizers'].add(row['organizer_as_published']);g['project_ids'].update(row['project_ids']);g['categories'].add(row['category']);byid[row['external_id']].add(key)
        if row['p0']:g['p0_ids'].add(row['external_id'])
        if row['published']>g['latest_publication']:g['latest_publication']=row['published'];g['latest_source']={k:row[k] for k in ('external_id','source_url','source_sha256','source_row','observed_at')}
    variants=collections.Counter(g['email'] for g in by.values());directory=[]
    for g in by.values():
        x={k:sorted(v) if isinstance(v,set) else v for k,v in g.items()};x['mailbox_name_conflict']=variants[g['email']]>1;directory.append(x)
    directory.sort(key=lambda x:(-len(x['p0_ids']),-len(x['procedure_ids']),x['email']))
    result={'schema':'sibur_public_buyer_directory_v1','scope':'Priority procurement snapshot; official corporate contacts as published; historical listings do not prove current role. No private or mobile numbers.','priority_sha256':qd,'pages_verified':pages,'priority_procedures':len(priority),'procedure_ids_with_observation':len({x['external_id'] for x in rows}),'procedure_ids_with_corporate_contact':len(byid),'p0_procedures_with_contact':sum(priority[i].get('p0') is True for i in byid),'directory_records':len(directory),'unique_corporate_mailboxes':len(variants),'conflicting_mailboxes':sum(n>1 for n in variants.values()),'directory':directory,'observations':rows}
    if a.output.exists():raise ValueError('immutable output exists')
    atomic(a.output,result);print({k:v for k,v in result.items() if k not in ('directory','observations')},flush=True)
if __name__=='__main__':main()
