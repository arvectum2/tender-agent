"""Decision matrix from a verified report. No contact, award or deadline inference."""
from collections import Counter
from datetime import datetime
from copy import deepcopy

SITE_ALIASES={'NKNH':'НКНХ','KOS':'КОС','KSTOVO':'СИБУР-КСТОВО','ZSNH':'ЗСНХ','ЗапСибНефтехим':'ЗСНХ','TNH':'ТНХ','STG_ZSTG':'СТГ / ЗСТГ'}
STRONG={'judicial_contract_reference','judicial_contract_chain','judicial_fulltext_review','judicial_contract_reference_corroborated_portfolio','judicial_contract_and_performed_work','owner_confirmed_completed_supplier_role','owner_confirmed_contractor_role','original_project_document_designer','judicial_indexed_substantive_text','judicial_chain_corroborated_media'}
# Decision gates are recommendations, not verified qualifications of Sionika.
GATES={
'2146194/1':('screen_urgent','Confirm remaining water-title electrical and instrumentation scope, qualified staff and commissioning references; no inference of whole AGHK package.'),
'2146167/1':('partner_gate','Confirm trained/certified engineers and three-year experience; clarify lot form and excluded rows.'),
'2146555/1':('screen_urgent','Confirm analyzer engineering scope and real deadline; evaluate experience and instrument compatibility.'),
'2146107/1':('scope_gate','Distinguish construction from instrumentation/automation; confirm scope and SRO.'),
'2146269/1':('screen_urgent','Confirm motor datasheet, compatibility, lead time, acceptance and manufacturer credentials.'),
'2145706/1':('partner_gate','Own qualified repair base, five-year experience, 20% subcontract limit; no full resale.'),
'2145723/1':('screen_urgent','Confirm 2027 work packages, division of supplies, qualification and labor resources.'),
'2146492/1':('partner_gate','Two indivisible lots, five-year experience, registered ETL, financing; information card 60 days versus draft contract 350-day option with commercial credit; clarify precedence and cash flow.'),
'2143000/1':('scope_gate','Confirm power integration scope and technical/legal buyer boundary; verify shutdown sequence.'),
'2146688/1':('partner_gate','Own qualified staff, max 30% subcontract, shifts and payment/date discrepancies.'),
'2145658/1':('screen_supply','Exact buyer AO Sibgazpolymer, manufacturer/dealer rights, drawing and 6 kV compatibility.'),
'2145491/1':('adjacent_specialist','Compressor service not independent electrical package; verify OEM and lot-specific experience.'),
'2146112/1':('adjacent_specialist','NDT acoustic-emission expertise and duration/qualification conflicts; not a standard automation package.'),
}

