import pytest

from scripts.research.gpb_delta_sync import plan


def test_immutable_prior_and_missing_group_only():
    l={"external_id":"etp:1","sha256":"a"*64,"document_url":"u","document_role":"published_protocol"}
    from tests.test_gpb_protocol_persistence import valid_decision
    r=valid_decision()
    assert plan([l],[r],{})==([l],[r])
    meta={"source":"etp_gpb","capture_status":"verified_private_original","capture_receipts":[l],"dp_index":None,"protocol_decision":r}
    assert plan([l],[r],{("etp:1","a"*64):meta})==([],[])
    with pytest.raises(ValueError,match="conflicts"):
        plan([l],[r|{"best_bid_rub":"99"}],{("etp:1","a"*64):meta})
    extra=l|{"document_url":"v"}
    assert plan([l,extra],[r|{"document_url":"v"}],{("etp:1","a"*64):meta})==([l,extra],[])

def test_recovery_receipt_projection_preserves_admission_field():
    from scripts.research.gpb_delta_sync import verify_plan_empty
    receipt={"external_id":"etp:1","sha256":"a"*64,"document_url":"u","document_role":"published_protocol"}
    incoming=receipt|{"list_number_raw":"№42"}
    key=("etp:1","a"*64)
    actual={key:{"source":"etp_gpb","capture_status":"verified_private_original",
                 "capture_receipts":[receipt],"dp_index":None}}
    verify_plan_empty([incoming],[],actual)
    assert plan([incoming],[],{})==([incoming],[])
    assert actual[key]["capture_receipts"]==[receipt]
    with pytest.raises(ValueError,match="removed or changed"):
        verify_plan_empty([incoming|{"document_url":"other"}],[],actual)
