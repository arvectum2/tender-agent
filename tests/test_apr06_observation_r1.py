"""Narrow malformed evidence regressions; synthetic observations only."""
import json

import pytest
from test_apr06_commercial_acceptance import policy
from test_apr06_observation_v2 import inputs

from src.modules.commercial_acceptance.acceptance import (
    AcceptanceError,
    load_json,
    main,
    score,
    validate_manifest,
)


@pytest.mark.parametrize("raw", ['{"x":1e999}', '{"x":[{"y":-1e999}]}'])
def test_json_overflow_rejected(tmp_path, raw):
    path = tmp_path / "input.json"
    path.write_text(raw)
    with pytest.raises(AcceptanceError):
        load_json(path)


@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan")])
def test_direct_observation_nested_nonfinite_not_counted(value):
    m, obs = inputs()
    next(iter(obs.values()))["extra_untrusted"] = {"nested": [value]}
    r = score(m, obs, policy())
    assert r["eligible_count"] == 27
    assert r["status"] == "INSUFFICIENT_REVIEW_EVIDENCE"
    assert r["commercial_release_authorized"] is False


@pytest.mark.parametrize("field", ["law", "state"])
def test_malformed_corpus_structured_error(tmp_path, capsys, field):
    m, _ = inputs()
    c = m["cases"][0]
    if field == "law":
        c["law"] = []
    else:
        c["verification"]["state"] = []
    with pytest.raises(AcceptanceError):
        validate_manifest(m)
    p = tmp_path / "manifest.json"
    p.write_text(json.dumps(m))
    assert main(["validate", "--manifest", str(p)]) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "BLOCKED"
