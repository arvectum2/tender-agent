"""Attach traceable compressor and lifecycle sources without promoting planned work to awards."""
from collections import Counter
from scripts.research.apply_sibur_commercial_evidence_delta import apply as apply_partner
from scripts.research.apply_sibur_p0_technical_delta import matrix as build_matrix,render_v25


def apply(base,delta,partner):
    v=apply_partner(base,partner); projects={p['project_id']:p for p in v['projects']}; units={u['site_label']:u for u in v['units']}; docs={}
    for x in delta['source_docs']:
        p=projects[x['project_id']];assert x['status']=='captured' and x['procedure_id'] in p['procurement_ids']; assert any(y['latest_project_matched_observation']['external_id']==x['procedure_id'] and y['latest_project_matched_observation']['source_sha256']==x['source_sha256'] and str(y['latest_project_matched_observation']['source_row'])==str(x['source_row']) for y in p['project_procurement_contacts']);key=(x['project_id'],x['procedure_id'],x['sha256'],x['source_url']);assert key not in docs;docs[key]=x
    prior={(x.get('business_email') or '').lower() for u in units.values() for x in u['leadership']};new=set()
    for x in delta['roles']:
        p=projects[x['project_id']];u=units[p['normalized_unit']];assert x['site_key']==u['site_label'] and not x['current_appointment_guaranteed'] and (x['project_id'],x['procedure_id'],x['source_sha256'],x['source_url']) in docs;assert not any(y['name']==x['name'] and y.get('source_url')==x['source_url'] for y in u['leadership']);u['leadership'].append(x);p['exact_technical_document_roles'].append(x)
        if x.get('business_email'):new.add(x['business_email'].lower())
    for x in delta['assessments']:
        p=projects[x['project_id']]; assert x['source_docs'] and not x['award_verified'] and x['contract_price'] is None and all((p['project_id'],x['procedure_id'],y['sha256'],y['source_url']) in docs for y in x['source_docs']);p.setdefault('tender_assessments',[]).append(x);units[p['normalized_unit']].setdefault('supplemental_tender_assessments',[]).append(x)
    for p in projects.values():p['site_technical_roles']=units[p['normalized_unit']]['leadership']
    pipe=v['pipeline_2027'];k='KOS_COMPRESSOR_CONTROL';p=projects[k];a=next(x for x in delta['assessments'] if x['project_id']==k);assert k not in {x['project_id'] for x in pipe['rows']};row=dict(project_id=k,unit=p['normalized_unit'],project_name=p['project_name'],priority=p['priority'],timing_evidence=a['execution']+'; конфликт дат приема, основной конкурс не подтвержден',category='budget_or_option_followup',explicit_2027_horizon=True,fresh_notices=[],procedure_ids=[a['procedure_id']],source_url=a['source_docs'][0]['source_url'],buyer_examples=p['exact_buyer_examples'],next_action=a['decision'],confirmed_award=False,confirmed_revenue=None);pipe['rows'].append(row);p['pipeline_2027']=row
    pipe['coverage'].update(opportunity_rows=len(pipe['rows']),explicit_horizon_rows=sum(x['explicit_2027_horizon'] for x in pipe['rows']),categories=dict(Counter(x['category'] for x in pipe['rows'])))
    c=v['coverage'];c.update(leadership_role_observations=sum(len(u['leadership']) for u in units.values()),exact_TZ_role_observations=c['exact_TZ_role_observations']+len(delta['roles']),exact_TZ_mailboxes=c['exact_TZ_mailboxes']+len(new-prior),pipeline_rows=len(pipe['rows']),compressor_service_document_refs=len(docs),compressor_service_unique_originals=len({x['sha256'] for x in docs.values()}));assert not c['new_strict_awards'];v['compressor_service_delta_v26']=delta;return v


def matrix(v,prior,cutoff):
    m=build_matrix(v,prior,cutoff);m['compressor_service_delta_v26']=v['compressor_service_delta_v26'];m['schema']='sibur_commercial_matrix_v26';return m


def render(m):
    lines=['','## V26 — оборудование компрессорного сервиса и подрядные связи']
    for a in m['compressor_service_delta_v26']['assessments']:
        lines+=['',a['procedure_id']+' | '+a['scope'],a['decision']]
        for k in ('execution','qualification','payment','equipment','system_rows','deadline_evidence'):
            if k in a:lines.append(k+': '+str(a[k]))
        for x in a['source_docs']:lines.append('- '+x['source_url']+' SHA256 '+x['sha256'])
    return render_v25(m).replace('# Коммерческая матрица СИБУР V25','# Коммерческая матрица СИБУР V26',1)+'\n'.join(lines)+'\n'
