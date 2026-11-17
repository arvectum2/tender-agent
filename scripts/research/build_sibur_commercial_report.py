"""Build decision-ready, source-bound commercial report; preserve unknowns and provenance."""
import collections,copy,hashlib,json,re
from pathlib import Path

INPUTS={'map':'sibur-commercial-action-map-v8.json','detail':'sibur-enterprise-sales-map-working-v6.json','pipeline':'sibur-2027-pipeline-v1.json','buyers':'sibur-public-buyer-directory-v2.json','function':'sibur-official-function-contacts-v1.json','roles':'sibur-technical-role-verified-delta-v10.json','channels':'sibur-contractor-channel-delta-v10.json','outcomes':'sibur-member-outcome-review-v10.json'}

def inn_valid(v):
    return isinstance(v,str) and len(v)==10 and v.isdigit() and sum(int(x)*w for x,w in zip(v,[2,4,10,3,5,9,4,6,8]))%11%10==int(v[-1])

def build(inputs,source_hashes):
    n=copy.deepcopy(inputs['map']);detail=inputs['detail'];pipeline=inputs['pipeline'];directory=inputs['buyers'];units={u['site_label']:u for u in n['units']};cards={p['project_id']:p for p in detail['projects']};assert len(units)==59 and len(cards)==100
    kr=units['КР-НКНХ'];kr['kind']='nonindustrial_subsidiary';kr['legal_entity_identity']={'legal_name':'ООО Корабельная роща — Нижнекамскнефтехим','inn':'1651074283','source_url':'https://www.tbank.ru/business/contractor/legal/1151651001072/','additional_source':'https://check.tochka.com/company/1151651001072/','note':'Дочерняя организация НКНХ, непрофильная санаторно-оздоровительная деятельность; исключена из активного промышленного портфеля.'};kr['leadership'].append({'name':'Аделя Сагдеева','role_as_published':'Генеральный директор','source_url':'https://www.rusprofile.ru/id/7648097','source_date':'2026-11-12 registry snapshot','current_appointment_guaranteed':False});assert not kr['normalized_project_ids'];kr['gap_flags']=[];kr['scope_exclusion_reason']='Непрофильная деятельность, нет установленной промышленной потребности.'
    for x in inputs['roles']['rows']:
        units[x['site_key']]['leadership'].append(x)
        if 'technical_leadership' in units[x['site_key']]['gap_flags']:units[x['site_key']]['gap_flags'].remove('technical_leadership')
    units['ПОЛИЭФ']['role_conflict']='Два публичных упоминания главного инженера: Павел Романенко и Андрей Ильин. Хронология не установлена; оба помечены как исторические/неподтвержденные назначения.'
    role_by_id=collections.defaultdict(list)
    for x in inputs['roles']['rows']:
        if x['procedure_id']:role_by_id[x['procedure_id']].append(x)
    fresh={x['procedure']:x for x in pipeline['fresh_notice_observations']};prospects={x['project_id']:x for x in pipeline['rows']}
    old_contacts=0
    for p in n['projects']:
        c=cards[p['project_id']];p['full_project_source_record']=c['project'];p['full_action_source_record']=c.get('commercial_action');p['project_procurement_contacts']=c['procurement_contacts'];old_contacts+=len(c['procurement_contacts']);p['exact_technical_document_roles']=[r for i in p['procurement_ids'] for r in role_by_id[i]];p['site_technical_roles']=units[p['normalized_unit']]['leadership'];p['fresh_status_checks']=[fresh[i] for i in p['procurement_ids'] if i in fresh];p['pipeline_2027']=prospects.get(p['project_id']);p['deadline_boundary']='Последняя датированная проверка при наличии; исторические указания в ТЗ и рекомендациях не являются текущим сроком. Проверить SRM.'
        for buyer in p['project_procurement_contacts']:
            obs=buyer['latest_project_matched_observation'];assert obs['external_id'] in p['procurement_ids'] and re.fullmatch('[a-f0-9]{64}',obs['source_sha256']) and obs['source_url']
        assert all(x['procedure_id'] in p['procurement_ids'] for x in p['exact_technical_document_roles'])
    channels=detail['contractor_contact_channels']+inputs['channels']['rows'];assert len(channels)==15
    for x in channels:
        if x.get('inn') and not inn_valid(x['inn']):x['identity_review_required']='ИНН не проходит контрольную сумму; не использовать для автоматического объединения.'
    for u in units.values():
        identity=u['legal_entity_identity']
        if identity and not inn_valid(identity['inn']):u['gap_flags'].append('invalid_inn_checksum')
    edges=detail['consolidated_contractor_evidence'];outcomes=inputs['outcomes'];assert len(outcomes['rows'])==37 and not any(x['verified_award_for_hosting_procedure'] for x in outcomes['rows']);assert len(n['projects'])==100 and old_contacts==373
    active=[u for u in units.values() if u['kind'] not in ('geographic_or_cross_site_label_not_legal_entity','nonindustrial_subsidiary')]
    n['schema']='sibur_commercial_report_v10';n['source_artifacts']=source_hashes;n['contractor_channels']=channels;n['contractor_evidence']=edges;n['buyer_directory']=directory['directory'];n['buyer_directory_scope']={k:v for k,v in directory.items() if k not in ('directory','observations')};n['official_function_contacts']=inputs['function']['rows'];n['pipeline_2027']=pipeline;n['outcome_review']=outcomes;n['remaining_project_contact_gaps']=detail['remaining_project_contact_gaps'];n['coverage'].update(unit_kinds=dict(collections.Counter(u['kind'] for u in units.values())),legal_identity_rows=sum(bool(u['legal_entity_identity']) for u in units.values()),leadership_role_observations=sum(len(u['leadership']) for u in units.values()),exact_TZ_role_observations=len(inputs['roles']['rows'])-sum(not x['procedure_id'] for x in inputs['roles']['rows']),exact_TZ_mailboxes=len({x['business_email'].lower() for x in inputs['roles']['rows'] if x['business_email']}),official_function_rows=len(n['official_function_contacts']),buyer_directory_rows=len(n['buyer_directory']),project_buyer_associations=old_contacts,contractor_channel_records=len(channels),contractor_role_contract_evidence_rows=len(edges['role_and_contract_observations']),contractor_procurement_observations=len(edges['contractor_procurement_observations']),pipeline_rows=len(pipeline['rows']),reviewed_new_marker_files=len(outcomes['rows']),new_strict_awards=0,active_non_geographic_unit_labels=len(active),actual_unit_route_gaps=[u['site_label'] for u in active if not u['business_route_available']],active_unit_route_gaps=[u['site_label'] for u in active if not u['business_route_available']],active_unit_technical_leadership_gaps=[u['site_label'] for u in active if not u['leadership']],active_unit_documented_need_gaps=[u['site_label'] for u in active if 'documented_project_or_need' in u['gap_flags']]);return n


