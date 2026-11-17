"""Append reviewed evidence without promoting mirrors, hypotheses or measures into wins."""
from copy import deepcopy
from collections import Counter
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit
from scripts.research.build_sibur_commercial_report import inn_valid
from scripts.research.apply_sibur_scope_review import scope_class
from scripts.research.apply_sibur_court_review import render_v16

MEASURES={'approximate_contract_price','judicially_established_accepted_work_value','aggregator_reported_contract_price','agreed_specification_price','judicially_established_work_value'}

def source(url):
    return isinstance(url,str) and urlsplit(url).scheme=='https' and bool(urlsplit(url).netloc)

def apply(base,delta):
    assert delta['schema']=='sibur_commercial_evidence_delta_v1' and delta['release'].startswith('v') and delta['release'][1:].isdigit()
    v=deepcopy(base);ce=v['contractor_evidence'];cards=v['contractor_channels'];edges=ce['role_and_contract_observations'];proc=ce['contractor_procurement_observations'];known={x.get('inn') for x in cards};keys={(x['organizer_inn'],x['external_id']) for x in proc};assert len(keys)==len(proc)
    for x in delta['cards']:
        assert inn_valid(x['inn']) and x['inn'] not in known and source(x['source_url']);known.add(x['inn']);cards.append(deepcopy(x))
    for x in delta['edges']:
        assert x['verified_host_award'] is False and source(x['source_url']) and x['evidence_grade'] and x['scope_as_reported'];assert not any(all(y.get(k)==x.get(k) for k in ('site_or_project','contractor_as_reported','scope_as_reported','source_url')) for y in edges);edges.append(deepcopy(x))
    for x in delta['procurement']:
        key=(x['organizer_inn'],x['external_id']);assert key not in keys and x['organizer_inn'] in known and source(x['source_url']) and x['award'] is None and x['contract_amount'] is None and x['current_opportunity'] is False and scope_class(x)==x['scope_class'];keys.add(key);proc.append(deepcopy(x))
    for x in delta['source_rechecks']:
        card=next(c for c in cards if c.get('inn')==x['inn']);assert source(x['source_url']);card.setdefault('evidence_rechecks',[]).append(deepcopy(x))
    financial=v['typed_financial_evidence_v16']['rows'];financial_keys={(x['case'],x['measure'],x['source_url']) for x in financial};assert len(financial_keys)==len(financial)
    evidence={(x.get('source_record',{}).get('case'),x['source_url']) for x in delta['edges']} | {(x['external_id'],x['source_url']) for x in delta['procurement']}
    for x in delta['financial']:
        key=(x['case'],x['measure'],x['source_url']);assert key not in financial_keys and x['measure'] in MEASURES and (x['case'],x['source_url']) in evidence and not x['full_main_contract_price_verified'] and not x['exact_tender_award_verified'];a=Decimal(x['amount_rub']);assert a.is_finite() and a>0
        if x['measure']=='aggregator_reported_contract_price':assert x['market_scope'].endswith('_secondary_only');assert any(p['external_id']==x['case'] and p['price_basis']=='aggregator_reported_contract_price' and Decimal(p['price_reported_rub'])==a for p in delta['procurement'])
        financial_keys.add(key);financial.append(deepcopy(x))
    c=v['coverage'];c.update(contractor_channel_records=len(cards),contractor_role_contract_evidence_rows=len(edges),contractor_procurement_observations=len(proc),contractor_procurement_by_scope=dict(Counter(scope_class(x) for x in proc)),typed_financial_evidence_rows=len(financial));assert not c['new_strict_awards'];assert len(v['projects'])==100 and sum(len(p['project_procurement_contacts']) for p in v['projects'])==373
    v['schema']='sibur_commercial_report_'+delta['release'];v.setdefault('commercial_evidence_deltas',[]).append({'release':delta['release'],'notes':delta['notes'],'cards':len(delta['cards']),'edges':len(delta['edges']),'procurement':len(delta['procurement']),'financial':len(delta['financial'])});return v

def render(v):
    m=render_v16(v);lines=['','## Дополнение '+v['commercial_evidence_deltas'][-1]['release'].upper(),'Дополнительные финансовые данные сохраняются по типам; не являются суммой рынка.']
    for x in v['commercial_evidence_deltas'][-1]['notes']:lines.append('- '+x)
    return m+'\n'.join(lines)+'\n'
