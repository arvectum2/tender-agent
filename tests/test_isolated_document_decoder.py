"""Offline admission/receipt/report controls; real pinned image is opt-in."""
import copy
import fcntl
import io
import json
import os
import zipfile
from types import SimpleNamespace

import pytest

from scripts.research import run_technical_evidence as pipeline
from scripts.research.document_decoder import admission, journal, launcher, seam
from scripts.research.document_decoder import receipt as rc
from scripts.research.document_decoder import validation as v


@pytest.fixture
def source(tmp_path, monkeypatch):
    base = tmp_path / "gpb"
    base.mkdir(mode=0o700)
    originals = base / "originals"
    originals.mkdir(mode=0o700)
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("word/document.xml", "<document><p><t>УКРМ</t></p></document>")
    raw = b.getvalue()
    sha = v.sha(raw)
    path = originals / (sha + ".docx")
    path.write_bytes(raw)
    ref = {"external_id": "synthetic:1", "document_url": "https://synthetic.invalid/doc",
           "detail_sha256": "a"*64, "original_filename": path.name, "document_role": "technical"}
    (base / "capture-receipts.json").write_text(json.dumps([
        ref | {"capture_status": "captured", "file": path.name, "sha256": sha}
    ]))
    monkeypatch.setattr(pipeline, "gpb_tasks", lambda _: ([ref], 1))
    monkeypatch.setattr(pipeline, "capture", lambda *_: pytest.fail("network capture"))
    monkeypatch.setattr(pipeline, "review_extract", lambda *_: pytest.fail("native fallback"))
    monkeypatch.setattr(pipeline.shutil, "disk_usage", lambda _: SimpleNamespace(free=20*1024**3))
    monkeypatch.setattr(journal, "ROOT", tmp_path / "admission" / "runs")
    return base, path, sha


def simulated(meta, raw, seconds, cap, *, token):
    request = v.validate_request(meta, raw)
    sha = v.sha(raw)
    text = "УКРМ"
    result = {"schema": "arvectum_decoder_result_v1", "source_sha256": sha,
              "verification": "TEXT_EXTRACTION_ONLY", "status": "extracted", "review": [],
              "parts": [{"member": None, "member_sha256": sha, "locator": "word/document.xml",
                         "decoder": "ooxml", "decoder_version": launcher.VERSIONS["ooxml"],
                         "text": text, "text_sha256": v.sha(text.encode()), "chars": len(text)}]}
    header = json.dumps(request, separators=(",", ":")).encode()
    receipt = {"schema": "arvectum_decoder_host_receipt_v1", "run_id": token,
               "container_id": "1"*64, "image": launcher.IMAGE, "image_verified": True,
               "source_sha256": sha, "request_metadata_sha256": v.sha(meta),
               "metadata_sha256": v.sha(header), "response_sha256": v.sha(rc.canonical(result)),
               "result_sha256": v.sha(rc.canonical(result)), "limits": launcher.LIMITS.copy(),
               "exit_code": 0, "oom_killed": False, "cleanup": "removed", "elapsed_ms": 1}
    assert seconds == 35 and cap == v.MAX_WIRE
    return result, receipt


def test_offline_report_and_immutable_cache(source, tmp_path, monkeypatch):
    base, path, sha = source
    calls = []
    def launch(*args, **kwargs):
        calls.append(1)
        return simulated(*args, **kwargs)
    monkeypatch.setattr(launcher, "_launch", launch)
    old = base / (sha + ".evidence.json")
    old.write_bytes(b"historical untouched")
    report = pipeline.gpb_isolated_offline(tmp_path, base, 1)
    assert report["schema"] == "technical_evidence_report_v2"
    assert report["report_complete"] and report["document_categories"]["pq_equipment"] == 1
    assert len(calls) == 2
    dest = base / "isolated-v2" / (sha + ".evidence.json")
    before = dest.read_bytes()
    saved = seam.read_saved(dest)
    assert saved["evidence"]["decoder_image"] == launcher.IMAGE
    assert pipeline.gpb_isolated_offline(tmp_path, base, 1) == report
    assert len(calls) == 3 and dest.read_bytes() == before
    with pytest.raises(FileExistsError):
        seam.save_new(dest, saved)
    assert dest.read_bytes() == before and v.sha(path.read_bytes()) == sha
    for bad in ("evidence", "receipt"):
        changed = copy.deepcopy(saved)
        changed[bad]["source_sha256"] = "0"*64
        dest.write_bytes(rc.canonical(changed))
        with pytest.raises(ValueError):
            pipeline.gpb_isolated_offline(tmp_path, base, 1)
        assert json.loads((base / "isolated-v2" / "state.json").read_text())["status"] == "blocked"
    assert old.read_bytes() == b"historical untouched"


