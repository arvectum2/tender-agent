"""Attach scoped service and installed-base evidence to an existing verified snapshot."""
from copy import deepcopy
from scripts.research.apply_sibur_watch_refresh import render_v18


def apply(base,supp):
    v=deepcopy(base);w=v['current_public_watch'];rows={x['procedure_id']:x for x in w['rows']};new={x['procedure_id']:x for x in supp['watch_rows']};assert len(new)==len(supp['watch_rows']) and not rows.keys()&new.keys();assert not new.keys()&{x['procedure_id'] for x in w['missing_prior_watch']};units={u['site_label']:u for u in v['units']}
    for x in new.values():assert x['observation']['status_raw']=='Прием предложений' and x['published_contact'] and not x['authenticated_srm_verified'] and not x['verified_award'] and x['verified_price'] is None
    docs=set();a_by_id={x['procedure_id']:x for x in supp['assessments']};assert a_by_id.keys()==new.keys()
    for i,a in a_by_id.items():
        o=new[i]['observation'];assert a['contract_price'] is None and not a['award_verified']
        for d in a['source_docs']:
            assert d['procedure_id']==i and d['source_sha256']==o['source_sha256'] and d['source_row']==o['source_row'] and d['source_url'] in o['documentation_urls'];docs.add((i,d['sha256'],d['source_url']))
    assert len(docs)==5
    prior_emails={(x.get('business_email') or '').lower() for u in units.values() for x in u['leadership']};new_emails=set()
    for x in supp['roles']:
        assert (x['procedure_id'],x['source_sha256'],x['source_url']) in docs and not x['current_appointment_guaranteed'];u=units[x['site_key']];a=a_by_id[x['procedure_id']];assert x['site_key']==new[x['procedure_id']]['site_as_curated'] or x['site_key'] in {l['site_key'] for l in a.get('lots',[])};assert not any(y['name']==x['name'] and y.get('source_url')==x['source_url'] for y in u['leadership']);u['leadership'].append(x)
        if x.get('business_email'):new_emails.add(x['business_email'].lower())
    for i,a in a_by_id.items():
        sites={new[i]['site_as_curated']}|{l['site_key'] for l in a.get('lots',[])}
        for site in sites:units[site].setdefault('supplemental_tender_assessments',[]).append(a)
    for p in v['projects']:p['site_technical_roles']=units[p['normalized_unit']]['leadership']
    w['rows']=sorted(list(rows.values())+list(new.values()),key=lambda x:(x['deadline_msk'],x['procedure_id']));w['coverage']['selected']=len(w['rows']);w['coverage']['contacts']=sum(bool(x['published_contact']) for x in w['rows']);w['coverage']['p0']=sum(x['priority']=='P0' for x in w['rows']);v['supplementary_2027_watch']+=supp['supplementary_2027'];assert len({x['procedure_id'] for x in v['supplementary_2027_watch']})==len(v['supplementary_2027_watch']);v['service_qualification_supplement']=supp
    c=v['coverage'];c.update(leadership_role_observations=sum(len(x['leadership']) for x in units.values()),exact_TZ_role_observations=c['exact_TZ_role_observations']+len(supp['roles']),exact_TZ_mailboxes=c['exact_TZ_mailboxes']+len(new_emails-prior_emails),fresh_public_notice_rows=len(w['rows']),fresh_public_notice_contacts=w['coverage']['contacts'],supplementary_2027_watch_rows=len(v['supplementary_2027_watch']),supplemental_tender_assessment_rows=c['supplemental_tender_assessment_rows']+len(a_by_id),supplemental_originals_captured=c['supplemental_originals_captured']+len(docs));assert len(v['projects'])==100 and sum(len(p['project_procurement_contacts']) for p in v['projects'])==373 and not c['new_strict_awards'];v['schema']='sibur_commercial_report_v19';return v


def render_v19(v):
    lines=['','## V19 — дополнительные сервисные закупки из того же дневного снимка','Смежный компрессорный сервис и специализированный НК выделены отдельно от основных лотов АСУТП.']
    for a in v['service_qualification_supplement']['assessments']:
        lines+=['',f"### {a['procedure_id']}",a['scope'],a.get('execution_conflict') or a['execution_start']+' — '+a['execution_end'],a['payment'],a['qualification'],a['decision']]
        for l in a.get('lots',[]):lines.append(f"- Лот {l['lot']} | {l['site_key']} | {l['brand_as_published']} | {l['contact']} | {l['business_email']}")
        if a.get('equipment_positions'):lines.append('Резервуары: '+', '.join(a['equipment_positions']))
        for d in a['source_docs']:lines.append('- '+d['source_url']+' SHA256 '+d['sha256'])
    return render_v18(v)+'\n'.join(lines)+'\n'
