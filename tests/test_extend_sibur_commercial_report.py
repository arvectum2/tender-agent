from scripts.research.extend_sibur_commercial_report import extend,render

def test_extension_is_callable():
    assert callable(extend) and callable(render)
