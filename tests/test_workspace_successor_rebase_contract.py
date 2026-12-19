"""Producer-local R2 rebase contract probes. ASGI in memory, no real admission."""

import pytest
from test_workspace_successor import fixture  # noqa: F401

from src.modules.procurement_portfolio import workspace_successor as successor
from src.modules.procurement_portfolio.workspace_reference_endpoint import PATH


def request_setup(f, manifest_change=None, receipt_change=None):
    manifest = dict(f["new"], **(manifest_change or {}))
    path, pin = f["write"]("test-rebased-policy.json", manifest)
    receipt = dict(f["receipt"], producer_policy_sha256=pin, **(receipt_change or {}))
    receipt_path, receipt_pin = f["write"]("test-rebased-receipt.json", receipt)
    selected = dict(f["selected"], receipt_path=receipt_path, receipt_sha256=receipt_pin)
    exports = {successor.PREFIX + key: selected[field] for key, field in successor.SELECTION_NAMES.items()}
    header = dict(f["headers"], **{successor.HEADER: successor.wire(manifest["source_release"], pin, selected)})
    return path, pin, exports, header


def refuse_without_reader(f, path, pin, exports, headers):
    with f["client"](ex=exports, p=path, digest=pin) as client:
        result = client.get(PATH, headers=headers)
    assert result.status_code == 403
    assert successor.HEADER not in result.headers
    assert result.json() == {"detail": "SOURCE_ACCESS_DENIED"}
    assert not f["calls"]


@pytest.mark.parametrize("change", ["manifest_contract", "receipt_contract", "receipt_consumer", "receipt_legacy"])
def test_consistent_transport_hash_does_not_override_scope_pins(request, change):
    f = request.getfixturevalue("fixture")
    manifest_changes = {"draft_blob": "1" * 40} if change == "manifest_contract" else {}
    receipt_changes = {
        "receipt_contract": {"producer_contract_blob": "1" * 40},
        "receipt_consumer": {"consumer_policy_sha256": "2" * 64},
        "receipt_legacy": {"legacy_manifest_sha256": "3" * 64},
    }.get(change, {})
    refuse_without_reader(f, *request_setup(f, manifest_changes, receipt_changes))


def test_one_foreign_identity_is_rejected_at_equal_unique_cardinality(request):
    f = request.getfixturevalue("fixture")
    original = f["new"]["deal_ids"]
    new = [*original[:-1], "DL-synthetic-different"]
    assert len(set(new)) == len(set(original))
    refuse_without_reader(f, *request_setup(f, {"deal_ids": new}))


def test_identical_deal_set_reordered_is_not_scope_expansion(request):
    f = request.getfixturevalue("fixture")
    old = f["new"]["deal_ids"]
    path, pin, exports, headers = request_setup(f, {"deal_ids": list(reversed(old))})
    with f["client"](ex=exports, p=path, digest=pin) as client:
        result = client.get(PATH, headers=headers)
    assert result.status_code == 200
    assert result.headers[successor.HEADER] == headers[successor.HEADER]
    assert f["calls"][0].deal_ids == frozenset(old)


def test_duplicate_handshake_is_denied_even_if_both_values_match(request):
    f = request.getfixturevalue("fixture")
    path, pin, exports, headers = request_setup(f)
    repeated = [*headers.items(), (successor.HEADER, headers[successor.HEADER])]
    refuse_without_reader(f, path, pin, exports, repeated)