def test_busy_and_uncertain_launch_fail_closed(source, monkeypatch):
    _, path, sha = source
    raw, meta = seam.request(path, sha)
    def nested(*args, **kwargs):
        with pytest.raises(journal.JournalError, match="decoder_busy"):
            admission.launch(meta, raw)
        return simulated(*args, **kwargs)
    monkeypatch.setattr(launcher, "_launch", nested)
    admission.launch(meta, raw)
    marker = journal.ROOT.parent / "pending"
    assert not marker.exists()
    def uncertain(*args, **kwargs):
        raise launcher.LaunchError("cleanup_unconfirmed", {"cleanup": "unconfirmed"})
    monkeypatch.setattr(launcher, "_launch", uncertain)
    with pytest.raises(launcher.LaunchError):
        admission.launch(meta, raw)
    assert journal.token_ok(marker.read_text().strip())
    monkeypatch.setattr(launcher, "_launch", lambda *a, **k: pytest.fail("new create after uncertain cleanup"))
    with pytest.raises(journal.JournalError, match="decoder_reconciliation_required"):
        admission.launch(meta, raw)


@pytest.mark.parametrize("cleanup", ["removed", "not_created"])
def test_proven_refusal_releases_admission(source, monkeypatch, cleanup):
    _, path, sha = source
    raw, meta = seam.request(path, sha)
    def refused(*args, **kwargs):
        raise launcher.LaunchError("resource_limit", {"cleanup": cleanup})
    monkeypatch.setattr(launcher, "_launch", refused)
    with pytest.raises(launcher.LaunchError):
        admission.launch(meta, raw)
    assert not (journal.ROOT.parent / "pending").exists()
    monkeypatch.setattr(launcher, "_launch", simulated)
    assert admission.launch(meta, raw)[0]["status"] == "extracted"


def test_stop_and_no_legacy_authority(source, tmp_path, monkeypatch):
    base, path, sha = source
    (base / "STOP").touch()
    monkeypatch.setattr(launcher, "_launch", lambda *a, **k: pytest.fail("decoder after STOP"))
    assert pipeline.gpb_isolated_offline(tmp_path, base, 1) is None
    assert not (base / "isolated-v2").exists()
    with pytest.raises(ValueError, match="fresh replay"):
        pipeline.summary(base, [], verified={sha: {}}, isolated=True)
    with pytest.raises(ValueError, match="versioned artifact required"):
        seam.replay(path, sha, {"schema": "technical_document_evidence_v1"})


@pytest.mark.integration
@pytest.mark.skipif(os.environ.get("ARVECTUM_DECODER_LOCAL_TEST") != "1", reason="requires exact local LAB image")
def test_actual_offline_gpb(source, tmp_path):
    base, path, sha = source
    report = pipeline.gpb_isolated_offline(tmp_path, base, 1)
    assert report["report_complete"] and report["document_categories"]["pq_equipment"] == 1
    saved = seam.read_saved(base / "isolated-v2" / (sha + ".evidence.json"))
    assert saved["receipt"]["image"] == launcher.IMAGE and saved["receipt"]["cleanup"] == "removed"
    assert not (journal.ROOT.parent / "pending").exists()
    assert all(json.loads(p.read_text())["phase"] == "removed"
               for p in journal.ROOT.glob("*/state.json"))
    assert v.sha(path.read_bytes()) == sha


