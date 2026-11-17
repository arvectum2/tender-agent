"""Apply a reviewed source delta without weakening existing evidence boundaries."""
import collections,copy,hashlib,json
from pathlib import Path
from scripts.research.build_sibur_commercial_report import inn_valid,report

def extend(base,branch,delta):
    v=copy.deepcopy(base);units={x['site_label']:x for x in v['units']};old_ids={x['project_id'] for x in v['projects']};assert len(old_ids)==100
    for x in delta['roles']:
        u=units[x['site_key']];u['leadership'].append(x)
        if 'technical_leadership' in u['gap_flags']:u['gap_flags'].remove('technical_leadership')
    for x in delta['contexts']:
        u=units[x['site_key']];u['documented_context'].append(x)
        if 'documented_project_or_need' in u['gap_flags']:u['gap_flags'].remove('documented_project_or_need')
    # A company profile is not procurement need evidence.
    u=units[delta['profile_only']['site_key']];u['profile_context_only']=delta['profile_only']
    for x in delta['historical_only']:units[x['site_key']].setdefault('historical_roles_not_current',[]).append(x)
    pairs={(x['site_key'],x['procedure_id']):x for u in units.values() for x in u.get('branch_procurement_needs',[])}
    for x in branch['reviewed_site_procedure_pairs']:
        assert x['evidence_grade']=='manually_reviewed_publication_description' and not x['current_order_verified'] and not x['signed_award_verified']
        assert all(o['source_sha256'] and o['source_url'] for o in x['observations']);u=units[x['site_key']]
        k=(x['site_key'],x['procedure_id'])
        if k not in pairs:u.setdefault('branch_procurement_needs',[]).append(x);pairs[k]=x
        if 'documented_project_or_need' in u['gap_flags']:u['gap_flags'].remove('documented_project_or_need')
    for p in v['projects']:
        roles=[x for x in delta['roles'] if x.get('procedure_id') in p['procurement_ids']]
        p['exact_technical_document_roles']+=roles
        p['site_technical_roles']=units[p['normalized_unit']]['leadership']
    for x in delta['contractor_channels']:
        assert inn_valid(x['inn']) and x['inn'] not in {y.get('inn') for y in v['contractor_channels']};v['contractor_channels'].append(x)
    for x in delta['contractor_edges']:
        assert x['verified_host_award'] is False;v['contractor_evidence']['role_and_contract_observations'].append(x)
    active=[u for u in units.values() if u['kind'] not in ('geographic_or_cross_site_label_not_legal_entity','nonindustrial_subsidiary')];industrial=[u for u in active if u['kind'] in ('official_industrial_or_infrastructure_entity','production_branch')]
    v['schema']='sibur_commercial_report_v12' if delta.get('v12_notes') else 'sibur_commercial_report_v11';v['branch_subject_screen']={'candidate_pairs':len(branch['all_candidates']),'reviewed_pairs':len(branch['reviewed_site_procedure_pairs']),'boundary':branch['boundary']};v['external_procurement_watch']=[x for x in delta['contexts'] if x.get('source_kind')=='external_procurement_mirror'];v['coverage'].update(leadership_role_observations=sum(len(u['leadership']) for u in units.values()),branch_archived_need_pairs=len(pairs),branch_units_with_archived_needs=len({k[0] for k in pairs}),exact_TZ_role_observations=v['coverage']['exact_TZ_role_observations']+sum(bool(x.get('procedure_id')) for x in delta['roles']),exact_TZ_mailboxes=v['coverage']['exact_TZ_mailboxes']+len({x['business_email'].lower() for x in delta['roles'] if x.get('procedure_id') and x.get('business_email')}),contractor_channel_records=len(v['contractor_channels']),contractor_role_contract_evidence_rows=len(v['contractor_evidence']['role_and_contract_observations']),active_unit_technical_leadership_gaps=[u['site_label'] for u in active if not u['leadership']],active_unit_documented_need_gaps=[u['site_label'] for u in active if 'documented_project_or_need' in u['gap_flags']],industrial_labels=len(industrial),industrial_with_leadership=sum(bool(u['leadership']) for u in industrial),industrial_with_documented_need=sum('documented_project_or_need' not in u['gap_flags'] for u in industrial),branch_subject_candidates=len(branch['all_candidates']),branch_subject_reviewed_pairs=len(branch['reviewed_site_procedure_pairs']))
    assert {x['project_id'] for x in v['projects']}==old_ids and sum(len(p['project_procurement_contacts']) for p in v['projects'])==373 and len(v['buyer_directory'])==320
    return v

def render(v):
    m=report(v);lines=['','## Дополнение — новые данные о филиалах и оборудовании',f"{v['branch_subject_screen']['candidate_pairs']} пар филиал — процедура отобраны расширенным поиском; {v['branch_subject_screen']['reviewed_pairs']} пар прошли предметную проверку. Совместные процедуры не являются отдельными договорами."]
    for u in v['units']:
        if u.get('profile_context_only'):lines.append('- Профиль, не потребность: '+json.dumps(u['profile_context_only'],ensure_ascii=False))
        for x in u.get('historical_roles_not_current',[]):lines.append('- Историческая роль, не текущий контакт: '+json.dumps(x,ensure_ascii=False))
    lines+=['','## Внешний закупочный поток']+['- '+json.dumps(x,ensure_ascii=False) for x in v['external_procurement_watch']]
    return m+'\n'.join(lines)+'\n'