def load(folder):
    inputs={};hashes={}
    for k,n in INPUTS.items():
        raw=(folder/n).read_bytes();inputs[k]=json.loads(raw);hashes[n]=hashlib.sha256(raw).hexdigest()
    return build(inputs,hashes)


def report(v):
    def val(x):return str(x) if x not in (None,'',[]) else 'не установлено'
    def role(x):return f"{x['name']} — {x['role_as_published']}; {val(x.get('business_email'))}; источник: {val(x.get('source_url'))}; дата: {val(x.get('source_date',x.get('document_date_indication')))}."
    c=v['coverage'];groups=collections.defaultdict(list)
    for p in v['projects']:groups[p['normalized_unit']].append(p)
    lines=['# Коммерческая карта группы СИБУР — для Сионики','Срез: 17 ноября 2026 года. Российский закупочный периметр.','','## Резюме и пределы достоверности',f"В реестре {c['projects']} проектов, в том числе {c['p0_projects']} P0; {c['projects_with_exact_buyer']} имеют точный опубликованный закупочный контакт. {c['project_buyer_associations']} связей проект — закупщик; {c['buyer_directory_rows']} архивных корпоративных контактов. {c['leadership_role_observations']} наблюдений должностей (не уникальные лица); {c['official_function_rows']} официальных функциональных записей. {c['contractor_channel_records']} карточек коммерческих каналов подрядчиков; {c['contractor_role_contract_evidence_rows']} доказательных наблюдений и {c['contractor_procurement_observations']} закупочных наблюдений.",'Целевые направления: электроснабжение, приводы, РЗА, КРУ, АСУ ТП, АСУЭ, КИПиА, проектирование, ПНР и ТОиР. ИБП выделяются отдельно. Контрактные цены, бюджетные оценки, задолженности и CAPEX не суммируются. Даты и полномочия исторических контактов требуют подтверждения.','','## Неотложные процедуры — проверить в SAP SRM']
    for x in sorted(v['pipeline_2027']['fresh_notice_observations'],key=lambda x:x['deadline_msk']):lines.append(f"- {x['procedure']} — {x['deadline_msk']} МСК; {x['contact']}, {x['email']}; {x['source_url']}. Статус по опубликованному источнику, не авторизованному SRM.")
    lines+=['','## Портфель 2027 — не утвержденный план закупок']
    for x in v['pipeline_2027']['rows']:lines.append(f"- {x['priority']} | {x['unit']} | {x['project_name']}: {x['timing_evidence']}; {x['category']}; {x['next_action']}")
    lines+=['','## Карта предприятий, филиалов и проектных потребностей']
    kinds=['official_industrial_or_infrastructure_entity','production_branch','corporate_service_or_function','plan_or_organizer_pending_legal_resolution','nonindustrial_subsidiary','documented_legal_procurement_entity_perimeter_unverified','geographic_or_cross_site_label_not_legal_entity'];labels=['Промышленные и инфраструктурные предприятия','Производственные филиалы','Корпоративные функции','Организаторы с неразрешенной юридической атрибуцией','Непрофильная дочерняя организация','Документированные юридические покупатели вне подтвержденного периметра владения','Территориальные и межплощадочные обозначения']
    for kind,label in zip(kinds,labels):
        lines+=['',f'### {label}']
        for u in sorted((x for x in v['units'] if x['kind']==kind),key=lambda x:(-sum(p['priority']=='P0' for p in groups[x['site_label']]),x['site_label'])):
            name=u['site_label'];lines+=['',f'#### {name}'];identity=u.get('legal_entity_identity')
            if identity:lines.append(f"Юрлицо: {identity['legal_name']}, ИНН {identity['inn']}; {identity['source_url']}. {identity.get('note','')}")
            if u.get('parent'):lines.append(f"Головная организация: {u['parent']}; {', '.join(u['source_urls'])}")
            if u.get('scope_exclusion_reason'):lines.append(u['scope_exclusion_reason'])
            if u.get('role_conflict'):lines.append('Конфликт: '+str(u['role_conflict']))
            if u.get('general_route'):lines.append('Общий рабочий канал: '+json.dumps(u['general_route'],ensure_ascii=False))
            for x in u['leadership']:lines.append('- '+role(x))
            for x in u['functional_contacts']+u['parent_function_contacts']:lines.append('- МТО/корпоративная функция: '+role(x))
            for x in u.get('documented_context',[]):lines.append('- Технический контекст: '+json.dumps(x,ensure_ascii=False))
            for x in u.get('branch_procurement_needs',[]):lines.append(f"- Архивная потребность {x['procedure_id']}: {x['observations'][0]['title']}; {x['observations'][0]['source_url']}; не текущий заказ.")
            for p in groups[name]:
                lines+=['',f"##### {p['priority']} — {p['project_name']} ({p['project_id']})",f"Стадия: {val(p['stage_as_reported'])}; источник: {val(p.get('source_url'))}; дата: {val(p.get('source_date'))}.",f"Коммерческое предложение (гипотеза): {val(p['offer_hypothesis'])}.",f"Кандидаты и каналы: {val(p['candidate_contractors_or_channels'])}.",f"Процедуры: {', '.join(p['procurement_ids']) or 'точные идентификаторы не установлены'}.",f"Следующее действие: {p['next_action']}",p['deadline_boundary']]
                for x in p['fresh_status_checks']:lines.append(f"- Датированная проверка {x['procedure']}: {x['deadline_msk']} МСК; {x['source_url']}.")
                for x in p['exact_technical_document_roles']:lines.append(f"- Технический документ {x['procedure_id']}: "+role(x))
                for x in p['project_procurement_contacts']:
                    q=x['latest_project_matched_observation'];lines.append(f"- Закупщик: {x['name_as_published']}, {x['business_email']}; {q['external_id']}, {q['published']}, {q['source_url']}.")
                if not p['project_procurement_contacts']:lines.append('Точный опубликованный контакт отсутствует; маршрут: '+str(p.get('alternative_project_route') or p['route_kind']))
            if u['gap_flags']:lines.append('Пробелы: '+', '.join(u['gap_flags']))
    lines+=['','## Подрядчики: контактные карточки и закупочные каналы']
    for x in v['contractor_channels']:
        lines+=['',f"### {x['company']}",f"ИНН: {val(x.get('inn'))}; роль: {val(x.get('role'))}; источник: {x['source_url']}."]
        for k in ('general_email','office_phone','supplier_registration','procurement_channel','note','identity_review_required'):
            if x.get(k):lines.append(f"- {k}: {x[k]}")
        for contact in x.get('named_contacts',[]):lines.append('- '+json.dumps(contact,ensure_ascii=False))
        if x.get('channels'):lines.append('Каналы: '+json.dumps(x['channels'],ensure_ascii=False))
    lines+=['','## Подрядные связи: доказательства и договорные ссылки','Суммы сохраняются с исходной семантикой (долг, аванс, цена спецификации и т.п.). Не являются оценкой рынка.']
    for x in v['contractor_evidence']['role_and_contract_observations']:lines.append('- '+json.dumps(x,ensure_ascii=False))
    lines+=['','## Закупки подрядчиков (самостоятельные публикации)']+['- '+json.dumps(x,ensure_ascii=False) for x in v['contractor_evidence']['contractor_procurement_observations']]
    lines+=['','## Архивный справочник закупщиков (не актуальный штатный список)']
    for x in v['buyer_directory']:lines.append(f"- {x['name_as_published']}, {x['email']}; орг.: {', '.join(x['organizers'])}; последняя публикация {x['latest_publication']}; процедур {len(x['procedure_ids'])}; {x['latest_source']['source_url']}.")
    lines+=['','## Официальные функциональные контакты']+['- '+role(x) for x in v['official_function_contacts']]
    lines+=['','## Проверка договорных признаков']+[f"- {x['member_sha256']}: {x['classification']}; {x['review_reason']}" for x in v['outcome_review']['rows']]
    lines+=['','## Ограничения и незакрытые пробелы',json.dumps({k:c[k] for k in ('active_unit_route_gaps','active_unit_technical_leadership_gaps','active_unit_documented_need_gaps','new_strict_awards')},ensure_ascii=False),'Недатированные/устаревшие источники не доказывают действующих назначений. Юридические лица и филиалы не складывать с географическими метками. Официальная программа 2027 года на момент проверки не обнаружена. Полнота реестра относится к исследованному массиву, а не ко всем непубличным контрактам. Полные записи проектов и SHA входных артефактов доступны в JSON.']
    return '\n'.join(lines)+'\n'
