from scripts.research.build_sibur_commercial_matrix import GATES,STRONG

def test_financial_conflict_flagged():
    assert GATES['2146492/1'][0]=='partner_gate'
    assert '60 days' in GATES['2146492/1'][1] and '350-day' in GATES['2146492/1'][1]

def test_portfolio_not_strong_contract_evidence():
    assert 'supplier_portfolio' not in STRONG
    assert 'original_project_document_designer' in STRONG
