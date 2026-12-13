"""Executable coverage for the BUG-7 design and validation scenarios."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def run_parser(tmp_path):
    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "Impl.cli", "--json", *args],
            cwd=tmp_path,
            env={**os.environ, "PYTHONPATH": str(ROOT)},
            capture_output=True,
            text=True,
        )

    return run


def write_flow(path, body, *, version="1.2", namespace="example.postcondition"):
    header = f"VERSION {version}\n" if version else ""
    source = (
        f'{header}CONTEXT: "Postcondition validation"\nTARGET: "Python3"\n'
        f'NAMESPACE: "{namespace}"\n\nFLOW verify() -> String:\n{body}'
    )
    path.write_text(source, encoding="utf-8")
    return source


def assert_invalid(result, expression, line, column, report_index=0):
    assert result.returncode == 1, result.stderr
    assert result.stdout == ""
    report = json.loads(result.stderr)
    errors = report["reports"][report_index]["errors"]
    assert len(errors) == 1
    error = errors[0]
    assert error["type"] == "SYNTAX"
    assert error["offendingToken"] == expression
    assert error["location"] == {"line": line, "column": column}
    assert "POSTCONDITION" in error["message"]
    assert "comparison" in error["message"] and "IS" in error["message"]
    assert "semantic_ast_sha512" not in report
    return report


@pytest.mark.parametrize("nested", [False, True])
def test_syntax_only_rejects_bare_predicate(tmp_path, run_parser, nested):
    """DT-BUG7-01."""
    body = (
        '    1. IF result == true:\n'
        '        1. ACHIEVE "Check output":\n'
        '            POSTCONDITION: output_valid\n'
        if nested
        else '    1. ACHIEVE "Check output":\n        POSTCONDITION: output_valid\n'
    )
    write_flow(tmp_path / "check.gasd", body)
    result = run_parser("--no-validate", "check.gasd")
    assert_invalid(result, "output_valid", 9 if nested else 8, 27 if nested else 23)


def test_comparisons_and_type_checks_survive_export(tmp_path, run_parser):
    """AT-BUG7-01."""
    write_flow(
        tmp_path / "check.gasd",
        '    1. ACHIEVE "Check value":\n'
        '        POSTCONDITION: result != null\n'
        '        POSTCONDITION:\n'
        '            (result == "complete")\n'
        '            result.length > 0\n'
        '            result.length < 10\n'
        '            result.length >= 1\n'
        '            result.length <= 9\n'
        '            result IS Optional<String>\n'
        '            result.length IS Integer\n'
        '    2. RETURN "complete"\n',
    )
    result = run_parser("check.gasd")
    assert result.returncode == 0, result.stderr
    ast = json.loads(result.stdout)
    assert ast["semantic_validate"]["status"] == "PASSED"
    step = ast["namespaces"]["example.postcondition"]["flows"]["verify"]["pipeline"][0]
    assert step["postconditions"] == [
        "result!=null", '(result=="complete")', "result.length>0", "result.length<10",
        "result.length>=1", "result.length<=9", "result IS Optional<String>", "result.length IS Integer",
    ]


@pytest.mark.parametrize("version", ["1.1", None])
def test_legacy_bare_postcondition_survives_export(tmp_path, run_parser, version):
    """RT-BUG7-01."""
    write_flow(tmp_path / "legacy.gasd",
               '    1. ACHIEVE "Check value":\n        POSTCONDITION: output_valid\n',
               version=version)
    result = run_parser("legacy.gasd")
    assert result.returncode == 0, result.stderr
    ast = json.loads(result.stdout)
    step = ast["namespaces"]["example.postcondition"]["flows"]["verify"]["pipeline"][0]
    assert step["postconditions"] == ["output_valid"]


@pytest.mark.parametrize(("version", "step_outcome"), [
    ("1.1", '"Output exists"'),
    ("1.2", "result == true"),
])
def test_step_and_quoted_contract_outcomes_survive_export(tmp_path, run_parser, version, step_outcome):
    """RT-BUG7-01."""
    path = tmp_path / "check.gasd"
    source = write_flow(
        path, f'    1. ACHIEVE "Check output":\n        POSTCONDITION: {step_outcome}\n'
        '    2. RETURN "complete"\n', version=version,
    )
    path.write_text(source + """
