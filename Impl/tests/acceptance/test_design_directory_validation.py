"""Exercise the directory status scenarios traced to BUG-9."""

import json
from pathlib import Path
import re
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[3]
HEADER = 'VERSION 1.2\nCONTEXT: "Directory validation"\nTARGET: "Python3"\n'


def run_cli(directory, *args):
    return subprocess.run(
        [sys.executable, "-m", "Impl.cli", *args, str(directory)],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )


@pytest.fixture
def collision_directory(tmp_path):
    directory = tmp_path / "collision"
    directory.mkdir()
    for filename, symbol in (("first.gasd", "Shared"), ("second.gasd", "Shared"), ("other.gasd", "Other")):
        (directory / filename).write_text(f"{HEADER}TYPE {symbol}:\n    name: String\n")
    return directory


def test_design_directory_passes_completed_semantic_validation():
    design = ROOT / "Design"
    count = len(list(design.rglob("*.gasd")))
    result = run_cli(design, "--ast-sem")

    assert result.returncode == 0, result.stderr
    assert count >= 51
    assert result.stderr.count("OK Passed") == count
    assert f"Pass:            {count}" in result.stderr
    assert "Failed:          0" in result.stderr
    assert "error[" not in result.stderr


def test_aborted_semantic_pass_does_not_count_pending_files_as_passed(collision_directory):
    result = run_cli(collision_directory, "--ast-sem")

    assert result.returncode == 1
    assert "DuplicateSymbol" in result.stderr
    assert re.search(r"--> .*[/\\](first|second)\.gasd:4:0", result.stderr)
    assert result.stderr.count("INCOMPLETE:") == 2
    assert "OK Passed" not in result.stderr
    assert "Files Processed: 3" in result.stderr
    assert "Pass:            0" in result.stderr
    assert "Failed:          1" in result.stderr
    assert "Incomplete:      2" in result.stderr


def test_aborted_semantic_export_preserves_diagnostics_and_destination(collision_directory, tmp_path):
    (collision_directory / "syntax.gasd").write_text(f"{HEADER}TYPE =\n")
    destination = tmp_path / "ast.json"
    destination.write_bytes(b"previous artifact")
    result = run_cli(collision_directory, "--ast-sem", "--json", "--ast-output", str(destination))

    assert result.returncode == 1
    assert result.stdout == ""
    assert destination.read_bytes() == b"previous artifact"
    report = json.loads(result.stderr)
    assert report["semantic_validate"]["status"] == "FAILED"
    assert report["success"] is False
    assert (report["successCount"], report["failureCount"], report["incompleteCount"]) == (0, 2, 2)

    reports = {Path(file["sourceFile"]).name: file for file in report["reports"]}
    assert reports["syntax.gasd"]["errorCount"] > 0
    assert any(error["type"] == "SYNTAX" for error in reports["syntax.gasd"]["errors"])
    duplicates = [
        name for name, file in reports.items()
        if any("DuplicateSymbol" in error["message"] for error in file["errors"])
    ]
    assert len(duplicates) == 1 and duplicates[0] in {"first.gasd", "second.gasd"}
    pending = {name for name, file in reports.items() if file.get("validationStatus") == "INCOMPLETE"}
    assert pending == reports.keys() - {"syntax.gasd", duplicates[0]}
    for name in pending:
        file = reports[name]
        assert file["success"] is False
        assert (file["errorCount"], file["warningCount"], file["errors"]) == (0, 0, [])


def test_completed_semantic_pass_preserves_version_specific_lint_results(tmp_path):
    for name, version in (("legacy", "1.1"), ("strict", "1.2")):
        header = HEADER.replace("VERSION 1.2", f"VERSION {version}")
        (tmp_path / f"{name}.gasd").write_text(f'{header}FLOW {name}():\n    1. ACHIEVE "Verify result"\n')

    result = run_cli(tmp_path, "--ast-sem", "--json")

    assert result.returncode == 1
    report = json.loads(result.stderr)
    assert (report["successCount"], report["failureCount"]) == (1, 1)
    assert "incompleteCount" not in report
    reports = {Path(file["sourceFile"]).name: file for file in report["reports"]}
    for name, success, severity in (("legacy", True, "WARNING"), ("strict", False, "ERROR")):
        file = reports[f"{name}.gasd"]
        assert file["success"] is success
        assert "validationStatus" not in file
        assert [(error["code"], error["severity"]) for error in file["errors"]] == [("LINT-001", severity)]


def test_syntax_only_directory_does_not_run_semantic_checks(collision_directory):
    result = run_cli(collision_directory, "--ast-sem", "--no-validate")

    assert result.returncode == 0, result.stderr
    assert result.stderr.count("OK Passed:") == 3
    assert "DuplicateSymbol" not in result.stderr
    assert "INCOMPLETE" not in result.stderr
