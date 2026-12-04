"""Extend project-linked technical evidence without promoting a draft to an award."""
from collections import Counter
from copy import deepcopy
from scripts.research.build_sibur_commercial_matrix import build,render


def apply(base,delta):
    v=deepcopy(base);projects={p['project_id']:p for p in v['projects']};units={u['site_label']:u for u in v['units']};docs={}
    for x in delta['source_docs']:
        p=projects[x['project_id']];assert p['normalized_unit']==x['unit'] and x['procedure_id'] in p['procurement_ids'];assert any(y['latest_project_matched_observation']['external_id']==x['procedure_id'] and y['latest_project_matched_observation']['source_sha256']==x['source_sha256'] and str(y['latest_project_matched_observation']['source_row'])==str(x['source_row']) for y in p['project_procurement_contacts']);key=(x['project_id'],x['procedure_id'],x['sha256'],x['source_url']);assert key not in docs;docs[key]=x
    prior_emails={(x.get('business_email') or '').lower() for u in units.values() for x in u['leadership']};new_emails=set();seen=set()
    for x in delta['roles']:
        p=projects[x['project_id']];u=units[x['site_key']];assert u['site_label']==p['normalized_unit'] and (x['project_id'],x['procedure_id'],x['source_sha256'],x['source_url']) in docs and not x['current_appointment_guaranteed'];key=(x['project_id'],x['procedure_id'],x['name'],x['source_sha256']);assert key not in seen;seen.add(key);assert not any(y['name']==x['name'] and y.get('source_url')==x['source_url'] for y in u['leadership']);u['leadership'].append(x);p['exact_technical_document_roles'].append(x)
        if x.get('business_email'):new_emails.add(x['business_email'].lower())
    assessed=set()
    for x in delta['assessments']:
        p=projects[x['project_id']];i=x['procedure_id'];assert i in p['procurement_ids'] and i not in assessed and not x['award_verified'] and x['contract_price'] is None;assert x['source_docs'] and all((p['project_id'],i,y['sha256'],y['source_url']) in docs for y in x['source_docs']);p.setdefault('tender_assessments',[]).append(x);u=units[p['normalized_unit']];u.setdefault('supplemental_tender_assessments',[]).append(x);assessed.add(i)
    for p in projects.values():p['site_technical_roles']=units[p['normalized_unit']]['leadership']
    for u in units.values():
        if u['leadership']:u['gap_flags']=[g for g in u['gap_flags'] if g!='technical_leadership']
    pipe=v['pipeline_2027'];old_ids={x['project_id'] for x in pipe['rows']}
    for k in ('NPP_WEG_MOTOR_SERVICE','CPT_SUPCON_COMMISSIONING'):
        p=projects[k];assert k not in old_ids;a=next(x for x in delta['assessments'] if x['project_id']==k);row=dict(project_id=k,unit=p['normalized_unit'],project_name=p['project_name'],priority=p['priority'],timing_evidence=a['execution'],category='documented_horizon_status_to_verify',explicit_2027_horizon=True,fresh_notices=[],procedure_ids=[a['procedure_id']],source_url=a['source_docs'][0]['source_url'],buyer_examples=p['exact_buyer_examples'],next_action=a['decision'],confirmed_award=False,confirmed_revenue=None);pipe['rows'].append(row);p['pipeline_2027']=row
    pipe['coverage'].update(opportunity_rows=len(pipe['rows']),explicit_horizon_rows=sum(x['explicit_2027_horizon'] for x in pipe['rows']),categories=dict(Counter(x['category'] for x in pipe['rows'])))
    c=v['coverage'];c.update(leadership_role_observations=sum(len(u['leadership']) for u in units.values()),exact_TZ_role_observations=c['exact_TZ_role_observations']+len(delta['roles']),exact_TZ_mailboxes=c['exact_TZ_mailboxes']+len(new_emails-prior_emails),p0_technical_originals=len(docs),p0_technical_assessments=len(assessed),pipeline_rows=len(pipe['rows']),active_unit_technical_leadership_gaps=[u['site_label'] for u in units.values() if u['kind'] not in ('geographic_or_cross_site_label_not_legal_entity','nonindustrial_subsidiary') and not u['leadership']]);assert len(projects)==100 and sum(len(p['project_procurement_contacts']) for p in projects.values())==373 and not c['new_strict_awards'];v['p0_technical_delta_v25']=delta;v['schema']='sibur_commercial_report_v25';return v


def matrix(v,prior,cutoff):
    m=build(v,cutoff);m['styrene_terms']=prior['styrene_terms'];m['energy_strategy']=prior['energy_strategy'];m['styrene_terms_source_sha256']=prior['styrene_terms_source_sha256'];old=next(x for x in prior['projects'] if x['project_id']=='STYRENE');new=next(x for x in m['projects'] if x['project_id']=='STYRENE');assert old['horizon']['explicit_2027_horizon'] and not new['horizon']['explicit_2027_horizon'];new['horizon']=deepcopy(old['horizon']);m['coverage']['pipeline_explicit_2027_after_verified_overlay']=sum(bool(x['horizon'] and x['horizon']['explicit_2027_horizon']) for x in m['projects']);m['buyer_directory']=v['buyer_directory'];m['official_function_contacts']=v['official_function_contacts'];m['coverage']['buyer_directory_rows']=len(m['buyer_directory']);m['coverage']['official_function_rows']=len(m['official_function_contacts']);m['p0_technical_delta_v25']=v['p0_technical_delta_v25'];m['schema']='sibur_commercial_matrix_v25';return m


def render_v25(m):
    s=render(m).replace('# Коммерческая матрица СИБУР V24','# Коммерческая матрица СИБУР V25',1);lines=['','## V25 — технические контакты и два дополнительных горизонта 2027']
    for a in m['p0_technical_delta_v25']['assessments']:
        lines.extend(['',a['procedure_id']+' | '+a['scope'],a['decision']])
        for k in ('execution','qualification','payment','equipment'):
            if k in a:lines.append(k+': '+str(a[k]))
        for x in a['source_docs']:lines.append('- '+x['source_url']+' SHA256 '+x['sha256'])
    lines.append(str(m['p0_technical_delta_v25']['screen_summary']));return s+'\n'.join(lines)+'\n'
