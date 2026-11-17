import pytest
from scripts.research.apply_sibur_related_electrical import apply

def test_reject_wrong_notice_link():
    with pytest.raises(AssertionError):apply({'units':[],'projects':[]},{'source_docs':[{'procedure_id':'1','source_url':'b'}]},{'1':{'observation':{'documentation_urls':['a']}}})
