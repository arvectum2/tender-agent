import pytest
from scripts.research.apply_sibur_electrical_service import apply

def test_reject_invalid_partner_delta():
    with pytest.raises(AssertionError):apply({}, {}, {'schema':'wrong'})
