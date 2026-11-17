from scripts.research.build_sibur_commercial_action_map import PROJECT_TO_UNIT,STG,INDUSTRIAL,SEPARATE

def test_no_geographic_alias_and_distinct_entities():
    assert 'Омск' not in INDUSTRIAL and 'Нижнекамск' not in INDUSTRIAL
    assert 'РВЛ' in INDUSTRIAL and 'СИБУР-КСТОВО' in INDUSTRIAL
    assert len(STG)==7
    assert 'УЭТП-НКНХ' in SEPARATE
    assert 'OMSK_SIBGAZPOLIMER_MOTOR_200' not in PROJECT_TO_UNIT
