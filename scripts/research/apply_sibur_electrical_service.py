"""Attach exact installed-base and technical evidence to existing projects."""
from scripts.research.apply_sibur_commercial_evidence_delta import apply as apply_partner
from scripts.research.apply_sibur_service_supplement import render_v19


def apply(base,delta,partner):
    v=apply_partner(base,partner);watch={x['procedure_id']:x['observation'] for x in v['current_public_watch']['rows']};units={x['site_label']:x for x in v['units']};projects={x['project_id']:x for x in v['projects']};docs=set();seen={}
    for x in delta['source_receipts']:
        i=x['procedure_id'];o=watch[i];assert x['status']=='captured' and x['source_url'] in o['documentation_urls'] and x['source_sha256']==o['source_sha256'] and x['source_row']==o['source_row'];docs.add((i,x['sha256'],x['source_url']))
    assert len(docs)==len(delta['source_receipts'])
    def valid(x):return (x['procedure_id'],x['sha256'],x['source_url']) in docs
    for a in delta['assessments']:
        i=a['procedure_id'];p=projects[a['project_id']];assert i in p['procurement_ids'] and p['normalized_unit']==a['unit'] and i not in seen and a['contract_price'] is None and not a['award_verified'];assert all(x['procedure_id']==i and valid(x) for x in a['source_docs']);p.setdefault('tender_assessments',[]).append(a);units[a['unit']].setdefault('supplemental_tender_assessments',[]).append(a);seen[i]=a
    prior_emails={(x.get('business_email') or '').lower() for u in units.values() for x in u['leadership']};new_emails=set()
    for x in delta['roles']:
        assert not x['current_appointment_guaranteed'] and (x['procedure_id'],x['source_sha256'],x['source_url']) in docs and x['site_key']==seen[x['procedure_id']]['unit'];u=units[x['site_key']];assert not any(y['name']==x['name'] and y.get('source_url')==x['source_url'] for y in u['leadership']);u['leadership'].append(x);projects[seen[x['procedure_id']]['project_id']]['exact_technical_document_roles'].append(x);new_emails.add(x['business_email'].lower())
    ib=delta['installed_base'];a=ib['AUMA'];m=ib['motors'];assert len(a['branches'])==4 and valid(m['source_doc']);assert all(valid(x['source_doc']) and len(x['raw_rows'])==x['numbered_rows'] and x['not_explicitly_excluded']==x['numbered_rows']-len(x['explicitly_not_applicable']) for x in a['branches']);assert a['numbered_rows']==sum(x['numbered_rows'] for x in a['branches']) and a['explicitly_excluded']==sum(len(x['explicitly_not_applicable']) for x in a['branches']) and a['not_explicitly_excluded']==a['numbered_rows']-a['explicitly_excluded'];assert len(a['common_mtr_rows'])==257 and len(m['rows'])==m['count']==166
    for b in a['branches']:units[b['site_key']].setdefault('installed_base_evidence',[]).append({'procedure_id':'2146167/1','evidence':b})
    units['НКНХ'].setdefault('installed_base_evidence',[]).append({'procedure_id':'2145706/1','evidence':m})
    for p in projects.values():p['site_technical_roles']=units[p['normalized_unit']]['leadership']
    v['electrical_service_detail_v20']=delta;c=v['coverage'];c.update(leadership_role_observations=sum(len(u['leadership']) for u in units.values()),exact_TZ_role_observations=c['exact_TZ_role_observations']+len(delta['roles']),exact_TZ_mailboxes=c['exact_TZ_mailboxes']+len(new_emails-prior_emails),supplemental_tender_assessment_rows=c['supplemental_tender_assessment_rows']+len(seen),supplemental_originals_captured=c['supplemental_originals_captured']+len(docs),auma_numbered_equipment_rows=a['numbered_rows'],auma_explicitly_excluded_rows=a['explicitly_excluded'],auma_common_MTR_rows=len(a['common_mtr_rows']),motor_specification_rows=m['count']);return v


def render(v):
    d=v['electrical_service_detail_v20'];a=d['installed_base']['AUMA'];m=d['installed_base']['motors'];lines=['','## V20 — электродвигатели и AUMA','Перечни оборудования, не объем гарантированных заказов. 229 строк, 20 явно неприменимых, 257 общих строк ЗИП.']
    for x in d['assessments']:
        lines+=['',f"### {x['procedure_id']}",x['scope'],x['execution'],x['qualification'],x['payment'],x['decision']]
        for q in x['source_docs']:lines.append(f"- {q['source_url']} SHA256 {q['sha256']}")
    for b in a['branches']:lines.append(f"- {b['site_key']} | {b['numbered_rows']} | исключено {len(b['explicitly_not_applicable'])} | {b['source_doc']['source_url']}")
    lines+=['',f"НКНХ: {m['count']} строк, {m['min_kw']}–{m['max_kw']} кВт, от 1 МВт: {m['at_least_1mw']}. Полные исходные перечни в JSON.",'Приводы и техника: потенциальный партнер, не подтвержденный победитель СТГ. РемЭлектро — незаполненная карта, не подтвержденный договор.']
    return render_v19(v)+'\n'.join(lines)+'\n'
