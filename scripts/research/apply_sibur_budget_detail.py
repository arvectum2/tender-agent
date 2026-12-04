"""Attach verified archived budget/option evidence without promoting it to an award."""
from copy import deepcopy
from scripts.research.apply_sibur_electrical_service import render as render_v20


def apply(base,delta,selection):
    v=deepcopy(base);units={u['site_label']:u for u in v['units']};projects={p['project_id']:p for p in v['projects']};docs={}
    for x in delta['source_docs']:
        i=x['procedure_id'];z=selection[i];o=z['observation'];assert x['source_url'] in o['documentation_urls'] and x['source_sha256']==o['source_sha256'] and str(x['source_row'])==str(o['source_row']);key=(i,x['sha256'],x['source_url']);assert key not in docs;docs[key]=x
        if x['source_kind']=='archive_original':assert any(y['sha256']==x['sha256'] and y['url']==x['source_url'] and y['status']=='captured' for y in z['documents'])
        else:assert x['source_kind']=='new_legacy_original' and x['status']=='captured_and_text_extracted'
    seen={}
    for a in delta['assessments']:
        i=a['procedure_id'];p=projects[a['project_id']];assert i in p['procurement_ids'] and i not in seen and a['contract_price'] is None and not a['award_verified'];assert a['category'] in ('budget_only','budget_cancelled','budget_closed','option_intent_not_signed');assert a['source_notice']==selection[i]['observation'];assert all((i,x['sha256'],x['source_url']) in docs for x in a['source_docs']);assert a['source_docs'];p.setdefault('budget_option_assessments',[]).append(a);units[p['normalized_unit']].setdefault('budget_option_assessments',[]).append(a);seen[i]=p
    prior={(x.get('business_email') or '').lower() for u in units.values() for x in u['leadership']};new=set()
    for x in delta['roles']:
        i=x['procedure_id'];p=seen[i];u=units[p['normalized_unit']];assert x['site_key']==p['normalized_unit'] and not x['current_appointment_guaranteed'] and (i,x['source_sha256'],x['source_url']) in docs;assert not any(y['name']==x['name'] and y.get('source_url')==x['source_url'] for y in u['leadership']);u['leadership'].append(x);p['exact_technical_document_roles'].append(x)
        if x.get('business_email'):new.add(x['business_email'].lower())
    for p in projects.values():p['site_technical_roles']=units[p['normalized_unit']]['leadership']
    v['budget_detail_v21']=delta;c=v['coverage'];c.update(leadership_role_observations=sum(len(u['leadership']) for u in units.values()),exact_TZ_role_observations=c['exact_TZ_role_observations']+len(delta['roles']),exact_TZ_mailboxes=c['exact_TZ_mailboxes']+len(new-prior),budget_detail_procedures=len(seen),budget_detail_originals=len(docs),budget_detail_new_legacy_originals=sum(x['source_kind']=='new_legacy_original' for x in docs.values()));assert len(projects)==100 and sum(len(p['project_procurement_contacts']) for p in projects.values())==373 and not c['new_strict_awards'];v['schema']='sibur_commercial_report_v21';return v


def render(v):
    lines=['','## V21 — модернизация и опционы 2027','13 исходных документов, из них 12 повторно использованы и один DOC получен впервые для этого архива. Не подтвержденные цены/победители.']
    for a in v['budget_detail_v21']['assessments']:
        lines+=['',f"### {a['procedure_id']} | {a['category']}",a['scope'],a['execution'],a['decision']]
        for k in ('payment','qualification','bom','io','io_approx'):
            if k in a:lines.append(k+': '+str(a[k]))
        for d in a['source_docs']:lines.append('- '+d['source_url']+' SHA256 '+d['sha256'])
    return render_v20(v)+'\n'.join(lines)+'\n'
