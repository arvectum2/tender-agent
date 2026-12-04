from scripts.research.build_sibur_2027_pipeline import horizon,build

def test_horizon_and_budget_boundary():
    assert horizon('2026–2029') and horizon('01.02–30.04.2027') and not horizon('2026')
    p={'project_id':'x','normalized_unit':'КОС','project_name':'x','priority':'P0','stage_as_reported':'Бюджетная оценка, отменена; 2027','procurement_ids':['1'],'exact_buyer_examples':[],'next_action':'проверить'}
    r=build([p],{'plan_rows':[{'scope':'direct_category_review','quarter_raw':'4 кв. 2026 г.'}]},[])
    assert r['rows'][0]['category']=='budget_or_option_followup' and r['rows'][0]['confirmed_revenue'] is None and len(r['q4_2026_plan_watch'])==1
