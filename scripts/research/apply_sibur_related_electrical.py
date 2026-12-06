"""Keep exact legal buyer separate from procurement organizer; preserve planning conflicts."""
from collections import Counter
from copy import deepcopy
from scripts.research.build_sibur_commercial_report import inn_valid
from scripts.research.apply_sibur_budget_detail import render as render_v21


def apply(base,delta,selection):
    v=deepcopy(base);units={u['site_label']:u for u in v['units']};projects={p['project_id']:p for p in v['projects']};docs={}
    for x in delta['source_docs']:
        o=selection[x['procedure_id']]['observation'];assert x['source_url'] in o['documentation_urls'] and x['source_sha256']==o['source_sha256'] and str(x['source_row'])==str(o['source_row']);key=(x['procedure_id'],x['sha256'],x['source_url']);assert key not in docs;docs[key]=x
    a_by={x['procedure_id']:x for x in delta['assessments']};assert len(a_by)==len(delta['assessments'])
    for i,a in a_by.items():
        p=projects[a['project_id']];assert i in p['procurement_ids'] and not a['award_verified'] and a['contract_price'] is None and all((i,x['sha256'],x['source_url']) in docs for x in a['source_docs']);p.setdefault('related_electrical_assessments',[]).append(a);units[p['normalized_unit']].setdefault('related_electrical_assessments',[]).append(a)
    prior={(x.get('business_email') or '').lower() for u in units.values() for x in u['leadership']};new=set()
    for x in delta['roles']:
        i=x['procedure_id'];p=projects[a_by[i]['project_id']];u=units[p['normalized_unit']];assert x['site_key']==p['normalized_unit'] and (i,x['source_sha256'],x['source_url']) in docs and not x['current_appointment_guaranteed'];assert not any(y['name']==x['name'] and y.get('source_url')==x['source_url'] for y in u['leadership']);u['leadership'].append(x);p['exact_technical_document_roles'].append(x);new.add(x['business_email'].lower())
    u=units[delta['site_key']];assert u['legal_entity_identity'] is None and inn_valid(delta['identity']['inn']);u['legal_entity_identity']=delta['identity'];u['source_urls'].append(delta['identity']['source_url']);u['leadership'].append(delta['identity_role']);u['kind']='documented_legal_procurement_entity_perimeter_unverified';u['gap_flags']=[x for x in u['gap_flags'] if x not in ('legal_identity','technical_leadership')]+['group_perimeter_unverified'];u['business_route_available']=True
    for p in projects.values():p['site_technical_roles']=units[p['normalized_unit']]['leadership']
    watch=next(x for x in v['current_public_watch']['rows'] if x['procedure_id']=='2145658/1');assert watch['observation']['organizer']=='ООО «ПОЛИОМ»';watch['prior_site_as_curated']=watch['site_as_curated'];watch['site_as_curated']=delta['site_key'];watch['documented_legal_buyer']=delta['identity']['legal_name'];watch['legal_buyer_source']=a_by['2145658/1']['source_docs'][0]['source_url']
    v['related_electrical_detail_v22']=delta;c=v['coverage'];c.update(unit_kinds=dict(Counter(u['kind'] for u in units.values())),legal_identity_rows=sum(bool(u['legal_entity_identity']) for u in units.values()),leadership_role_observations=sum(len(u['leadership']) for u in units.values()),exact_TZ_role_observations=c['exact_TZ_role_observations']+len(delta['roles']),exact_TZ_mailboxes=c['exact_TZ_mailboxes']+len(new-prior),related_electrical_originals=len(docs));assert len(projects)==100 and sum(len(p['project_procurement_contacts']) for p in projects.values())==373 and not c['new_strict_awards'];v['schema']='sibur_commercial_report_v22';return v


def render(v):
    d=v['related_electrical_detail_v22'];lines=['','## V22 — уточнение ЦРП-5 и покупателя Сибгазполимер']
    for a in d['assessments']:
        lines+=['',a['procedure_id']+' | '+a['scope'],a['execution'],a['qualification'],a['decision']]
        for x in a['source_docs']:lines.append('- '+x['source_url']+' SHA256 '+x['sha256'])
    lines+=['','Отдельный покупатель АО Сибгазполимер, ИНН '+d['identity']['inn']+'; периметр владения не подтвержден.']+d['notes'];return render_v21(v)+'\n'.join(lines)+'\n'
