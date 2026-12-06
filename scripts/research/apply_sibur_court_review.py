"""Source-qualified contractual facts, procurement scope checks and typed amounts."""
from copy import deepcopy
from collections import Counter
from decimal import Decimal
from scripts.research.build_sibur_commercial_report import inn_valid
from scripts.research.apply_sibur_scope_review import scope_class,render_v15


def apply(base,delta):
    v=deepcopy(base);ce=v['contractor_evidence'];proc=ce['contractor_procurement_observations'];edges=ce['role_and_contract_observations'];by={(x['organizer_inn'],x['external_id']):x for x in proc};assert len(by)==len(proc)
    for z in delta['scope_rechecks']:
        x=by[(z['organizer_inn'],z['external_id'])];assert x['scope_class']==z['scope_class']=='unresolved' and scope_class(x)=='unresolved';x['source_scope_recheck_v16']=z
        if not x.get('deadline'):x['deadline']=z['deadline']
    u=delta['court_upgrade'];matches=[x for x in edges if x.get('source_record',{}).get('case')==u['case']];assert len(matches)==1;edge=matches[0];assert edge['source_url']==u['source_url'] and edge['evidence_grade']=='indexed_judicial_text_pending_full_review';edge['prior_evidence_grade']=edge['evidence_grade'];edge['evidence_grade']=u['evidence_grade'];edge['source_record']['product_family']=u['product_family'];edge['source_record']['market_scope']=u['market_scope'];edge['source_record']['fulltext_review']=u;assert not edge['verified_host_award']
    n=delta['new_edge'];assert not n['verified_host_award'] and n['source_record']['contract_price'] is None and not any(x.get('source_record',{}).get('case')==n['source_record']['case'] for x in edges);edges.append(n)
    known={x.get('inn') for x in v['contractor_channels']}
    for x in delta['cards']:
        assert inn_valid(x['inn']) and x['inn'] not in known;known.add(x['inn']);v['contractor_channels'].append(x)
    for x in delta['new_procurement']:
        key=(x['organizer_inn'],x['external_id']);assert key not in by and x['organizer_inn'] in known and x['award'] is None and x['contract_amount'] is None and not x['current_opportunity'] and scope_class(x)==x['scope_class'];proc.append(x);by[key]=x
    records={x.get('source_record',{}).get('case'):x for x in edges};amounts=[]
    for case,key,kind,scope in [('А50-24548/2025','subcontract_price_rub','agreed_specification_price','electrical_in_window'),('А50-21341/2025','subcontract_price_rub','agreed_specification_price','electrical_historical'),('А57-10811/2026','specification_rub_vat20','agreed_specification_price','adjacent_non_electrical'),('А04-5014/2025','act_amount_rub','judicially_established_work_value','electrical_historical')]:
        x=records[case];r=x['source_record'];amount=Decimal(str(r[key]));assert amount>0;amounts.append({'case':case,'source_url':x['source_url'],'amount_rub':str(amount.quantize(Decimal('0.01'))),'measure':kind,'market_scope':scope,'date':r.get('sub_spec_date') or r.get('supply_date') or r.get('contract_date'),'full_main_contract_price_verified':False,'exact_tender_award_verified':False,'vat': 'included' if r.get('vat_included') or key=='specification_rub_vat20' else 'unspecified'})
    v['typed_financial_evidence_v16']={'rows':amounts,'boundary':'Selected judicial amounts, not an exhaustive market total. Do not sum distinct financial measures or treat a specification or act as whole main-contract price. Historical signed dates before 2024-11-17 kept separately.'};c=v['coverage'];c.update(contractor_channel_records=len(v['contractor_channels']),contractor_role_contract_evidence_rows=len(edges),contractor_procurement_observations=len(proc),contractor_procurement_by_scope=dict(Counter(scope_class(x) for x in proc)),unresolved_scope_rechecked=len(delta['scope_rechecks']),typed_financial_evidence_rows=len(amounts));v['schema']='sibur_commercial_report_v16';assert len(v['projects'])==100 and sum(len(p['project_procurement_contacts']) for p in v['projects'])==373 and not c['new_strict_awards'];return v


def render_v16(v):
    text=render_v15(v);lines=['','## V16 — судебные суммы и уточнение закупочного периметра',v['typed_financial_evidence_v16']['boundary']]
    for x in v['typed_financial_evidence_v16']['rows']:lines.append(f"- {x['case']}: {x['amount_rub']} руб.; {x['measure']}; {x['market_scope']}; {x['date']}; {x['source_url']}")
    for x in v['contractor_evidence']['contractor_procurement_observations']:
        if 'source_scope_recheck_v16' in x:lines.append(f"- {x['external_id']}: "+str(x['source_scope_recheck_v16']))
    lines += ['','Русгазинжиниринг: признаки дела о банкротстве по вторичным реестрам, стадия не проверена; не рекомендовать заключение договора без проверки КАД/ЕФРСБ. Гидроэлектромонтаж: ИНН в судебном тексте обезличен, совпадение юрлица — кандидат. НаладкаПромСервис: прямая рабочая почта/телефон не установлены.']
    return text+'\n'.join(lines)+'\n'
