"""Attach commissioning quantities and planning documents without inferring open work."""
from scripts.research.apply_sibur_commercial_evidence_delta import apply as apply_partner
from scripts.research.apply_sibur_related_electrical import render as render_v22


def apply(base,delta,selection,partner):
    v=apply_partner(base,partner); units={u['site_label']:u for u in v['units']}; projects={p['project_id']:p for p in v['projects']}; docs={}
    for x in delta['source_docs']:
        i=x['procedure_id'];o=selection[i]['observation'];assert x['source_url'] in o['documentation_urls'] and x['source_sha256']==o['source_sha256'] and str(x['source_row'])==str(o['source_row']);key=(i,x['sha256'],x['source_url']);assert key not in docs;docs[key]=x
        assert any(y['url']==x['source_url'] and y['status']=='captured' and y['sha256']==(x['archive_sha256'] or x['sha256']) for y in selection[i]['documents'])
    seen={}
    for a in delta['assessments']:
        i=a['procedure_id'];p=projects[a['project_id']];assert i in p['procurement_ids'] and i not in seen and not a['award_verified'] and a['contract_price'] is None and a['source_notice']==selection[i]['observation'];assert all((i,x['sha256'],x['source_url']) in docs for x in a['source_docs']);assert bool(a['source_docs'])==(a['category']!='notice_only_cancelled_budget');p.setdefault('commissioning_assessments',[]).append(a);units[p['normalized_unit']].setdefault('commissioning_assessments',[]).append(a);seen[i]=p
    prior={(x.get('business_email') or '').lower() for u in units.values() for x in u['leadership']};new=set()
    for x in delta['roles']:
        i=x['procedure_id'];p=seen[i];u=units[p['normalized_unit']];assert x['site_key']==p['normalized_unit'] and (i,x['source_sha256'],x['source_url']) in docs and not x['current_appointment_guaranteed'];assert not any(y['name']==x['name'] and y.get('source_url')==x['source_url'] for y in u['leadership']);u['leadership'].append(x);p['exact_technical_document_roles'].append(x);new.add(x['business_email'].lower())
    for p in projects.values():p['site_technical_roles']=units[p['normalized_unit']]['leadership']
    v['commissioning_detail_v23']=delta; c=v['coverage']; c.update(leadership_role_observations=sum(len(u['leadership']) for u in units.values()),exact_TZ_role_observations=c['exact_TZ_role_observations']+len(delta['roles']),exact_TZ_mailboxes=c['exact_TZ_mailboxes']+len(new-prior),commissioning_detail_procedures=len(seen),commissioning_detail_originals=len(docs),commissioning_detail_notice_only=sum(not x['source_docs'] for x in delta['assessments']));assert len(projects)==100 and sum(len(p['project_procurement_contacts']) for p in projects.values())==373 and not c['new_strict_awards'];v['schema']='sibur_commercial_report_v23';return v


def render(v):
    d=v['commissioning_detail_v23'];lines=['','## V23 — ДГП-2, ПП-3 и электрические пакеты НПГ/СПР','Архивные объемы испытаний и бюджетные оценки не являются открытыми заказами.','Стадия ДГП-2: 92% на 21.09.2026; официальный источник: '+d['owner_status']['source_url']]
    for a in d['assessments']:
        lines+=['',a['procedure_id']+' | '+a['category'],a['scope'],a['decision']]
        for k in ('execution','qualification','payment','volumes'):
            if k in a:lines.append(k+': '+str(a[k]))
        for x in a['source_docs']:lines.append('- '+x['source_url']+' | '+x['member_name']+' | SHA256 '+x['sha256'])
        if not a['source_docs']:lines.append('Только архивный анонс; файлы недоступны.')
    return render_v22(v)+'\n'.join(lines)+'\n'
