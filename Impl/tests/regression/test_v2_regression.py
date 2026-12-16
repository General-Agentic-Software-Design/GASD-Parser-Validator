import json
import pytest
import os
import tempfile
import sys
from Impl.cli import main
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO

@pytest.fixture
def run_cli():
    def _run(args):
        stdout = StringIO()
        stderr = StringIO()
        exit_code = 0
        original_argv = sys.argv
        sys.argv = ["gasd-parser"] + args
        try:
            with redirect_stdout(stdout), redirect_stderr(stderr):
                main()
        except SystemExit as e:
            exit_code = e.code
        finally:
            sys.argv = original_argv
        return exit_code, stdout.getvalue(), stderr.getvalue()
    return _run

def create_gasd(path, content):
    with open(path, "w") as f:
        f.write(content)

@pytest.mark.parametrize("flags", [
    [],
    ["--gasd-ver", "1.2"],
], ids=["default-1.2", "explicit-1.2"])
def test_unversioned_validation_rules(run_cli, tmp_path, flags):
    """RT-V2-201 and AT-V2-120. A missing postcondition distinguishes the rule sets."""
    path = tmp_path / "unversioned.gasd"
    path.write_text(
        'CONTEXT: "Version selection"\nTARGET: "Python"\nNAMESPACE: "Test"\n'
        'TYPE T: s: String\nFLOW f():\n    1. ACHIEVE "Task"\n',
        encoding="utf-8",
    )
    exit_code, _, stderr = run_cli([str(path), "--ast-sem", *flags])
    assert exit_code == 1, stderr
    assert stderr.count("LINT-001") == 1
    assert "error[SEMANTIC LINT-001]" in stderr


@pytest.mark.parametrize("case_id, content, expected_exit, expected_warning", [
    # Compatibility fixtures supply their own historical version.
    ("COMPAT-V2-202", "VERSION 1.1\nNAMESPACE: 'Test'\nTARGET: 'Python'\nFLOW f():\n  1. ACHIEVE 'Task'\n", 0, "Warning"),
    
    # COMPAT-V2-203: Standard 1.1 INVARIANT defaults to LOCAL
    ("COMPAT-V2-203", "VERSION 1.1\nNAMESPACE: 'Test'\nTARGET: 'Python'\nINVARIANT 'Inv': true\n", 0, "Warning"),
    
    # COMPAT-V2-204: legacy ordinary validation accepts a quoted guard
    ("COMPAT-V2-204", "VERSION 1.1\nNAMESPACE: 'Test'\nTARGET: 'Python'\nFLOW f():\n  1. ACHIEVE 'T'\n  2. ENSURE 'ID generated'\n", 0, ""),
    
    # COMPAT-V2-205: Declared historical grammar
    ("COMPAT-V2-205", "VERSION 1.1\nCONTEXT: 'Test'\nNAMESPACE: 'Test'\nTARGET: 'Python'\nTYPE T: s: String\n", 0, ""),

    # COMPAT-V2-206: 1.1 Annotation without AS (Legacy support)
    ("COMPAT-V2-206", "VERSION 1.1\nNAMESPACE: 'T'\nTARGET: 'P'\n@retry(3)\nTYPE T: s: String\n", 0, ""),
])
def test_isolated_legacy_compatibility(run_cli, case_id, content, expected_exit, expected_warning):
    with tempfile.TemporaryDirectory() as tmpdir:
        file_path = os.path.join(tmpdir, f"{case_id}.gasd")
        create_gasd(file_path, content)
        args = [file_path, "--ast-sem"]
        exit_code, stdout, stderr = run_cli(args)
        assert exit_code == expected_exit, f"Failed {case_id}: exit code mismatch"
        
        combined_out = (stdout + stderr).lower()
        if expected_warning:
            assert expected_warning.lower() in combined_out, f"Failed {case_id}: missing expected warning {expected_warning}"


@pytest.mark.parametrize("case, body, code", [
    ("RT-V2-202", 'FLOW check():\n    1. ACHIEVE "Check"', "LINT-001"),
    ("RT-V2-203", 'INVARIANT "Unscoped": true', "LINT-003"),
    ("RT-V2-204", "TYPE Item:\n    value: String @min_length(1)", "LINT-011"),
])
def test_project_version_errors(run_cli, tmp_path, case, body, code):
    path = tmp_path / f"{case}.gasd"
    path.write_text('VERSION 1.2\nCONTEXT: "Regression"\nTARGET: "Python3"\n' + body + "\n", encoding="utf-8")
    status, stdout, stderr = run_cli([str(path), "--json"])
    assert status == 1 and not stdout
    errors = json.loads(stderr)["reports"][0]["errors"]
    assert [(error["code"], error["severity"]) for error in errors] == [(code, "ERROR")]


def test_authored_alias_and_typed_return(run_cli, tmp_path):
    """RT-V2-204 and RT-V2-205. Verify the exported alias, its occurrence and the return operand."""
    path = tmp_path / "typed.gasd"
    path.write_text('''VERSION 1.2
CONTEXT: "Typed field"
TARGET: "Python3"
NAMESPACE: "audit"
TYPE Item:
    value: String @min_length(1) AS VALUE_MIN
FLOW item_value(item: Item) -> String:
    1. RETURN item.value
''', encoding="utf-8")
    status, stdout, stderr = run_cli([str(path), "--json"])
    assert status == 0, stderr
    doc = json.loads(stdout)
    namespace = doc["namespaces"]["audit"]
    field = namespace["types"]["Item"]["fields"]["value"]
    annotation, = field["annotations"]
    occurrence, = [r for r in doc["source_inventory"] if r["kind"] == "annotation"]
    assert occurrence["alias"] == annotation["alias"] == "VALUE_MIN"
    assert occurrence["pointer"] == "/namespaces/audit/types/Item/fields/value/annotations/0"
    operand = namespace["flows"]["item_value"]["pipeline"][0]["targetExpression"]
    assert (operand["kind"], operand["value"], operand["type"]["baseType"]) == ("Member", "value", "String")
