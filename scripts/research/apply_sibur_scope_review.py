"""Preserve exact scope boundaries and reviewed original corrections."""
from copy import deepcopy
from collections import Counter
from scripts.research.build_sibur_commercial_report import inn_valid
from scripts.research.apply_sibur_disclosure_delta import render_v13


def scope_class(row):
    p=row['project']
    if p.startswith('EXTERNAL_'):return 'external'
    if p.endswith('_UNRESOLVED'):return 'unresolved'
    return 'sibur_project_attributed'


def apply(base,visual,delta):
    v=deepcopy(base);t=v['tender_deepening'];a=visual['assessment'];h=visual['supersedes_pending_sha256'];pending=[x for x in t['review_pending'] if x['sha256']==h];assert len(pending)==1 and a['visual_review']['pages']==[1,2,3] and a['visual_review']['document_sha256']==h
    assert any(x['sha256']==h and x['procedure_id']==a['procedure_id'] and x['source_url']==pending[0]['source_url'] for x in t['source_receipts']);assert a['contract_price'] is None and not a['award_verified'];t['review_pending']=[x for x in t['review_pending'] if x['sha256']!=h];t.setdefault('review_completed',[]).append(a['visual_review']);t['note']='18 SHA-verified originals, 17 usable text extracts and one manually visually reviewed three-page scan. No verified awards or prices.'
    old=next(x for x in t['assessments'] if x['procedure_id']==a['procedure_id']);t['assessment_history']=[old];t['assessments']=[a if x['procedure_id']==a['procedure_id'] else x for x in t['assessments']];units={u['site_label']:u for u in v['units']}
    for x in visual['roles']:
        assert x['source_sha256']==h and x['source_url']==pending[0]['source_url'] and x['procedure_id']==a['procedure_id'] and not x['current_appointment_guaranteed'];units[x['site_key']]['leadership'].append(x);t['roles'].append(x)
    for p in v['projects']:
        p['site_technical_roles']=units[p['normalized_unit']]['leadership']
        if a['procedure_id'] in p['procurement_ids']:
            p['exact_technical_document_roles']+=visual['roles'];p['tender_assessments']=[a];p['offer_hypothesis']='ЭМР, ПНР, кабель и прочие материалы исполнения; основной ИБП и щиты поставляет заказчик.';p['next_action']=a['decision'];p['stage_as_reported']='ТЗ предусматривает заключительный этап на остановочном ремонте 2027 года; факт заключения договора не установлен.'
            assert p['pipeline_2027'] is None;z={'project_id':p['project_id'],'unit':p['normalized_unit'],'project_name':p['project_name'],'priority':p['priority'],'timing_evidence':a['execution_window'],'category':'documented_horizon_status_to_verify','explicit_2027_horizon':True,'fresh_notices':p['fresh_status_checks'],'procedure_ids':p['procurement_ids'],'source_url':pending[0]['source_url'],'buyer_examples':p['exact_buyer_examples'],'next_action':p['next_action'],'confirmed_award':False,'confirmed_revenue':None};p['pipeline_2027']=z;v['pipeline_2027']['rows'].append(z)
    pipe=v['pipeline_2027'];pipe['coverage'].update(opportunity_rows=len(pipe['rows']),explicit_horizon_rows=sum(x['explicit_2027_horizon'] for x in pipe['rows']),categories=dict(Counter(x['category'] for x in pipe['rows'])))
    known={x.get('inn') for x in v['contractor_channels']}
    for x in delta['cards']:
        assert inn_valid(x['inn']) and x['inn'] not in known;known.add(x['inn']);v['contractor_channels'].append(x)
    progaz=next(x for x in v['contractor_channels'] if x.get('inn')=='9703150849');progaz['group_contact']=delta['progaz_group_contact'];progaz['note']='Групповой контакт подтвержден официальным сайтом; не индивидуальные контакты трех юрлиц. Точный контрагент основного EPC-договора не установлен.'
    ce=v['contractor_evidence'];ce['role_and_contract_observations']+=delta['edges'];assert all(not x['verified_host_award'] for x in delta['edges']);proc=ce['contractor_procurement_observations'];keys={(x['organizer_inn'],x['external_id']) for x in proc}
    for x in proc:
        if x['external_id'] in delta['scope_rechecks'] and x['organizer_inn']=='0278088368':assert x['project']==delta['scope_rechecks'][x['external_id']]['project'];x['source_scope_recheck']=delta['scope_rechecks'][x['external_id']]
    for x in delta['procurement']+delta['external_competence']:
        key=(x['organizer_inn'],x['external_id']);assert x['organizer_inn'] in known and key not in keys and x['award'] is None and x['contract_amount'] is None and not x['current_opportunity'];keys.add(key);proc.append(x)
    for x in proc:x['scope_class']=scope_class(x)
    c=v['coverage'];c.update(leadership_role_observations=sum(len(u['leadership']) for u in units.values()),exact_TZ_role_observations=c['exact_TZ_role_observations']+len(visual['roles']),exact_TZ_mailboxes=c['exact_TZ_mailboxes']+sum(bool(x.get('business_email')) for x in visual['roles']),contractor_channel_records=len(v['contractor_channels']),contractor_role_contract_evidence_rows=len(ce['role_and_contract_observations']),contractor_procurement_observations=len(proc),contractor_procurement_by_scope=dict(Counter(x['scope_class'] for x in proc)),pipeline_rows=len(pipe['rows']),current_originals_review_pending=len(t['review_pending']),current_originals_visual_reviewed=1);v['schema']='sibur_commercial_report_v15';v['scope_review_v15']=delta['scope_rechecks'];assert len(v['projects'])==100 and sum(len(p['project_procurement_contacts']) for p in v['projects'])==373
    return v


def render_v15(v):
    lines=['','## V15 — проверенные условия участия и разграничение объектов','Все 18 оригиналов проверены, включая трехстраничный скан ПОЛИОМ без OCR.']
    for a in v['tender_deepening']['assessments']:
        lines += ['',f"### {a['procedure_id']}",f"Объем: {a['scope']}",f"Квалификация: {a['qualification']}",f"Оплата: {a['payment']}",f"Действие: {a['decision']}"]
        if a.get('execution_window'):lines.append(a['execution_window'])
        if a.get('execution_start'):lines.append(a['execution_start']+' — '+a['execution_end'])
        for d in a['source_docs']:lines.append(f"- {d['source_url']} (SHA256 {d['sha256']})")
    lines += ['', '## Классификация закупок подрядчиков',str(v['coverage']['contractor_procurement_by_scope']),'Внешние объекты и неразрешенные объекты не относятся к подсчету закупок СИБУРа. Повторные публикации одинакового предмета не означают разные объемы или договоры.','Групповой контакт ПРОГАЗ: '+str(next(x['group_contact'] for x in v['contractor_channels'] if x.get('inn')=='9703150849'))]
    return render_v13(v)+'\n'.join(lines)+'\n'
