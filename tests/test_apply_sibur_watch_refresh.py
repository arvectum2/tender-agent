import pytest
from scripts.research.apply_sibur_watch_refresh import apply

def test_reject_stale_predecessor():
    with pytest.raises(AssertionError):apply({'current_public_watch':{'snapshot_source':'a','snapshot_normalized_sha256':'x'}},{'comparison':{'previous_snapshot':'b','previous_normalized_sha256':'x'}},{})

def test_missing_not_award():
    b={'current_public_watch':{'snapshot_source':'a','snapshot_normalized_sha256':'x','rows':[{'procedure_id':'1'}]}}
    w={'comparison':{'previous_snapshot':'a','previous_normalized_sha256':'x'},'coverage':{'selected':0},'rows':[],'missing_prior_watch':[{'procedure_id':'1','award':'invented','status':'not_observed_in_nonatomic_snapshot'}]}
    with pytest.raises(AssertionError):apply(b,w,{})
