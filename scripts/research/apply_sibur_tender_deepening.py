"""Merge reviewed current source originals and supplier channels without inventing awards."""
from copy import deepcopy
from scripts.research.build_sibur_commercial_report import inn_valid
from scripts.research.apply_sibur_disclosure_delta import render_v13


def apply(base,tech,contractors):
    v=deepcopy(base);units={u['site_label']:u for u in v['units']};ids={p['project_id'] for p in v['projects']};watch={x['procedure_id']:x['observation'] for x in v['current_public_watch']['rows']};sources={}
    for x in tech['source_receipts']:
        i=x['procedure_id'];o=watch[i];assert x['status']=='captured' and x['source_url'] in o['documentation_urls'] and x['source_sha256']==o['source_sha256'] and x['source_row']==o['source_row'];sources[(i,x['sha256'],x['source_url'])]=x
    assert len(sources)==len(tech['source_receipts'])
    def exact(x,h):return (x['procedure_id'],x[h],x['source_url']) in sources
    for x in tech['roles']:
        assert not x['current_appointment_guaranteed'] and x['source_url'];u=units[x['site_key']];assert not any(z['name']==x['name'] and z.get('source_url')==x['source_url'] for z in u['leadership']);u['leadership'].append(x)
        if x.get('procedure_id'):assert exact(x,'source_sha256');assert any(x['procedure_id'] in p['procurement_ids'] for p in v['projects'])
    for x in tech['assessments']:
        assert x['award_verified'] is False and x['contract_price'] is None and x['source_docs'];assert all(d['procedure_id']==x['procedure_id'] and exact(d,'sha256') for d in x['source_docs']);assert x['procedure_id'] in watch
    for p in v['projects']:
        p['site_technical_roles']=units[p['normalized_unit']]['leadership'];p['exact_technical_document_roles']+=[x for x in tech['roles'] if x.get('procedure_id') in p['procurement_ids']];p['tender_assessments']=[x for x in tech['assessments'] if x['procedure_id'] in p['procurement_ids']]
    known={x.get('inn') for x in v['contractor_channels']}
    for x in contractors['contractor_channels']:
        assert inn_valid(x['inn']) and x['inn'] not in known;known.add(x['inn']);v['contractor_channels'].append(x)
    ce=v['contractor_evidence'];edges=ce['role_and_contract_observations']
    for x in contractors['contractor_edges']:
        assert x['verified_host_award'] is False and x['source_url'];assert not any(z['contractor_as_reported']==x['contractor_as_reported'] and z['source_url']==x['source_url'] and z['scope_as_reported']==x['scope_as_reported'] for z in edges);edges.append(x)
    proc=ce['contractor_procurement_observations'];keys={(x['organizer_inn'],x['external_id']) for x in proc}
    for x in contractors['contractor_procurement']:
        k=(x['organizer_inn'],x['external_id']);assert k not in keys and x['organizer_inn'] in known and x['award'] is None and x['contract_amount'] is None and not x['current_opportunity'];proc.append(x);keys.add(k)
    ce['contractor_procurement_entities']+=contractors['contractor_procurement_entities'];c=v['coverage'];c.update(leadership_role_observations=sum(len(u['leadership']) for u in units.values()),exact_TZ_role_observations=c['exact_TZ_role_observations']+sum(bool(x.get('procedure_id')) for x in tech['roles']),exact_TZ_mailboxes=c['exact_TZ_mailboxes']+len({x['business_email'].lower() for x in tech['roles'] if x.get('procedure_id') and x.get('business_email')}),contractor_channel_records=len(v['contractor_channels']),contractor_role_contract_evidence_rows=len(edges),contractor_procurement_observations=len(proc),tender_assessment_rows=len(tech['assessments']),current_originals_captured=len(sources),current_originals_review_pending=len(tech['review_pending']));v['tender_deepening']=tech;v['schema']='sibur_commercial_report_v14';assert {p['project_id'] for p in v['projects']}==ids and len(ids)==100 and sum(len(p['project_procurement_contacts']) for p in v['projects'])==373
    return v


def render_v14(v):
    m=render_v13(v);lines=['','## V14 — проверка условий участия','18 оригиналов; один скан без пригодного текстового слоя ожидает визуальной проверки. Цены и победители не установлены.']
    for x in v['tender_deepening']['assessments']:
        lines += ['',f"### {x['procedure_id']}",f"Объем: {x['scope']}",f"Квалификация: {x['qualification']}",f"Оплата: {x['payment']}",f"Рекомендуемое действие: {x['decision']}"]
        if x.get('execution_start'):lines.append(f"Срок: {x['execution_start']} — {x['execution_end']}")
        for d in x['source_docs']:lines.append(f"- {d['source_url']} (SHA-256 {d['sha256']})")
    return m+'\n'.join(lines)+'\n'
