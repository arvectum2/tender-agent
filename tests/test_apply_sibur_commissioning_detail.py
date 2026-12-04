import pytest
from scripts.research.apply_sibur_commissioning_detail import apply

def test_reject_invalid_delta():
    with pytest.raises(AssertionError):apply({}, {}, {}, {'schema':'invalid'})
