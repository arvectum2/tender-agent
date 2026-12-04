import pytest
from scripts.research.apply_sibur_budget_detail import apply

def test_reject_unlinked_source():
    base={'units':[],'projects':[]}
    selection={'1':{'observation':{'documentation_urls':['https://example.com/a'],'source_sha256':'p','source_row':'1'}}}
    with pytest.raises(AssertionError):apply(base,{'source_docs':[{'procedure_id':'1','source_url':'https://example.com/b','source_sha256':'p','source_row':'1'}]},selection)
