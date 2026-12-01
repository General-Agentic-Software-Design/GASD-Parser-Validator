"""Executable acceptance, regression, and negative scenarios for BUG-15."""

import json
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[3]
HEADER = 'VERSION 1.2\nCONTEXT: "BUG-15 scenario"\nTARGET: "Python3"\n'


def invoke(source, *options):
    return subprocess.run(
        [sys.executable, "-m", "Impl.cli", "--ast-sem", *options, str(source)],
        cwd=ROOT, capture_output=True, text=True,
    )


def assert_rejected(source, code, destination):
    ordinary = invoke(source)
    assert ordinary.returncode == 1, ordinary.stderr
    assert code in ordinary.stderr, ordinary.stderr
    destination.write_bytes(b"previous AST")
    exported = invoke(source, "--ast-combine", "--json", "--ast-output", str(destination))
    assert exported.returncode == 1, exported.stderr
    assert exported.stdout == ""
    report = json.loads(exported.stderr)
    errors = [error for item in report["reports"] for error in item["errors"]]
    assert any(error.get("code") == code and error["location"]["line"] > 0 for error in errors), report
    assert destination.read_bytes() == b"previous AST"


@pytest.mark.parametrize(("body", "code"), [
    ("FLOW f() -> Integer:\n    1. RETURN result\n", "UnresolvedReturnOperand"),
    ("FLOW f() -> Integer:\n    1. RETURN exit_code\n", "UnresolvedReturnOperand"),
    ("FLOW f() -> Integer:\n    1. RETURN\n", "MissingReturnOperand"),
    ('FLOW f() -> List<String>:\n    1. RETURN "List of errors"\n', "ReturnTypeMismatch"),
    ('FLOW f() -> List<String>:\n    1. RETURN (("List of errors"))\n', "ReturnTypeMismatch"),
    ("FLOW f(value: String) -> Integer:\n    1. RETURN value\n", "ReturnTypeMismatch"),
    ('FLOW f() -> Integer:\n    1. ACHIEVE "Read":\n        POSTCONDITION: "Read completed"\n'
     '    2. RETURN result\n', "MissingStepResultType"),
    ('FLOW f(ready: Boolean) -> Integer:\n    1. IF ready == true:\n'
     '        ACHIEVE "Read":\n            POSTCONDITION: result IS Integer\n'
     '    2. RETURN result\n', "UnresolvedReturnOperand"),
    ('INVARIANT GLOBAL: "Exported paths are relative"\n', "MissingInvariantEnforcement"),
    ('FLOW f(value: String) -> Integer:\n    1. MATCH value:\n'
     '        "one" -> LOG "Matched"\n    2. RETURN 0\n', "NonExhaustiveMatch"),
    ('TYPE Record:\n    value: String\n    sourceFile: String\n\nFLOW f(value: String) -> Record:\n'
     '    1. CREATE Record:\n        value = value\n    2. RETURN result_of(step 1)\n', "MissingCreateField"),
])
def test_invalid_design_is_rejected_in_both_modes(tmp_path, body, code):
    source = tmp_path / "invalid.gasd"
    source.write_text(HEADER + body, encoding="utf-8")
    assert_rejected(source, code, tmp_path / "ast.json")


@pytest.mark.parametrize("header", [
    'VERSION 1.2\nNAMESPACE: "bug15.headers"\nCONTEXT: "Headers"\nTARGET: "Python3"\n',
    'VERSION 1.2\nCONTEXT: "Headers"\n',
])
def test_header_requires_context_then_target(tmp_path, header):
    source = tmp_path / "headers.gasd"
    source.write_text(header + "TYPE Data: value: String\n", encoding="utf-8")
    assert_rejected(source, "HeaderOrder", tmp_path / "ast.json")