def build(v,cutoff):
    now=datetime.fromisoformat(cutoff); assert now.tzinfo is None
    units={u['site_label']:u for u in v['units']}; projects={p['project_id']:p for p in v['projects']}; assert len(projects)==100 and len(units)==59
    pipe={p['project_id']:p for p in v['pipeline_2027']['rows']}; watch=v['current_public_watch']; edges=v['contractor_evidence']['role_and_contract_observations']; direct={k:[] for k in projects}; site={k:[] for k in units}; unresolved=[]
    for idx,e in enumerate(edges):
        label=e['site_or_project']; targets=label if isinstance(label,list) else [label]; mapped=[]
        for t in targets:
            if t in projects:direct[t].append(idx);mapped.append(t)
            elif SITE_ALIASES.get(t,t) in units:site[SITE_ALIASES.get(t,t)].append(idx);mapped.append(SITE_ALIASES.get(t,t))
            else:unresolved.append({'edge_index':idx,'label':t,'reason':'No exact project/site mapping; do not guess.'})
    queue=[]
    for x in watch['rows']:
        i=x['procedure_id'];o=x['observation'];deadline=datetime.fromisoformat(x['deadline_msk']);past=deadline<=now;kind,gate=GATES.get(i,('budget_followup','Clarify technical study; not an awardable contract.') if x['commercial_kind'] in ('budget_estimate','technical_study') else ('screen_supply','Confirm specification, actual buyer, qualifications, commercial terms and actual status.'))
        if past:kind='deadline_elapsed_unverified';gate='Recorded deadline elapsed. Check extension or outcome; no claim of cancellation or award.'
        queue.append(dict(procedure_id=i,site=x['site_as_curated'],priority=x['priority'],kind=x['commercial_kind'],title=o['title'],subject=o['subject'],deadline_msk=x['deadline_msk'],deadline_elapsed=past,decision=kind,gate=gate,contact=x['published_contact'],source_url=o['source_url'],source_sha256=o['source_sha256'],source_row=o['source_row'],observed_at=x['observed_at'],current_srm_verified=False,project_ids=[k for k,p in projects.items() if i in p['procurement_ids']],award=None,price=None))
    q={x['procedure_id']:x for x in queue};rows=[]
    for k,p in projects.items():
        u=units[p['normalized_unit']];ids=set(p['procurement_ids']);qs=[x['procedure_id'] for x in queue if x['procedure_id'] in ids];pl=pipe.get(k);roles=p['exact_technical_document_roles'];assert all(x.get('procedure_id') in ids for x in roles); assessments=[]
        for field in ('tender_assessments','budget_option_assessments','related_electrical_assessments','commissioning_assessments','supplemental_tender_assessments'):
            for a in p.get(field,[]):assessments.append({'procedure_id':a['procedure_id'],'scope':a.get('scope'),'decision':a.get('decision'),'category':a.get('category'),'source_docs':a.get('source_docs',[])})
        rows.append(dict(project_id=k,unit=u['site_label'],title=p['project_name'],priority=p['priority'],legal_identity=u['legal_entity_identity'],legal_attribution_status=p['legal_attribution_status'],stage_as_reported=p['stage_as_reported'],source_date=p['source_date'],source_url=p['source_url'],offer_hypothesis=p['offer_hypothesis'],procurement_ids=p['procurement_ids'],exact_buyer_routes=p['project_procurement_contacts'],technical_roles=roles,site_roles=u['leadership'],function_routes=p['site_or_parent_function_routes'],alternative_route=p['alternative_project_route'],route_kind=p['route_kind'],exact_project_edge_indices=direct[k],site_context_edge_indices=site[u['site_label']],candidate_channels_unverified=p['candidate_contractors_or_channels'],watch_ids=qs,horizon=pl,assessments=assessments,action=p['next_action'],action_boundary='Historical action text may contain stale deadlines. Use dated watch queue and recheck SRM before proceeding.',award=None,price=None))
    return dict(schema='sibur_commercial_matrix_v1',cutoff_msk=cutoff,snapshot_as_of=watch['as_of'],projects=rows,units=v['units'],contractor_cards=v['contractor_channels'],contractor_edges=edges,unmapped_edge_labels=unresolved,watch_queue=queue,additional_2027=v['supplementary_2027_watch'],financial_evidence=v['typed_financial_evidence_v16']['rows'],coverage=dict(projects=len(rows),exact_buyer_routes=sum(len(x['exact_buyer_routes']) for x in rows),exact_buyer_projects=sum(bool(x['exact_buyer_routes']) for x in rows),project_technical_roles=sum(bool(x['technical_roles']) for x in rows),projects_with_exact_edges=sum(bool(x['exact_project_edge_indices']) for x in rows),projects_with_strong_source_edge=sum(any(edges[i]['evidence_grade'] in STRONG for i in x['exact_project_edge_indices']) for x in rows),exact_project_edges=sum(len(x) for x in direct.values()),site_context_edge_refs=sum(len(x) for x in site.values()),unmapped_edge_labels=len(unresolved),queue_rows=len(queue),deadline_elapsed=sum(x['deadline_elapsed'] for x in queue),queue_future_p0=sum(not x['deadline_elapsed'] and x['priority']=='P0' for x in queue),pipeline_explicit_2027=sum(bool(x['explicit_2027_horizon']) for x in pipe.values()),supplementary_rows=len(v['supplementary_2027_watch']),decision_counts=dict(Counter(x['decision'] for x in queue))),boundary='Snapshot dates are not current SRM. Project/site context is not exact tender award; roles are historical observations; no firm order/price/qualification inferred.')


