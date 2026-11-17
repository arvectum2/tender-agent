from scripts.research.build_sibur_branch_needs import screen

def test_title_needs_no_city_only_assignment():
    rows=[{'external_id':'1','observations':[{'title':'ЧРП Нижневартовский ГПЗ','source_url':'https://example.com'}]*2},{'external_id':'2','observations':[{'title':'Электродвигатель Курск'}]},{'external_id':'3','observations':[{'title':'КИП Биаксплен Курск'}]},{'external_id':'4','observations':[{'title':'Электрика Нижневартовск'}]}];r=screen(rows);assert {x['procedure_id'] for x in r}=={'1','3'};assert all(len(x['observations'])==1 and not x['current_order_verified'] for x in r)
