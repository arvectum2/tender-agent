"""Source-qualified perimeter and action map, without geographic entity inference."""
import argparse,collections,hashlib,json,os
from pathlib import Path
from scripts.research.capture_sibur_archive import atomic
GEO='https://www.sibur.ru/ru/about/geo/'
GROUP='https://www.sibur.ru/ru/about/'
WAREHOUSE='https://sibur.ru/ru/procurement/to_suppliers/addresses/'
STG={'Белозерный ГПЗ','Вынгапуровский ГПЗ','Губкинский ГПЗ','Муравленковский ГПЗ','Южно-Балыкский ГПЗ','Нижневартовский ГПЗ','Няганьгазпереработка'}
INDUSTRIAL={'АГХК','БИАКСПЛЕН','ВСК','ЗСНХ','ЗСТГ','КЗСК','КОС','НКНХ','НПП Нефтехимия','ПОЛИОМ','ПОЛИЭФ','ПЭТФ','РВЛ','СИБУР-КСТОВО','СНХ','СТГ','СХП','ТНХ','Южно-Приобский ГПЗ','СИБУР Энерго','УК Портэнерго','Нефтехимическая транспортная компания'}
FUNCTION={'SIBUR INTERNATIONAL','С-Юг','СИБУР','СИБУР Диджитал','Центр закупок РТ'}
SEPARATE={'КР-НКНХ','Новые ресурсы','ПОЛИЛАБ','СИБУР ЦПТ','СИБУР-Инновации','УЭТП-НКНХ'}
PROJECT_TO_UNIT={'KOS_RND':'СИБУР-Инновации','KHIMPROM_APC_DOCUMENTATION':'СХП','NPP_RK601_CONTROL':'НПП Нефтехимия','NPP_WEG_MOTOR_SERVICE':'НПП Нефтехимия','NPP_VIBRATION_MOISTURE_INSTRUMENTS':'НПП Нефтехимия','CPT_SUPCON_COMMISSIONING':'СИБУР ЦПТ','BIAXPLEN_MOTOR_DRIVE_SUPPLY':'БИАКСПЛЕН','NKNH_UNSPECIFIED_URGENT_MOTOR':'НКНХ','NKNH_OPO_CONTROL_NORMS':'НКНХ','NKNH_SOIB_CABINET_8101':'НКНХ','INNOVATION_MIXED_COMMISSIONING_SERVICE':'СИБУР-Инновации','POLIOM_HYDROGEN_POWER_INTEGRATION':'ПОЛИОМ','STG_NYAGAN_LPG_TRANSFER':'Няганьгазпереработка','STG_NYAGAN_DISTRIBUTION_CONTROL':'Няганьгазпереработка','STG_NYAGAN_ODORIZATION_CONTROL':'Няганьгазпереработка','STG_NYAGAN_CABLE_10KV':'СТГ','STG_PIPELINE_CATHODIC_PROTECTION':'ЗСТГ'}
def make(v,extra):
    sites={s['site_label']:s for s in v['sites']};assert len(sites)==len(v['sites']);units={};ident={x['site_key']:x for x in extra['identities']};roles=collections.defaultdict(list)
    for x in extra['roles']:roles[x['site_key']].append(x)
    for k,s in sites.items():
        row={'site_label':k,'parent':None,'legal_entity_identity':ident.get(k,s.get('legal_entity_identity')),'source_urls':[],'normalized_project_ids':[],'leadership':s['technical_and_executive_leadership']+roles[k],'functional_contacts':s['functional_contacts'],'general_route':extra['general_routes'].get(k),'documented_context':s['additional_owner_reported_needs']}
        if k in STG:row.update(kind='production_branch',parent='СТГ',source_urls=[WAREHOUSE,GEO])
        elif k.startswith('БИАКСПЛЕН — '):row.update(kind='production_branch',parent='БИАКСПЛЕН',source_urls=[WAREHOUSE,'https://www.sibur.ru/biaxplen/ru/contacts/'])
        elif k in INDUSTRIAL:row.update(kind='official_industrial_or_infrastructure_entity',source_urls=[GROUP,GEO])
        elif k in FUNCTION:row.update(kind='corporate_service_or_function',source_urls=[GROUP] if k!='Центр закупок РТ' else ['https://www.sibur.ru/upload/documents/2026/contacts_FOP_03-26.pdf'])
        elif k in SEPARATE:row.update(kind='plan_or_organizer_pending_legal_resolution')
        else:row.update(kind='geographic_or_cross_site_label_not_legal_entity')
        units[k]=row
    actions=[];fresh={x['procedure']:x for x in v['fresh_procurement_status_checks']};routes={x['project_id']:x for x in v['alternative_routes_for_unresolved_p0']}
    for card in v['projects']:
        p=card['project'];a=card.get('commercial_action') or {};pid=card['project_id'];k=PROJECT_TO_UNIT.get(pid,card['site_key']);own=units[k];own['normalized_project_ids'].append(pid);ids=sorted(set(p.get('archive_publication_ids',[])+a.get('archive_ids',[])));checks=[fresh[i] for i in ids if i in fresh];parent=units.get(own['parent'],{});func=own['functional_contacts'] or parent.get('functional_contacts',[])
        contacts=sorted(card['procurement_contacts'],key=lambda x:x['latest_project_matched_observation']['published'],reverse=True)
        route_kind='exact_published_buyer' if contacts else 'alternative_project_route' if pid in routes else 'site_or_parent_function' if func else 'general_corporate_channel_only'
        actions.append({'project_id':pid,'project_name':p['name'],'original_site_label':card['site_key'],'normalized_unit':k,'legal_attribution_status':'curated_scope_not_identified_contract_counterparty','priority':p['priority_recommendation'],'stage_as_reported':p.get('stage_as_reported'),'source_date':p.get('source_date'),'source_url':p.get('source_url'),'offer_hypothesis':a.get('offer',p.get('proposed_offer_not_confirmed_order')),'procurement_ids':ids,'exact_buyer_count':len(contacts),'exact_buyer_examples':contacts[:3],'route_kind':route_kind,'site_technical_roles':own['leadership'],'site_or_parent_function_routes':func,'alternative_project_route':routes.get(pid),'candidate_contractors_or_channels':a.get('channels',p.get('candidate_channels',[])),'next_action':a.get('next_action_recommendation') or 'Уточнить статус и документацию; не считать гипотезу заказом.','fresh_status_checks':checks,'verified_award':p.get('verified_award'),'verified_market_value':p.get('verified_market_value')})
    for row in units.values():
        parent=units.get(row['parent'],{});row['parent_function_contacts']=parent.get('functional_contacts',[]) if row['parent'] else [];row['business_route_available']=bool(row['functional_contacts'] or row['parent_function_contacts'] or row['general_route'] or any(a['exact_buyer_count'] for a in actions if a['normalized_unit']==row['site_label']));row['gap_flags']=[name for name,good in [('legal_identity',row['legal_entity_identity'] or row['parent']),('technical_leadership',row['leadership']),('documented_project_or_need',row['normalized_project_ids'] or row['documented_context']),('business_route',row['business_route_available'])] if not good]
    actions.sort(key=lambda a:({'P0':0,'P1':1,'P2':2}.get(a['priority'],9),not bool(a['fresh_status_checks']),a['normalized_unit'],a['project_id']))
    assert len(actions)==len({x['project_id'] for x in actions})==100
    assert sum(len(x['normalized_project_ids']) for x in units.values())==100
    return {'schema':'sibur_commercial_action_map_v7','as_of':'2026-11-17','boundary':'Site labels are not a legal census. Attribution is curated project scope, not contract counterparty. Historical contacts do not prove current authority. Offers are hypotheses unless supported by exact procurement.','units':list(units.values()),'projects':actions,'additional_perimeter':extra['additional_perimeter'],'coverage':{'unit_labels':len(units),'unit_kinds':dict(collections.Counter(x['kind'] for x in units.values())),'legal_identity_rows':sum(bool(x['legal_entity_identity']) for x in units.values()),'branch_parent_links':sum(bool(x['parent']) for x in units.values()),'leadership_role_observations':sum(len(x['leadership']) for x in units.values()),'units_with_business_route':sum(x['business_route_available'] for x in units.values()),'projects':len(actions),'projects_by_route':dict(collections.Counter(x['route_kind'] for x in actions)),'projects_with_exact_buyer':sum(bool(x['exact_buyer_count']) for x in actions),'p0_projects':sum(x['priority']=='P0' for x in actions)}}

def main():
    p=argparse.ArgumentParser();p.add_argument('--base',type=Path,required=True);p.add_argument('--extra',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();os.umask(0o077)
    if a.output.exists():raise ValueError('immutable output exists')
    result=make(json.loads(a.base.read_text()),json.loads(a.extra.read_text()));result['source_artifacts']={x.name:hashlib.sha256(x.read_bytes()).hexdigest() for x in (a.base,a.extra)};atomic(a.output,result);print(result['coverage'],flush=True)
if __name__=='__main__':main()