def render(m):
    lines=['# Коммерческая матрица СИБУР V24','',f"Контрольный момент: {m['cutoff_msk']} МСК. Последний снимок: {m['snapshot_as_of']} UTC.",m['boundary'],'','## Приоритетный список процедур']
    for q in m['watch_queue']:
        lines.append(f"- {q['procedure_id']} | {q['site']} | {q['priority']} | {q['deadline_msk']} | {q['decision']} | {q['subject']} | {q['contact']['name_as_published']} {q['contact']['email']} | {q['gate']} | {q['source_url']}")
    lines+=['','## 100 проектных карточек']
    for p in m['projects']:
        lines+=['',f"### {p['project_id']} — {p['title']}",f"{p['unit']} | {p['priority']} | {p['route_kind']}",p['stage_as_reported'],str(p['source_url']),p['offer_hypothesis'],'Юридическая атрибуция: '+str(p['legal_identity'])+'; '+str(p['legal_attribution_status']),'Процедуры: '+', '.join(p['procurement_ids'])]
        if p['horizon']:lines.append('Горизонт: '+p['horizon']['timing_evidence'])
        for r in p['exact_buyer_routes']:
            x=r['latest_project_matched_observation'];lines.append(f"- Закупочный контакт: {r['name_as_published']} | {r['business_email']} | {x['external_id']} | {x['source_url']} | не подтвержденный ЛПР")
        for label,roles in [('Точная роль по ТЗ',p['technical_roles']),('Контакт на уровне площадки',p['site_roles']),('Функциональный маршрут',p['function_routes'])]:
            for x in roles:lines.append(f"- {label}: {x['name']} | {x['role_as_published']} | {x.get('business_email') or 'нет опубликованного адреса'} | {x.get('source_url')} | {x.get('procedure_id','')}")
        if p['alternative_route']:lines.append('Альтернативный маршрут: '+str(p['alternative_route']))
        for label,indices in [('Связь на уровне проекта (не победитель данного лота)',p['exact_project_edge_indices']),('Связь на уровне площадки (не атрибуция проекта)',p['site_context_edge_indices'])]:
            for i in indices:
                x=m['contractor_edges'][i];lines.append(f"- {label}: {x['contractor_as_reported']} | {x['scope_as_reported']} | {x['evidence_grade']} | {x['source_url']}")
        lines.append('Кандидаты/каналы, не установленные исполнители: '+str(p['candidate_channels_unverified']))
        for a in p['assessments']:lines.append(f"- {a['procedure_id']} | {a['scope']} | {a['decision']}")
        lines+=['Следующее действие: '+p['action'],p['action_boundary']]
    lines+=['','## Независимые подконтрактные пакеты и неатрибутированные связи']
    for x in m['unmapped_edge_labels']:
        e=m['contractor_edges'][x['edge_index']];lines.append(f"- {x['label']} | {e['contractor_as_reported']} | {e['scope_as_reported']} | {e['evidence_grade']} | {e['source_url']}")
    lines+=['','## Дополнительные наблюдения 2027 года (не складывать с количеством проектов)']
    for x in m['additional_2027']:lines.append(str(x))
    lines+=['','## Верифицированные уточнения V24',str(m.get('styrene_terms')),str(m.get('energy_strategy')),'','## Финансовые свидетельства (не сумма рынка)']
    for x in m['financial_evidence']:lines.append(str(x))
    return '\n'.join(lines)+'\n'
