"""Strict site-name and technical-title screening; not an award/active-order classifier."""
import collections,re
PATTERNS={'Белозерный ГПЗ':r'белоз[её]рн','Муравленковский ГПЗ':r'муравленков','Нижневартовский ГПЗ':r'нижневартовск','Южно-Балыкский ГПЗ':r'южно.балык','БИАКСПЛЕН — Курский филиал':r'курск','БИАКСПЛЕН — Новокуйбышевский филиал':r'новокуйбышев','БИАКСПЛЕН — Томский филиал':r'томск','БИАКСПЛЕН — Балахнинский филиал':r'балахн|гидроторф','БИАКСПЛЕН — Железнодорожненский филиал':r'железнодорожненск|саввино'}
TECH=re.compile(r'асу|кип|электр|рза|чрп|упп|привод|компрессор|кру|ктп|шкаф|двигател|подстанц',re.I)
def screen(rows):
    result={}
    for row in rows:
        for obs in row['observations']:
            title=obs.get('title','');organizer=obs.get('organizer','')
            if not TECH.search(title):continue
            for site,pat in PATTERNS.items():
                if not re.search(pat,title,re.I):continue
                if site.startswith('БИАКСПЛЕН') and not re.search(r'биаксплен|бпл',title+' '+organizer,re.I):continue
                if site=='Нижневартовский ГПЗ' and not re.search(r'гпз|газоперерабатывающ',title,re.I):continue
                if site=='Белозерный ГПЗ' and not re.search(r'гпз|белоз[её]рн',title,re.I):continue
                key=(site,row['external_id']);item=result.setdefault(key,{'site_key':site,'procedure_id':row['external_id'],'evidence_grade':'archived_title_site_match','observations':[],'current_order_verified':False,'signed_award_verified':False});evidence={k:obs.get(k) for k in ('title','organizer','published_raw','deadline_raw','source_url','source_sha256','source_row','status_raw','documentation_urls')}
                if evidence not in item['observations']:item['observations'].append(evidence)
    return sorted(result.values(),key=lambda x:(x['site_key'],x['procedure_id']))
