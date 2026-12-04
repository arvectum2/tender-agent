import pytest
from scripts.research.apply_sibur_p0_technical_delta import apply

def test_refuses_new_unattributed_source():
    b={'projects':[{'project_id':'P','normalized_unit':'U','procurement_ids':['1'],'project_procurement_contacts':[]}],'units':[]}
    with pytest.raises(AssertionError):apply(b,{'source_docs':[{'project_id':'P','unit':'U','procedure_id':'1'}]})

def test_refuses_unlinked_procedure():
    b={'projects':[{'project_id':'P','normalized_unit':'U','procurement_ids':['1']}],'units':[]}
    with pytest.raises(AssertionError):apply(b,{'source_docs':[{'project_id':'P','unit':'U','procedure_id':'2'}]})
