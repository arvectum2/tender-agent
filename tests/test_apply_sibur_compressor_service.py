import pytest
from scripts.research.apply_sibur_compressor_service import apply

def test_invalid_partner_schema_rejected():
    with pytest.raises(AssertionError):apply({}, {}, {'schema':'wrong'})
