import pytest
from scripts.research.apply_sibur_court_review import apply

def test_unresolved_scope_cannot_be_promoted_by_recheck():
    b={'contractor_evidence':{'contractor_procurement_observations':[{'organizer_inn':'1','external_id':'2','scope_class':'unresolved','project':'TOBOLSK_UNRESOLVED'}],'role_and_contract_observations':[]}}
    with pytest.raises(AssertionError):apply(b,{'scope_rechecks':[{'organizer_inn':'1','external_id':'2','scope_class':'sibur_project_attributed'}]})
