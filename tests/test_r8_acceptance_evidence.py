"""Unit coverage for the reusable, non-production acceptance evidence helpers."""

from __future__ import annotations

import hashlib
import importlib.util
import socket
from pathlib import Path

MODULE = (
    Path(__file__).parents[1]
    / "scripts"
    / "acceptance"
    / "r8_acceptance"
    / "evidence.py"
)
SPEC = importlib.util.spec_from_file_location("r8_acceptance_evidence", MODULE)
assert SPEC and SPEC.loader
evidence = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(evidence)
RUNTIME = (
    Path(__file__).parents[1]
    / "scripts"
    / "acceptance"
    / "r8_acceptance"
    / "runtime.py"
)
RUNTIME_SPEC = importlib.util.spec_from_file_location("r8_acceptance_runtime", RUNTIME)
assert RUNTIME_SPEC and RUNTIME_SPEC.loader
runtime = importlib.util.module_from_spec(RUNTIME_SPEC)
RUNTIME_SPEC.loader.exec_module(runtime)


def test_foundation_evidence_has_exact_fourteen_files_and_verifiable_sums(
    tmp_path: Path,
) -> None:
    for name in evidence.EVIDENCE_FILES:
        if name != "SHA256SUMS":
            (tmp_path / name).write_text(name + "\n", encoding="utf-8")
    evidence.finalize(tmp_path)
    names = [
        line.split("  ", 1)[1]
        for line in (tmp_path / "SHA256SUMS").read_text().splitlines()
    ]
    assert names == sorted(set(evidence.EVIDENCE_FILES) - {"SHA256SUMS"})
    assert {item.name for item in tmp_path.iterdir()} == set(evidence.EVIDENCE_FILES)


def test_sanitizer_removes_auth_database_password_cookie_and_temp_path(
    tmp_path: Path,
) -> None:
    raw = (
        f"Authorization: Basic dXNlcjpwYXNz\n"
        "postgresql+psycopg://user:password@host/database "
        "PILOT_AUTH_PASSWORD=s3cr3t Cookie: session=private "
        f"{tmp_path}/private"
    )
    safe = evidence.sanitize(raw, tmp_path)
    for secret in (
        "dXNlcjpwYXNz",
        "password",
        "s3cr3t",
        "session=private",
        str(tmp_path),
    ):
        assert secret not in safe
    assert "<REDACTED>" in safe
    assert "<TEMP_ROOT>" in safe


def test_pending_matrix_is_not_pass() -> None:
    payload = evidence.matrix(
        status="PENDING_NOT_EXECUTED", started_at=evidence.utcnow(), checks=[]
    )
    assert payload["status"] != "PASS"
    assert payload["phase"] == "foundation"


def test_compose_names_are_unique_and_dynamic_ports_are_bindable() -> None:
    assert runtime.compose_project_name().startswith("r8acceptance")
    assert runtime.compose_project_name() != runtime.compose_project_name()
    port = runtime.free_port()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", port))


def test_r9_checksum_receipt_preserves_sorted_exact_file_set(tmp_path: Path) -> None:
    (tmp_path / "b.json").write_bytes(b"B")
    (tmp_path / "a.json").write_bytes(b"A")
    (tmp_path / "nested").mkdir()
    (tmp_path / "SHA256SUMS").write_text("old receipt")
    def digest(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    result = evidence.write_and_verify_r9_checksums(tmp_path, ("b.json", "a.json"), digest)
    assert result == {
        "valid": True, "entry_count": 2, "expected_file_count": 2,
        "missing_files": [], "unexpected_files": [], "hash_mismatches": [],
    }
    assert (tmp_path / "SHA256SUMS").read_text() == (
        f"{digest(tmp_path / 'a.json')}  a.json\n"
        f"{digest(tmp_path / 'b.json')}  b.json\n"
    )


def test_r9_checksum_receipt_rejects_missing_extra_and_changed_bytes(tmp_path: Path) -> None:
    (tmp_path / "extra.json").write_bytes(b"extra")
    calls = 0
    def digest(path: Path) -> str:
        nonlocal calls
        calls += 1
        return str(calls).zfill(64)
    result = evidence.write_and_verify_r9_checksums(tmp_path, ("required.json",), digest)
    assert result == {
        "valid": False, "entry_count": 1, "expected_file_count": 1,
        "missing_files": ["required.json"], "unexpected_files": ["extra.json"],
        "hash_mismatches": ["extra.json"],
    }


def test_r9_extended_checksum_receipt_preserves_diagnostic_fields(tmp_path: Path) -> None:
    (tmp_path / "a.json").write_bytes(b"A")
    result = evidence.write_and_verify_r9_checksums(
        tmp_path, ("a.json",), lambda p: hashlib.sha256(p.read_bytes()).hexdigest(),
        extended=True,
    )
    assert result == {
        "valid": True, "entry_count": 1, "expected_file_count": 1,
        "missing_files": [], "unexpected_files": [], "duplicate_files": [],
        "hash_mismatches": [], "self_included": False,
    }
