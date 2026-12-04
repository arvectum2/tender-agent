"""Strict site-name and technical-title screening; not an award/active-order classifier."""
import collections,re
PATTERNS={'Белозерный ГПЗ':r'белоз[её]рн','Муравленковский ГПЗ':r'муравленков','Нижневартовский ГПЗ':r'нижневартовск','Южно-Балыкский ГПЗ':r'южно.балык','БИАКСПЛЕН — Курский филиал':r'курск','БИАКСПЛЕН — Новокуйбышевский филиал':r'новокуйбышев','БИАКСПЛЕН — Томский филиал':r'томск','БИАКСПЛЕН — Балахнинский филиал':r'балахн|гидроторф','БИАКСПЛЕН — Железнодорожненский филиал':r'железнодорожненск|саввино'}
TECH=re.compile(r'асу|кип|электр|рза|чрп|упп|привод|компрессор|кру|ктп|шкаф|двигател|подстанц',re.I)
# Description fields can name multiple consuming branches. Keep those associations
# as procedure/site candidates, not separate lots or contract counterparties.
SUBJECT_PATTERNS={**PATTERNS,'Муравленковский ГПЗ':r'муравленков|\bмгпп\b','Южно-Балыкский ГПЗ':r'южно[ -]балык|\bюбгпз\b','Белозерный ГПЗ':r'белоз[её]рн|\bбгпз\b','Нижневартовский ГПЗ':r'нижневартовск.{0,12}гпз|\bнвгпз\b','БИАКСПЛЕН — Новокуйбышевский филиал':r'новокуйбышев|биаксплен\s*бн\b','БИАКСПЛЕН — Томский филиал':r'томск|биаксплен\s*бт\b','БИАКСПЛЕН — Железнодорожненский филиал':r'железнодорожненск|саввино|биаксплен\s*бж\b'}

def screen(rows, include_subject=False):
    result={}
    for row in rows:
        for obs in row['observations']:
            title=obs.get('title','');organizer=obs.get('organizer','')
            text=title+' '+obs.get('subject','') if include_subject else title
            patterns=SUBJECT_PATTERNS if include_subject else PATTERNS
            if not TECH.search(text) and not (include_subject and re.search(r'датчик|контроллер|насос|измерен|автоматиз',text,re.I)):continue
            for site,pat in patterns.items():
                if not re.search(pat,text,re.I):continue
                if site.startswith('БИАКСПЛЕН') and not re.search(r'биаксплен|бпл',text+' '+organizer,re.I):continue
                if site=='Нижневартовский ГПЗ' and not re.search(r'гпз|газоперерабатывающ',text,re.I):continue
                if site=='Белозерный ГПЗ' and not re.search(r'гпз|белоз[её]рн',text,re.I):continue
                key=(site,row['external_id']);item=result.setdefault(key,{'site_key':site,'procedure_id':row['external_id'],'evidence_grade':'publication_title_or_subject_candidate' if include_subject else 'archived_title_site_match','observations':[],'current_order_verified':False,'signed_award_verified':False});evidence={k:obs.get(k) for k in ('title','subject','organizer','published_raw','deadline_raw','source_url','source_sha256','source_row','status_raw','documentation_urls')}
                if evidence not in item['observations']:item['observations'].append(evidence)
    return sorted(result.values(),key=lambda x:(x['site_key'],x['procedure_id']))
