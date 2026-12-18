"""NT-BUG22-001 and RT-BUG22-001. Proof consumers must see the exact source revision."""

from hashlib import sha512
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[3]
HEADER = 'VERSION 1.2\nCONTEXT: "Proof handoff"\nTARGET: "Python3"\nNAMESPACE: "audit"\n'


def export(root, body):
    inputs = root / "inputs"
    inputs.mkdir()
    (inputs / "entry.gasd").write_text(HEADER + body, encoding="utf-8")
    artifact = root / "ast.json"
    result = subprocess.run(
        [sys.executable, "-m", "Impl.cli", "--ast-combine", "inputs", "--ast-output", artifact],
        cwd=root, capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(ROOT)},
    )
    assert result.returncode == 0, result.stderr
    return artifact


def test_changed_import_invalidates_passed_export(tmp_path):
    from Impl.proof_handoff import verify_sources

    imported = tmp_path / "shared.gasd"
    original = HEADER.replace("audit", "shared") + """COMPONENT Lookup:
    INTERFACE:
        label() -> String
"""
    imported.write_bytes(original.replace("\n", "\r\n").encode())
    artifact = export(tmp_path, '''IMPORT "../shared.gasd" AS Shared
CONTRACT Shared.Lookup.label:
    OUTPUT: String
    BEHAVIORS:
        CASE found:
            POSTCONDITION: result != ""
''')
    payload = artifact.read_bytes()
    assert json.loads(payload)["semantic_validate"]["status"] == "PASSED"
    inputs = tmp_path / "inputs"
    verify_sources(payload, inputs, tmp_path)
    imported.write_bytes(original.encode())
    with pytest.raises(ValueError, match="shared.gasd"):
        verify_sources(payload, inputs, tmp_path)
    imported.write_bytes(original.replace("\n", "\r\n").encode())
    verify_sources(payload, inputs, tmp_path)
    (inputs / "new.gasd").write_text(HEADER + "TYPE Later: value: Integer\n", encoding="utf-8")
    with pytest.raises(ValueError, match="new.gasd"):
        verify_sources(payload, inputs, tmp_path)


@pytest.mark.parametrize("mutation, reason", [
    ("omitted", "Missing source provenance"),
    ("duplicate", "Duplicate source"),
    ("failed", "validation did not pass"),
    ("digest", "changed source"),
    ("bytes", "byte digest"),
])
def test_incomplete_artifact_rejected(tmp_path, mutation, reason):
    from Impl.proof_handoff import verify_sources

    artifact = export(tmp_path, "TYPE Item: label: String\n")
    doc = json.loads(artifact.read_bytes())
    sources = doc["provenance"]["sources"]
    if mutation == "omitted":
        sources.clear()
    elif mutation == "duplicate":
        sources.append(sources[0])
    elif mutation == "failed":
        doc["semantic_validate"]["status"] = "FAILED"
    elif mutation == "digest":
        sources[0]["sha512"] = "0" * 128
    # Recompute the byte marker so each invalid inventory reaches its own check.
    marker = doc["semantic_validate"]
    marker["semantic_ast_bytes_sha512"] = "0" * 128
    marker["semantic_ast_bytes_sha512"] = sha512(json.dumps(doc).encode()).hexdigest()
    payload = json.dumps(doc).encode()
    if mutation == "bytes":
        payload += b"\n"
    with pytest.raises(ValueError, match=reason):
        verify_sources(payload, tmp_path / "inputs", tmp_path)


def test_unverifiable_observation_preserves_prior_pair(tmp_path, proof_tools):
    from Impl.proof_handoff import build_verified_pair

    artifact = export(tmp_path, '''TYPE Check:
    mode: Optional<String>
FLOW check():
    1. ACHIEVE "Check the mode"
        POSTCONDITION:
            result IS Check
            result.mode == "active"
''')
    output = tmp_path / "pair"
    output.mkdir()
    prior = {"pot.json": b"previous POT", "lean_pos.lean": b"previous Lean"}
    for name, content in prior.items():
        (output / name).write_bytes(content)
    with pytest.raises(RuntimeError, match="UNVERIFIABLE_OBLIGATION"):
        build_verified_pair(artifact, tmp_path / "inputs", tmp_path, output)
    assert {p.name: p.read_bytes() for p in output.iterdir()} == prior
