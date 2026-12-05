import json
import subprocess
import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]
COVERAGE = """VERSION 1.2
CONTEXT: "Coverage postcondition"
TARGET: "Lean 4"
NAMESPACE: "test.coverage_postcondition"

TYPE CoverageReport:
    coverage_percentage: Float

FLOW check_coverage() -> Boolean:
    1. ACHIEVE "Validate 100% coverage"
        POSTCONDITION:
            result IS CoverageReport
            result.coverage_percentage == 100
    2. RETURN true
"""
COVERAGE_IMPLICIT = COVERAGE.replace("            result IS CoverageReport\n", "")


def run_cli(tmp_path, source, *args):
    path = tmp_path / "coverage.gasd"
    path.write_text(source, encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-m", "Impl.cli", *args, str(path)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )


def mismatches(report):
    return [
        error for file_report in report["reports"] for error in file_report["errors"]
        if error["code"] == "PostconditionTypeMismatch"
    ]


@pytest.mark.parametrize("coverage", [COVERAGE, COVERAGE_IMPLICIT], ids=["explicit", "implicit"])
def test_matching_numeric_types_pass_validation_and_export(tmp_path, coverage):
    """AT-BUG13-01 and AT-BUG14-01."""
    source = coverage.replace(
        "coverage_percentage: Float", "coverage_percentage: Float\n    count: Integer"
    )
    source = source.replace("== 100", "== 100.0\n            result.count == 100")
    validation = run_cli(tmp_path, source)
    assert validation.returncode == 0, validation.stdout + validation.stderr

    destination = tmp_path / "ast.json"
    stdout_export = run_cli(tmp_path, source, "--json")
    file_export = run_cli(tmp_path, source, "--json", "--ast-output", str(destination))
    assert stdout_export.returncode == file_export.returncode == 0
    assert not file_export.stdout
    for payload in (stdout_export.stdout, destination.read_text(encoding="utf-8")):
        ast = json.loads(payload)
        assert ast["semantic_validate"]["status"] == "PASSED"
        flow = ast["namespaces"]["test.coverage_postcondition"]["flows"]["check_coverage"]
        postconditions = flow["pipeline"][0]["conditionNodes"]
        assert [condition["expression"]["right"]["value"] for condition in postconditions[-2:]] == [
            "100.0", "100"
        ]


@pytest.mark.parametrize(("coverage", "line"), [(COVERAGE, 13), (COVERAGE_IMPLICIT, 12)], ids=["explicit", "implicit"])
def test_default_validation_rejects_mixed_numeric_equality(tmp_path, coverage, line):
    """NT-BUG13-01 and NT-BUG14-01."""
    validation = run_cli(tmp_path, coverage)
    assert validation.returncode == 1
    output = validation.stdout + validation.stderr
    for expected in (
        "PostconditionTypeMismatch", f"coverage.gasd:{line}:12", "result.coverage_percentage",
        "Float", "100", "Integer",
    ):
        assert expected in output


@pytest.mark.parametrize("destination_state", ["stdout", "fresh file", "existing file"])
@pytest.mark.parametrize(("coverage", "line"), [(COVERAGE, 13), (COVERAGE_IMPLICIT, 12)], ids=["explicit", "implicit"])
def test_invalid_equality_blocks_validated_ast_publication(tmp_path, destination_state, coverage, line):
    """NT-BUG13-01 and NT-BUG14-01."""
    destination = tmp_path / "ast.json"
    if destination_state == "existing file":
        destination.write_bytes(b"previous AST\n")
    args = () if destination_state == "stdout" else ("--ast-output", str(destination))
    export = run_cli(tmp_path, coverage, "--json", *args)
    assert export.returncode == 1
    assert not export.stdout
    report = json.loads(export.stderr)
    assert report["semantic_validate"]["status"] == "FAILED"
    assert "semantic_ast_sha512" not in report
    error, = mismatches(report)
    assert error["severity"] == "ERROR"
    assert (error["location"]["line"], error["location"]["column"]) == (line, 12)
    for expected in ("result.coverage_percentage", "Float", "100", "Integer"):
        assert expected in error["message"]
    if destination_state == "existing file":
        assert destination.read_bytes() == b"previous AST\n"
    else:
        assert not destination.exists()


@pytest.mark.parametrize(("version", "args"), [("VERSION 1.2.1", ()), ("", ("--gasd-ver", "1.2"))])
def test_numeric_equality_uses_effective_version(tmp_path, version, args):
    """NT-BUG13-02."""
    source = COVERAGE.replace("VERSION 1.2", version).lstrip()
    export = run_cli(tmp_path, source, "--json", *args)
    assert export.returncode == 1
    assert len(mismatches(json.loads(export.stderr))) == 1


def test_nested_member_comparisons_use_all_assertions_in_the_step(tmp_path):
    """DT-BUG13-01."""
    source = """VERSION 1.2
CONTEXT: "Nested ACHIEVE result"
TARGET: "Python3"
NAMESPACE: "test.nested_achieve_result"

TYPE Metrics:
    percentage: Float
TYPE Report:
    metrics: Metrics
    count: Integer

FLOW verify() -> Boolean:
    1. IF true:
        2. ACHIEVE "Check nested result"
            POSTCONDITION:
                ((-100) == (result.metrics.percentage))
                result.metrics.percentage == result.count
                result IS Report
    3. RETURN true
"""
    validation = run_cli(tmp_path, source, "--json")
    assert validation.returncode == 1, validation.stderr
    errors = mismatches(json.loads(validation.stderr))
    assert [(error["location"]["line"], error["location"]["column"]) for error in errors] == [(16, 16), (17, 16)]
    assert "-100" in errors[0]["message"]
    assert "result.metrics.percentage" in errors[0]["message"]
    assert "result.count" in errors[1]["message"]
    assert all("Float" in error["message"] and "Integer" in error["message"] for error in errors)


def test_inline_whole_result_equality_uses_declared_type(tmp_path):
    """DT-BUG13-01."""
    source = COVERAGE.replace(
        "        POSTCONDITION:\n            result IS CoverageReport\n            result.coverage_percentage == 100",
        "        POSTCONDITION: result IS Float\n        POSTCONDITION: result == 100",
    )
    validation = run_cli(tmp_path, source, "--json")
    assert validation.returncode == 1, validation.stderr
    error, = mismatches(json.loads(validation.stderr))
    for expected in ("result", "Float", "100", "Integer"):
        assert expected in error["message"]


def test_implicit_result_uses_all_formal_member_paths(tmp_path):
    """DT-BUG13-01 and DT-BUG14-01."""
    source = """VERSION 1.2
CONTEXT: "Disambiguate nested result fields"
TARGET: "Python3"

TYPE FloatMetrics:
    percentage: Float
TYPE IntegerMetrics:
    percentage: Integer
TYPE CoverageReport:
    metrics: FloatMetrics
    complete: Boolean
TYPE AlternateReport:
    metrics: IntegerMetrics

FLOW check() -> Boolean:
    1. ACHIEVE "Validate coverage"
        POSTCONDITION:
            result.metrics.percentage == 100
            result.complete IS Boolean
    2. RETURN true
"""
    validation = run_cli(tmp_path, source, "--json")
    assert validation.returncode == 1, validation.stderr
    error, = mismatches(json.loads(validation.stderr))
    assert "result.metrics.percentage (Float)" in error["message"]
    assert "100 (Integer)" in error["message"]


def test_legacy_and_syntax_only_accept_mixed_numeric_equality(tmp_path):
    """RT-BUG13-01."""
    legacy = run_cli(tmp_path, COVERAGE.replace("VERSION 1.2", "VERSION 1.1"))
    assert legacy.returncode == 0, legacy.stdout + legacy.stderr
    syntax_export = run_cli(tmp_path, COVERAGE, "--no-validate", "--json")
    assert syntax_export.returncode == 0, syntax_export.stderr
    assert json.loads(syntax_export.stdout).get("semantic_validate", {}).get("status") != "PASSED"


def test_check_is_limited_to_known_result_types_and_formal_equality(tmp_path):
    """RT-BUG13-01 and RT-BUG14-01."""
    source = COVERAGE.replace("FLOW check_coverage", """\
TYPE OtherReport:
    coverage_percentage: Integer

FLOW check_coverage""")
    source = source.replace("coverage_percentage: Float", "coverage_percentage: Float\n    complete: Boolean")
    source = source.replace("            result.coverage_percentage == 100\n    2. RETURN true", """\
            result.coverage_percentage != 100
    2. ACHIEVE "Compare implicit result"
        POSTCONDITION: result.coverage_percentage == 100
        // Do not use result.complete to disambiguate the producer type.
    3. RETURN true""")
    validation = run_cli(tmp_path, source)
    assert validation.returncode == 0, validation.stdout + validation.stderr


def test_explicit_any_keeps_dynamic_result_even_with_a_unique_record(tmp_path):
    """RT-BUG13-01 and RT-BUG14-01."""
    validation = run_cli(tmp_path, COVERAGE.replace("result IS CoverageReport", "result IS Any"))
    assert validation.returncode == 0, validation.stdout + validation.stderr
