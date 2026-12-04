"""Refresh owner-list observations; absence is not cancellation or award."""
from copy import deepcopy
from collections import Counter
from scripts.research.build_sibur_commercial_report import inn_valid
from scripts.research.apply_sibur_commercial_evidence_delta import render


def apply(base,watch,delta):
    v=deepcopy(base);prior=v['current_public_watch'];assert watch['comparison']['previous_snapshot']==prior['snapshot_source'] and watch['comparison']['previous_normalized_sha256']==prior['snapshot_normalized_sha256'];assert watch['coverage']['selected']==len(watch['rows'])
    latest={x['procedure_id']:x for x in watch['rows']};assert len(latest)==len(watch['rows']);missing={x['procedure_id']:x for x in watch['missing_prior_watch']};assert not latest.keys()&missing.keys();assert {x['procedure_id'] for x in prior['rows']}<=latest.keys()|missing.keys()
    for x in missing.values():assert x['award'] is None and x['status'] in ('not_observed_in_nonatomic_snapshot','conflicting_duplicate_observations')
    for x in latest.values():assert x['published_contact'] and x['observation']['status_raw']=='Прием предложений' and not x['authenticated_srm_verified'] and not x['verified_award'] and x['verified_price'] is None
    def fresh(i):
        x=latest[i];o=x['observation'];c=x['published_contact'];return dict(procedure=i,deadline_msk=x['deadline_msk'],source_url=o['source_url'],source_sha256=o['source_sha256'],source_row=o['source_row'],observed_at=x['observed_at'],contact=c['name_as_published'],email=c['email'],status_as_reported=o['status_raw'],source_kind='owner_public_list',current_srm_verified=False,title=o['title'],scope=o['subject'])
    units={x['site_label']:x for x in v['units']};u=units['СИБУР-Инновации'];identity=delta['identity'];assert inn_valid(identity['inn']) and u['legal_entity_identity'] is None;u['legal_entity_identity']=identity;u['kind']='corporate_service_or_function';u['source_urls'] += [identity['source_url'],identity['additional_source']];u['gap_flags']=[x for x in u['gap_flags'] if x not in ('legal_identity','technical_leadership')]
    a=delta['assessment'];i=a['procedure_id'];o=latest[i]['observation'];assert a['contract_price'] is None and not a['award_verified'];docs={(x['procedure_id'],x['sha256'],x['source_url']) for x in a['source_docs']};assert len(docs)==6 and all(x['procedure_id']==i and x['source_url'] in o['documentation_urls'] and x['source_sha256']==o['source_sha256'] and x['source_row']==o['source_row'] for x in a['source_docs'])
    for x in delta['roles']:
        assert not x['current_appointment_guaranteed'] and x['site_key']==u['site_label'];assert not any(y['name']==x['name'] and y.get('source_url')==x['source_url'] for y in u['leadership']);u['leadership'].append(x)
        if x.get('procedure_id'):assert (i,x['source_sha256'],x['source_url']) in docs and x['procedure_id']==i
    u['documented_context'].append(delta['owner_context']);u['supplemental_tender_assessments']=[a];v.setdefault('public_watch_history',[]).append(prior);v['current_public_watch']=watch
    for p in v['projects']:
        p['site_technical_roles']=units[p['normalized_unit']]['leadership'];p['previous_public_status_checks_v18']=p['fresh_status_checks'];p['fresh_status_checks']=[fresh(i) for i in p['procurement_ids'] if i in latest];p['watch_not_observed']=[missing[i] for i in p['procurement_ids'] if i in missing]
        if p['project_id'] in a['related_project_ids']:p['supplemental_tender_assessments']=[a]
        if p.get('pipeline_2027'):p['pipeline_2027']['fresh_notices']=p['fresh_status_checks']
    pipe=v['pipeline_2027'];old=pipe['fresh_notice_observations'];pipe['prior_fresh_notice_observations_v18']=old;pipe['fresh_notice_observations']=[fresh(i) for i in sorted({x['procedure'] for x in old}|{'2146688/1','2146702/1'}) if i in latest]
    for p in pipe['rows']:p['fresh_notices']=[fresh(i) for i in p['procedure_ids'] if i in latest]
    supplemental=delta['supplementary_2027'];assert len({x['procedure_id'] for x in supplemental})==len(supplemental) and all(x['procedure_id'] in latest and not x['confirmed_award'] for x in supplemental);v['supplementary_2027_watch']=supplemental;v['innovation_service_assessment']=a
    active=[x for x in units.values() if x['kind'] not in ('geographic_or_cross_site_label_not_legal_entity','nonindustrial_subsidiary')];c=v['coverage'];c.update(unit_kinds=dict(Counter(x['kind'] for x in units.values())),legal_identity_rows=sum(bool(x['legal_entity_identity']) for x in units.values()),leadership_role_observations=sum(len(x['leadership']) for x in units.values()),active_unit_technical_leadership_gaps=[x['site_label'] for x in active if not x['leadership']],exact_TZ_role_observations=c['exact_TZ_role_observations']+sum(bool(x.get('procedure_id')) for x in delta['roles']),exact_TZ_mailboxes=c['exact_TZ_mailboxes']+sum(bool(x.get('business_email')) for x in delta['roles']),fresh_public_notice_rows=len(latest),fresh_public_priority_notices=watch['coverage']['p0'],fresh_public_notice_contacts=watch['coverage']['contacts'],supplementary_2027_watch_rows=len(supplemental),supplemental_tender_assessment_rows=1,supplemental_originals_captured=len(docs));v['schema']='sibur_commercial_report_v18';assert len(v['projects'])==100 and sum(len(x['project_procurement_contacts']) for x in v['projects'])==373 and not c['new_strict_awards'];return v


def render_v18(v):
    m=render(v).replace('## V13 — подтверждение публичных сведений на 17.11.2026','## V18 — актуализация публичных сведений на 17.11.2026').replace('Все 29 объявленных страниц текущего списка пройдены; 345 уникальных ID, 346 строк. Один ID повторен; снимок не атомарный. Доступность SRM не проверена.','Все 30 объявленных страниц пройдены; 353 уникальных ID, 354 строки. Один ID имеет конфликтующие наблюдения; снимок не атомарный, восстановлен после обрыва соединения. Доступность SRM не проверена.')
    w=v['current_public_watch'];a=v['innovation_service_assessment'];lines=['','## V18 — изменения относительно утреннего списка',f"Новых ID: {len(w['comparison']['new_ids'])}; не обнаружено: {len(w['comparison']['absent_ids'])}; измененные строки: {len(w['comparison']['changed_rows'])}. Не обнаружено не значит отменено или завершено."]
    for x in w['comparison']['changed_rows']:lines.append('- '+x['procedure_id']+': '+str(x['changes']))
    for x in w['missing_prior_watch']:lines.append('- '+x['procedure_id']+': '+x['status'])
    lines+=['','## Дополнительные потребности 2027 года (отдельно от 21 карточки портфеля)']
    for x in v['supplementary_2027_watch']:lines.append(f"- {x['procedure_id']} | {x['site']} | {x['scope']} | {x['horizon']} | {x['source_url']}")
    lines+=['','## СИБУР-Инновации — ТОиР 2146688/1']+[f"{k}: {a[k]}" for k in ('scope','staffing','qualification','material_supply','payment_conflict','execution_start','execution_end_TZ','execution_end_information_card','decision')]
    for x in a['source_docs']:lines.append(f"- {x['source_url']} (SHA256 {x['sha256']})")
    return m+'\n'.join(lines)+'\n'
