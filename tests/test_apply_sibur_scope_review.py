from scripts.research.apply_sibur_scope_review import scope_class,apply
import pytest

def test_scope_boundaries():
    assert scope_class({'project':'EXTERNAL_SALMANOVSKOE'})=='external'
    assert scope_class({'project':'TOBOLSK_UNRESOLVED'})=='unresolved'
    assert scope_class({'project':'NKNH_VRU'})=='sibur_project_attributed'

def test_reject_unreviewed_scan():
    with pytest.raises(AssertionError):apply({'tender_deepening':{'review_pending':[]}},{'assessment':{},'supersedes_pending_sha256':'a'},{})