def test_reconciliation_only_clears_proven_terminal_token(source, monkeypatch):
    _, path, sha = source
    raw, meta = seam.request(path, sha)
    def interrupted(*args, **kwargs):
        raise RuntimeError("synthetic interrupted acknowledgement")
    monkeypatch.setattr(launcher, "_launch", interrupted)
    with pytest.raises(RuntimeError):
        admission.launch(meta, raw)
    marker = journal.ROOT.parent / "pending"
    token = marker.read_text().strip()
    with pytest.raises(journal.JournalError, match="pending_token_mismatch"):
        admission.reconcile("0"*32 if token != "0"*32 else "1"*32)
    assert marker.exists()
    monkeypatch.setattr(launcher, "recover", lambda tok: {
        "token": tok, "image": launcher.IMAGE, "phase": "uncertain"})
    assert admission.reconcile(token)["phase"] == "uncertain"
    assert marker.exists()
    monkeypatch.setattr(launcher, "recover", lambda tok: {
        "token": tok, "image": launcher.IMAGE, "phase": "removed"})
    assert admission.reconcile(token)["phase"] == "removed"
    assert not marker.exists()


@pytest.mark.parametrize("fault,expected", [
    ("queue_pin", ValueError),
    ("detail_missing", FileNotFoundError),
    ("receipts_missing", FileNotFoundError),
    ("receipts_malformed", json.JSONDecodeError),
])
def test_preflight_failure_invalidates_finished(source, tmp_path, monkeypatch, fault, expected):
    base, path, sha = source
    monkeypatch.setattr(launcher, "_launch", simulated)
    assert pipeline.gpb_isolated_offline(tmp_path, base, 1)["report_complete"]
    out = base / "isolated-v2"
    assert pipeline.read(out / "state.json")["status"] == "finished"
    before = (out / "report.json").read_bytes()
    evidence = (out / (sha + ".evidence.json")).read_bytes()
    manifest = base / "capture-receipts.json"
    if fault in {"queue_pin", "detail_missing"}:
        def reject(_):
            raise expected("synthetic detail preflight refusal")
        monkeypatch.setattr(pipeline, "gpb_tasks", reject)
    elif fault == "receipts_missing":
        manifest.unlink()
    else:
        manifest.write_text("{")
    monkeypatch.setattr(launcher, "_launch", lambda *a, **k: pytest.fail("preflight launched decoder"))
    with pytest.raises(expected):
        pipeline.gpb_isolated_offline(tmp_path, base, 1)
    assert pipeline.read(out / "state.json") == {"status": "blocked", "error": expected.__name__}
    assert (out / "report.json").read_bytes() == before
    assert (out / (sha + ".evidence.json")).read_bytes() == evidence
    assert v.sha(path.read_bytes()) == sha


@pytest.mark.parametrize("gate", ["lock", "base_stop", "isolated_stop"])
def test_preentry_gate_does_not_read_or_clobber_active_state(source, tmp_path, monkeypatch, gate):
    base, _, _ = source
    monkeypatch.setattr(launcher, "_launch", simulated)
    assert pipeline.gpb_isolated_offline(tmp_path, base, 1)["report_complete"]
    out = base / "isolated-v2"
    state = out / "state.json"
    before = state.read_bytes()
    report = (out / "report.json").read_bytes()
    monkeypatch.setattr(pipeline, "gpb_tasks", lambda _: pytest.fail("preflight before gate"))
    monkeypatch.setattr(launcher, "_launch", lambda *a, **k: pytest.fail("launch before gate"))
    if gate == "lock":
        with (out / "executor.lock").open("r+") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            with pytest.raises(BlockingIOError):
                pipeline.gpb_isolated_offline(tmp_path, base, 1)
    else:
        ((base if gate == "base_stop" else out) / "STOP").touch()
        assert pipeline.gpb_isolated_offline(tmp_path, base, 1) is None
    assert state.read_bytes() == before
    assert (out / "report.json").read_bytes() == report
