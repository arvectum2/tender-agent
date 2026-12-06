from scripts.research.apply_sibur_disclosure_delta import apply
import pytest

def test_disclosure_does_not_accept_unscoped_input():
    with pytest.raises(AssertionError):
        apply({'units':[]},{},[],[],{})
