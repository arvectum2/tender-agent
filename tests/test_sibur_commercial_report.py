from scripts.research.build_sibur_commercial_report import inn_valid

def test_inn_check_digit():
    assert inn_valid('1651074283') and inn_valid('0275075025')
    assert not inn_valid('1651074284') and not inn_valid('123') and not inn_valid(None)
