"""Exercise directory validation and combined exports of project GASD sources."""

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


def test_project_sources_declare_gasd_12():
    """Keep project inputs on 1.2 while compatibility tests use isolated fixtures."""
    directories = (
        "Design", "Validation", "Specs", "Repro", "Bug-Report", "agent.gasd", "Build/ver-2.2",
        "GASDSpecs/GASD-1.2", "GASDSpecs/examples",
    )
    sources = list(ROOT.glob("*.gasd"))
    for directory in directories:
        sources.extend((ROOT / directory).rglob("*.gasd"))
    version = re.compile(r'^VERSION(?: 1\.2|: "1\.2")$', re.MULTILINE)
    assert not [
        str(path.relative_to(ROOT)) for path in sources
        if path.is_file() and not version.search(path.read_text(encoding="utf-8"))
    ]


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


@pytest.fixture(scope="module", params=["Design", "Validation"])
def combined_project_export(request, tmp_path_factory):
    inputs = ROOT / request.param
    destination = tmp_path_factory.mktemp(request.param) / "ast.json"
    result = run_cli(inputs, "--ast-sem", "--ast-combine", "--ast-output", str(destination))
    assert_export(result, inputs, destination)
    return inputs, destination


def assert_export(result, inputs, destination):

    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert re.search(r"^Warnings:\s+0$", result.stderr, re.MULTILINE), result.stderr
    artifact = json.loads(destination.read_bytes())
    assert artifact["semantic_validate"]["status"] == "PASSED"
    sources = {(ROOT / source["path"]).resolve() for source in artifact["provenance"]["sources"]}
    assert set(inputs.rglob("*.gasd")) <= sources
    assert artifact["kind"] == "SemanticSystem"


def test_combined_export_has_no_warnings(combined_project_export):
    """RT-BUG22-001. The default export includes every input and resolved import."""
    from Impl.proof_handoff import verify_sources

    inputs, destination = combined_project_export
    verify_sources(destination.read_bytes(), inputs, ROOT)


@pytest.mark.parametrize("directory, filename", [("Design", "ast.json"), ("Validation", "val_ast.json")])
def test_tracked_ast_matches_current_sources(directory, filename):
    """RT-BUG22-001. Tracked exports are relative to the original working directory."""
    from Impl.proof_handoff import verify_sources

    cwd = ROOT / "_tmp"
    verify_sources((cwd / filename).read_bytes(), ROOT / directory, cwd)


def test_bundled_examples_export(tmp_path):
    inputs = ROOT / "Specs/examples/gasd-1.2"
    destination = tmp_path / "ast.json"
    result = run_cli(inputs, "--ast-sem", "--gasd-ver", "1.2", "--ast-combine", "--ast-output", str(destination))
    assert_export(result, inputs, destination)


def test_directory_proof_pair(combined_project_export, proof_tools, tmp_path):
    """AT-BUG22-001. Verify both files against the unchanged export, including all imports."""
    from Impl.proof_handoff import build_verified_pair

    inputs, destination = combined_project_export
    output = tmp_path / "pair"
    build_verified_pair(destination, inputs, ROOT, output)
    pot = output / "pot.json"
    lean = output / "lean_pos.lean"
    assert pot.stat().st_size and lean.stat().st_size
    coverage = json.loads(pot.read_bytes())["coverage"]
    assert coverage["complete"] and coverage["total_constructs"] == coverage["covered_constructs"] > 0
    pair = subprocess.run(
        ["pox", "--verify-pair", destination, pot, lean], capture_output=True, cwd=ROOT, text=True,
    )
    assert pair.returncode == 0, pair.stderr
    assert json.loads(pair.stdout)["status"] == "PASSED"


def test_directory_observations(combined_project_export):
    """DT-BUG22-001. Inspect the actual typed expressions consumed by POX."""
    inputs, destination = combined_project_export
    namespaces = json.loads(destination.read_bytes())["namespaces"]
    if inputs.name == "Design":
        flows = namespaces["design.ast_provenance"]["flows"]
        creation, = [s for s in flows["capture_source_queue"]["pipeline"] if s["operation"] == "CREATE"]
        fields = {s["field"]["name"]: s["targetExpression"] for s in creation["subSteps"]}
        assert fields["path"]["kind"] == "StepReference" and fields["path"]["stepNumber"] == 6
        assert fields["sha512"]["kind"] == "Member" and fields["sha512"]["value"] == "sha512"
        call = flows["prepare_report_content"]["pipeline"][0]["targetExpression"]
        assert call["callee"] == "design.ast_provenance.ASTProvenance.read_content_marker"
        assert call["type"]["baseType"] == "Optional"
        assert call["type"]["args"][0]["baseType"] == "ContentFingerprints"
    else:
        registry = namespaces["gasd-validator.validation.semanticregistry"]
        checks = registry["flows"]["validate_standard_annotations"]["pipeline"][:21]
        assert len(checks) == 21
        assert all(step["conditionNodes"][0]["operator"] == "IS" for step in checks)
        assert "result.environmental==null" in checks[0]["postconditions"]
        environmental = [step for step in checks if 'result.environmental=="ASSUMPTION_STATEMENT"' in step["postconditions"]]
        assert len(environmental) == 8
        for step in environmental:
            assert "result IS EnvironmentalVerification" in step["postconditions"]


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


