"""Apply reviewed disclosures, contractor evidence and a fresh public notice snapshot."""
from copy import deepcopy
import collections
from scripts.research.build_sibur_commercial_report import inn_valid
from scripts.research.extend_sibur_commercial_report import render

def apply(base,disclosure,channels,edges,watch):
    v=deepcopy(base);units={x['site_label']:x for x in v['units']};assert len(units)==59
    for x in disclosure['roles']:
        assert x['source_sha256'] and x['source_page']>0 and not x['current_appointment_guaranteed']
        u=units[x['site_key']];assert not any(y['name']==x['name'] and y.get('source_url')==x['source_url'] for y in u['leadership']);u['leadership'].append(x)
        if 'technical_leadership' in u['gap_flags']:u['gap_flags'].remove('technical_leadership')
    plan=disclosure['repair_plan'];assert plan['status']=='published_owner_maintenance_plan_not_procurement';units[plan['site_key']]['documented_context'].append(plan);v['owner_maintenance_plans_2027']=[plan]
    units[disclosure['profile_only']['site_key']]['procurement_history_boundary']=disclosure['profile_only']
    known={x.get('inn') for x in v['contractor_channels']}
    for x in channels:
        assert inn_valid(x['inn']) and x['inn'] not in known;known.add(x['inn']);v['contractor_channels'].append(x)
    for x in edges:
        assert x['verified_host_award'] is False and x['source_url'];v['contractor_evidence']['role_and_contract_observations'].append(x)
    latest={x['procedure_id']:x for x in watch['rows']};assert len(latest)==len(watch['rows'])
    def fresh(x):
        o=x['observation'];c=x['published_contact'];assert c and o['status_raw']=='Прием предложений' and o['source_sha256'];assert x['authenticated_srm_verified'] is False and not x['verified_award'] and x['verified_price'] is None
        return {'procedure':x['procedure_id'],'deadline_msk':x['deadline_msk'],'source_url':o['source_url'],'source_sha256':o['source_sha256'],'source_row':o['source_row'],'observed_at':x['observed_at'],'contact':c['name_as_published'],'email':c['email'],'status_as_reported':o['status_raw'],'source_kind':'owner_public_list','current_srm_verified':False,'title':o['title'],'scope':o['subject']}
    for p in v['projects']:
        p['site_technical_roles']=units[p['normalized_unit']]['leadership'];p['prior_fresh_status_checks']=p['fresh_status_checks'];p['fresh_status_checks']=[fresh(latest[i]) for i in p['procurement_ids'] if i in latest]
        if p.get('pipeline_2027'):p['pipeline_2027']['fresh_notices']=p['fresh_status_checks']
    pipeline=v['pipeline_2027'];pipeline['previous_fresh_notice_observations']=pipeline['fresh_notice_observations'];old={x['procedure'] for x in pipeline['previous_fresh_notice_observations']};prior=old|{'2146194/1','2146269/1'};pipeline['fresh_notice_observations']=[fresh(latest[i]) for i in sorted(prior) if i in latest];pipeline['official_plan_check_v13']=disclosure['official_annual_plan_check']
    for x in pipeline['rows']:x['fresh_notices']=[fresh(latest[i]) for i in x['procedure_ids'] if i in latest]
    active=[u for u in units.values() if u['kind'] not in ('geographic_or_cross_site_label_not_legal_entity','nonindustrial_subsidiary')];industrial=[u for u in active if u['kind'] in ('official_industrial_or_infrastructure_entity','production_branch')]
    v['schema']='sibur_commercial_report_v13';v['current_public_watch']=watch;v['coverage'].update(leadership_role_observations=sum(len(u['leadership']) for u in units.values()),industrial_with_leadership=sum(bool(u['leadership']) for u in industrial),industrial_with_documented_need=sum('documented_project_or_need' not in u['gap_flags'] for u in industrial),active_unit_technical_leadership_gaps=[u['site_label'] for u in active if not u['leadership']],active_unit_documented_need_gaps=[u['site_label'] for u in active if 'documented_project_or_need' in u['gap_flags']],contractor_channel_records=len(v['contractor_channels']),contractor_role_contract_evidence_rows=len(v['contractor_evidence']['role_and_contract_observations']),owner_maintenance_plans_2027=len(v['owner_maintenance_plans_2027']),fresh_public_notice_rows=len(latest),fresh_public_priority_notices=sum(x['priority']=='P0' for x in watch['rows']),fresh_public_notice_contacts=sum(bool(x['published_contact']) for x in watch['rows']))
    assert len(v['projects'])==100 and sum(len(p['project_procurement_contacts']) for p in v['projects'])==373 and len(v['buyer_directory'])==320 and len(pipeline['rows'])==20
    return v

def render_v13(v):
    text=render(v);lines=['','## V13 — подтверждение публичных сведений на 17.11.2026','Все 29 объявленных страниц текущего списка пройдены; 345 уникальных ID, 346 строк. Один ID повторен; снимок не атомарный. Доступность SRM не проверена.','Оперативные позиции: '+str(len(v['current_public_watch']['rows']))+'; бюджеты и технические проработки остаются отдельными.']
    for x in v['current_public_watch']['rows']:
        o=x['observation'];c=x['published_contact'];lines.append(f"- {x['priority']} {x['procedure_id']} | {x['site_as_curated']} | {o['title']} | {x['deadline_msk']} МСК | {x['commercial_kind']} | {c['name_as_published']}, {c['email']} | {o['source_url']} | {x['observed_at']}")
    lines+=['','## График ТОиР на 2027 год — отдельный от годового плана закупок']
    for p in v['owner_maintenance_plans_2027']:
        lines.append(f"- {p['site_key']}: {p['scope']}; {p['source_url']}; {p['note']}")
        for x in p['equipment']:lines.append(f"  - {x['object']}: {x['equipment']}; {x['start']} — {x['end']}")
    lines+=['','План закупок группы: на проверенной официальной странице по-прежнему опубликован только 2026 год. СИБУР Энерго: публичные исторические закупки ПО энергосбыта не доказывают потребность в оборудовании. Не установлены новые подтвержденные подписанные цены/результаты процедур.']
    return text+'\n'.join(lines)+'\n'
