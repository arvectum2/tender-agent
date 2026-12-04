import pytest
from scripts.research.apply_sibur_commercial_evidence_delta import apply,source

def base():
    return {'contractor_evidence':{'role_and_contract_observations':[],'contractor_procurement_observations':[]},'contractor_channels':[],'typed_financial_evidence_v16':{'rows':[]},'coverage':{'new_strict_awards':0},'projects':[{'project_procurement_contacts':[{}]*(4 if i<73 else 3)} for i in range(100)]}
def delta():
    return {'schema':'sibur_commercial_evidence_delta_v1','release':'v17','cards':[],'edges':[],'procurement':[],'financial':[],'source_rechecks':[],'notes':[]}
def test_empty_delta_preserves_base():
    b=base();d=delta();v=apply(b,d);assert v['schema'].endswith('v17') and 'schema' not in b

def test_rejects_unsupported_financial_evidence():
    d=delta();d['financial']=[{'case':'X','source_url':'https://example.org','measure':'agreed_specification_price','amount_rub':'1','full_main_contract_price_verified':False,'exact_tender_award_verified':False}]
    with pytest.raises(AssertionError):apply(base(),d)

def test_source_boundary():
    assert source('https://example.org') and not source('file:///etc/passwd') and not source([])