def test_legacy_lint_warning_blocks_only_validated_export(tmp_path):
    """AT-BUG21-002. LINT-001 alone blocks publication on legacy input."""
    path = tmp_path / "legacy.gasd"
    header = HEADER.replace("VERSION 1.2", "VERSION 1.1")
    path.write_text(f'{header}FLOW legacy():\n    1. ACHIEVE "Verify result"\n')
    ordinary = run_cli(path, "--ast-sem")
    assert ordinary.returncode == 0 and "warning[SEMANTIC LINT-001]" in ordinary.stderr
    target = tmp_path / "prior.json"
    target.write_bytes(b"prior\0bytes")
    human = run_cli(path, "--ast-output", str(target))
    assert human.returncode == 1 and not human.stdout
    assert target.read_bytes() == b"prior\0bytes"
    assert "error[SEMANTIC LINT-001]" in human.stderr and "warning[" not in human.stderr
    assert "semantic_ast_sha512" not in human.stderr
    result = run_cli(path, "--json")
    assert result.returncode == 1 and not result.stdout
    report = json.loads(result.stderr)
    assert report["semantic_validate"]["status"] == "FAILED" and "semantic_ast_sha512" not in report
    row, = report["reports"]
    assert (row["errorCount"], row["warningCount"], row["success"]) == (1, 0, False)
    issue, = row["errors"]
    assert (issue["code"], issue["severity"], issue["location"]["line"]) == ("LINT-001", "ERROR", 5)
    assert issue["message"] in ordinary.stderr and issue["message"] in human.stderr


def test_export_preserves_info_alongside_promoted_warning(tmp_path):
    path = tmp_path / "annotations.gasd"
    header = HEADER.replace("VERSION 1.2", "VERSION 1.1")
    path.write_text(f'{header}TYPE Example @sensitive:\n    name: String\n')
    result = run_cli(path, "--json")
    assert result.returncode == 1 and not result.stdout
    row, = json.loads(result.stderr)["reports"]
    assert (row["errorCount"], row["warningCount"]) == (1, 0)
    assert [(issue["code"], issue["severity"]) for issue in row["errors"]] == [
        ("LINT-011", "INFO"), ("LINT-012", "ERROR"),
    ]


def test_export_promotes_legacy_warning_alongside_strict_error(tmp_path):
    for name, version in (("legacy", "1.1"), ("strict", "1.2")):
        header = HEADER.replace("VERSION 1.2", f"VERSION {version}")
        (tmp_path / f"{name}.gasd").write_text(f'{header}FLOW {name}():\n    1. ACHIEVE "Verify result"\n')

    ordinary = run_cli(tmp_path, "--ast-sem")
    assert ordinary.returncode == 1
    assert "Pass:            1" in ordinary.stderr and "Failed:          1" in ordinary.stderr
    assert ordinary.stderr.count("warning[SEMANTIC LINT-001]") == 1
    assert ordinary.stderr.count("error[SEMANTIC LINT-001]") == 1
    result = run_cli(tmp_path, "--ast-sem", "--json")

    assert result.returncode == 1
    report = json.loads(result.stderr)
    assert (report["successCount"], report["failureCount"]) == (0, 2)
    assert "incompleteCount" not in report
    reports = {Path(file["sourceFile"]).name: file for file in report["reports"]}
    for name in ("legacy", "strict"):
        file = reports[f"{name}.gasd"]
        assert file["success"] is False and file["warningCount"] == 0
        assert "validationStatus" not in file
        assert [(error["code"], error["severity"]) for error in file["errors"]] == [("LINT-001", "ERROR")]


def test_syntax_only_directory_does_not_run_semantic_checks(collision_directory):
    result = run_cli(collision_directory, "--ast-sem", "--no-validate")

    assert result.returncode == 0, result.stderr
    assert result.stderr.count("OK Passed:") == 3
    assert "DuplicateSymbol" not in result.stderr
    assert "INCOMPLETE" not in result.stderr
