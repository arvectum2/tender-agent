from copy import deepcopy
import pytest
from scripts.research.apply_sibur_tender_deepening import apply

def test_reject_unlinked_document():
    b={'units':[],'projects':[],'current_public_watch':{'rows':[{'procedure_id':'1','observation':{'documentation_urls':['https://example.org/a.xlsx'],'source_sha256':'a','source_row':1}}]}}
    t={'source_receipts':[{'procedure_id':'1','status':'captured','source_url':'https://example.org/b.xlsx','source_sha256':'a','source_row':1,'sha256':'b'}]}
    with pytest.raises(AssertionError):apply(b,t,{})