def test_import_contracts_cover_actual_providers(tmp_path):
    for provider in ("First", "Second"):
        (tmp_path / f"{provider}.gasd").write_text(
            HEADER + f'NAMESPACE: "audit.{provider.lower()}"\nCOMPONENT {provider}:\n'
            '    INTERFACE:\n        get() -> Integer\n', encoding="utf-8",
        )
    contract = '    OUTPUT: Integer\n    BEHAVIORS:\n        CASE valid:\n            POSTCONDITION: result == 1\n'
    source = tmp_path / "importer.gasd"
    incomplete = HEADER + 'IMPORT "First.gasd" AS A\nIMPORT "Second.gasd" AS B\n\nCONTRACT A.First.get:\n' + contract
    source.write_text(incomplete, encoding="utf-8")
    assert_rejected(source, "LINT-002", tmp_path / "ast.json")
    source.write_text(incomplete + '\nCONTRACT B.Second.get:\n' + contract, encoding="utf-8")
    result = invoke(source)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("operand_text", ["result", "(result)"])
def test_implicit_branch_result_exports_link_to_unnumbered_producer(tmp_path, operand_text):
    source = tmp_path / "branch.gasd"
    source.write_text(HEADER + f'''
STRATEGY read_number:
    ALGORITHM: "Produce an integer"
    OUTPUT: Integer

FLOW lookup(key: String) -> Integer:
    1. IF key == "input":
        APPLY STRATEGY read_number()
            POSTCONDITION: result IS Integer
        RETURN {operand_text}
    2. RETURN 0
''', encoding="utf-8")
    ordinary = invoke(source)
    assert ordinary.returncode == 0, ordinary.stderr
    result = invoke(source, "--ast-combine", "--json")
    assert result.returncode == 0, result.stderr
    ast = json.loads(result.stdout)
    flow = ast["namespaces"]["global"]["flows"]["lookup"]
    producer, returned = flow["pipeline"][0]["subSteps"]
    operand = returned["targetExpression"]
    assert operand["kind"] == "StepReference"
    assert operand["type"]["baseType"] == "Integer"
    assert operand["symbolId"] == producer["id"]
    assert operand["stepNumber"] == producer["stepNumber"] > 2
    assert producer["inferredStepNumber"] is True
    assert producer["stepId"] == "1"
    assert any(item["line"] == 11 and item["owner"] == "global.lookup.step[1].then[1]"
               for item in ast["source_inventory"])
    assert returned["sourceMap"]["startLine"] == 13


def test_compatible_returns_and_structural_checks(tmp_path):
    source = tmp_path / "valid.gasd"
    source.write_text(HEADER + '''
// The export writer enforces relative paths.
INVARIANT GLOBAL: "Exported paths are relative"

TYPE Record:
    value: String
    label: String @default("fallback") AS DEFAULT_LABEL
    path: Optional<String>

FLOW construct(value: String) -> Record:
    1. CREATE Record:
        value = value
    2. RETURN result_of(step 1)

FLOW payload(result: String) -> Optional<String>:
    1. RETURN result

FLOW absent() -> Optional<String>:
    1. RETURN null

FLOW choose(flag: Boolean) -> Integer:
    1. MATCH flag:
        true -> RETURN 1
        false -> RETURN 0

FLOW keep_reachable(value: String) -> Integer:
    1. MATCH value:
        "first" -> RETURN 1
        DEFAULT -> LOG "Other path"
    2. RETURN 0
''', encoding="utf-8")
    result = invoke(source, "--json")
    assert result.returncode == 0, result.stderr
    ast = json.loads(result.stdout)
    flows = ast["namespaces"]["global"]["flows"]
    explicit = flows["construct"]["pipeline"][1]["targetExpression"]
    assert explicit["stepNumber"] == 1
    assert explicit["kind"] == "StepReference"
    assert flows["payload"]["pipeline"][0]["targetExpression"]["value"] == "result"


def test_legacy_and_syntax_only_modes_keep_return_text(tmp_path):
    source = tmp_path / "legacy.gasd"
    body = 'FLOW legacy() -> Integer:\n    1. RETURN "descriptive legacy return"\n'
    source.write_text(HEADER.replace("VERSION 1.2", "VERSION 1.1") + body, encoding="utf-8")
    result = invoke(source)
    assert result.returncode == 0, result.stderr
    source.write_text(HEADER + body, encoding="utf-8")
    result = invoke(source, "--no-validate")
    assert result.returncode == 0, result.stderr