COMPONENT Reporter:
    PATTERN: "Service"
    INTERFACE:
        report(request: String) -> String

CONTRACT Reporter.report:
    INPUT: request: String
    OUTPUT: String
    BEHAVIORS:
        CASE completed:
            POSTCONDITION: "Report is stored"
""", encoding="utf-8")
    result = run_parser("check.gasd")
    assert result.returncode == 0, result.stderr
    ast = json.loads(result.stdout)
    step = ast["namespaces"]["example.postcondition"]["flows"]["verify"]["pipeline"][0]
    assert step["postconditions"] == [step_outcome.replace(" ", "") if version == "1.2" else step_outcome]
    clause = ast["contracts"][0]["cases"][0]["clauses"][0]
    assert clause["value"] == '"Report is stored"'
    assert clause["quoted"] is True


def test_mixed_version_batch_reports_only_strict_source(tmp_path, run_parser):
    """RT-BUG7-01."""
    body = '    1. ACHIEVE "Check value":\n        POSTCONDITION: output_valid\n'
    write_flow(tmp_path / "legacy.gasd", body, version="1.1", namespace="example.legacy")
    write_flow(tmp_path / "strict.gasd", body, namespace="example.strict")
    result = run_parser("--ast-combine", "legacy.gasd", "strict.gasd")
    report = assert_invalid(result, "output_valid", 8, 23, report_index=1)
    assert [(item["sourceFile"], item["success"]) for item in report["reports"]] == [
        ("legacy.gasd", True), ("strict.gasd", False),
    ]


@pytest.mark.parametrize("indented", [False, True])
def test_semantic_export_rejects_bare_predicate_and_preserves_destination(tmp_path, run_parser, indented):
    """NT-BUG7-01."""
    condition = (
        "        POSTCONDITION:\n            result != null\n            output_valid\n"
        if indented else "        POSTCONDITION: output_valid\n"
    )
    write_flow(tmp_path / "check.gasd", '    1. ACHIEVE "Check value":\n' + condition)
    output = tmp_path / "ast.json"
    for existing in (None, b'{"previous": "artifact"}\n'):
        if existing:
            output.write_bytes(existing)
        result = run_parser("--ast-output", output.name, "check.gasd")
        assert_invalid(result, "output_valid", 10 if indented else 8, 12 if indented else 23)
        if existing:
            assert output.read_bytes() == existing
        else:
            assert not output.exists()


@pytest.mark.parametrize(("expression", "token"), [
    ("true", "true"),
    ("result + 1", "result"),
    ("List<String>", "List"),
    ("check(item -> item == true)", "check"),
    ("result IS check()", "result"),
])
def test_invalid_expression_forms(tmp_path, run_parser, expression, token):
    """NT-BUG7-01."""
    write_flow(tmp_path / "check.gasd",
               f'    1. ACHIEVE "Check value":\n        POSTCONDITION: {expression}\n')
    assert_invalid(run_parser("check.gasd"), token, 8, 23)


@pytest.mark.parametrize("version", ["1.2.0", "1.2.1", None])
def test_gasd_12_versions_enforce_predicate(tmp_path, run_parser, version):
    """NT-BUG7-01."""
    write_flow(tmp_path / "check.gasd",
               '    1. ACHIEVE "Check value":\n        POSTCONDITION: output_valid\n',
               version=version)
    flags = ("--gasd-ver", "1.2") if version is None else ()
    assert_invalid(run_parser(*flags, "check.gasd"), "output_valid", 8 if version else 7, 23)
