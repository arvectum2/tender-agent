"""Separate documented work horizons, dated notices, budgets and hypotheses."""
import re,collections

def horizon(stage):
    if '2027' in stage:return True
    # Explicit ranges such as 2026–2029, not arbitrary mention of future year.
    return any(int(a)<=2027<=int(b) for a,b in re.findall(r'(20\d{2})\s*[–—-]\s*(20\d{2})',stage))

def build(projects,plan,checks):
    dates={x['procedure']:x for x in checks};rows=[]
    for p in projects:
        stage=p.get('stage_as_reported') or '';ids=p['procurement_ids'];fresh=[dates[i] for i in ids if i in dates]
        if not horizon(stage) and not fresh:continue
        category='budget_or_option_followup' if re.search('бюджет|опцион|техпроработ',stage,re.I) else 'documented_horizon_status_to_verify' if horizon(stage) else 'near_term_notice_no_2027_scope_proof'
        rows.append({'project_id':p['project_id'],'unit':p['normalized_unit'],'project_name':p['project_name'],'priority':p['priority'],'timing_evidence':stage,'category':category,'explicit_2027_horizon':horizon(stage),'fresh_notices':fresh,'procedure_ids':ids,'source_url':p.get('source_url'),'buyer_examples':p['exact_buyer_examples'],'next_action':p['next_action'],'confirmed_award':False,'confirmed_revenue':None})
    rows.sort(key=lambda x:(x['priority']!='P0',not bool(x['fresh_notices']),x['unit'],x['project_id']))
    q4=[x for x in plan['plan_rows'] if x.get('scope')=='direct_category_review' and x.get('quarter_raw')=='4 кв. 2026 г.'];return {'schema':'sibur_2027_pipeline_v1','boundary':'Curated opportunity queue, not official 2027 plan, current order confirmation or revenue forecast. Dated mirrors must be checked in SRM. 2026 Q4 rows maintained separately; UPS separately qualified.','rows':rows,'q4_2026_plan_watch':q4,'coverage':{'opportunity_rows':len(rows),'explicit_horizon_rows':sum(x['explicit_2027_horizon'] for x in rows),'categories':dict(collections.Counter(x['category'] for x in rows)),'q4_direct_plan_rows':len(q4),'q4_ups_flagged':sum(bool(x.get('ups_signal')) for x in q4)}}
