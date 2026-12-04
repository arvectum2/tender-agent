from scripts.research.build_sibur_branch_needs import screen

def test_title_needs_no_city_only_assignment():
    rows=[{'external_id':'1','observations':[{'title':'ЧРП Нижневартовский ГПЗ','source_url':'https://example.com'}]*2},{'external_id':'2','observations':[{'title':'Электродвигатель Курск'}]},{'external_id':'3','observations':[{'title':'КИП Биаксплен Курск'}]},{'external_id':'4','observations':[{'title':'Электрика Нижневартовск'}]}];r=screen(rows);assert {x['procedure_id'] for x in r}=={'1','3'};assert all(len(x['observations'])==1 and not x['current_order_verified'] for x in r)


def test_subject_mode_retains_multi_site_and_lot_boundary():
    rows=[{'external_id':'2146167/1','observations':[{'title':'Ремонт электроприводов','subject':'AUMA Белозерного ГПЗ, Южно-Балыкского ГПЗ','organizer':'СТГ'}]},{'external_id':'2128405/1','observations':[{'title':'ЭД и преобразователь ЭД','subject':'Модуль двигателя для Биаксплен Томск'}]},{'external_id':'3','observations':[{'title':'Электродвигатель','subject':'Томск','organizer':'Другая компания'}]}]
    assert screen(rows)==[]
    r=screen(rows,include_subject=True);assert {(x['site_key'],x['procedure_id']) for x in r}=={('Белозерный ГПЗ','2146167/1'),('Южно-Балыкский ГПЗ','2146167/1'),('БИАКСПЛЕН — Томский филиал','2128405/1')}
    assert all(not x['current_order_verified'] and not x['signed_award_verified'] for x in r)
