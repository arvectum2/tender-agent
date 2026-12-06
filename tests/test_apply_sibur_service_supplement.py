import pytest
from scripts.research.apply_sibur_service_supplement import apply

def test_reject_duplicate_watch_row():
    b={'current_public_watch':{'rows':[{'procedure_id':'1'}]}};s={'watch_rows':[{'procedure_id':'1'}]}
    with pytest.raises(AssertionError):apply(b,s)
