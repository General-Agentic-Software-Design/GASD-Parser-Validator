import hashlib
import json
import subprocess
import sys

import pytest


HEADER = '''VERSION 1.2
CONTEXT: "Reproduce a missing semantic step reference"
TARGET: "Go"
NAMESPACE: "example.step_reference"

TYPE Receipt:
    message: String
'''

RECEIPT_FLOW = '''
FLOW make_receipt() -> Receipt:
    1. CREATE Receipt:
        message = "Hello"
    2. RETURN result_of(step 1)
'''


def run_cli(source, *flags, path="-"):
    return subprocess.run(
        [sys.executable, "-m", "Impl.cli", "--json", *flags, path],
        input=source.encode("utf-8") if source is not None else None,
        capture_output=True,
    )


def semantic_export(source):
    run = run_cli(source)
    assert run.returncode == 0, run.stderr.decode()
    return json.loads(run.stdout)


def pipeline(ast, name):
    return ast["namespaces"]["example.step_reference"]["flows"][name]["pipeline"]


def assert_reference(step, producer, expected_type, member_path=()):
    operand = step["targetExpression"]
    assert operand["kind"] == "StepReference"
    assert operand["stepNumber"] == producer["stepNumber"]
    assert operand["symbolId"] == producer["id"]
    assert operand["memberPath"] == list(member_path)
    assert operand["type"]["baseType"] == expected_type


def test_bug8_exports_typed_link_to_create_step():
    """AT-BUG8-01 and AC-SEMAST-001-12."""
    ast = semantic_export(HEADER + RECEIPT_FLOW)
    assert ast["semantic_validate"]["status"] == "PASSED"
    create, returned = pipeline(ast, "make_receipt")
    assert create["stepNumber"] == 1 and create["operation"] == "CREATE"
    assert returned["stepNumber"] == 2 and returned["operation"] == "RETURN"
    assert_reference(returned, create, "Receipt")


def test_nested_flow_steps_and_grouped_member_result():
    ast = semantic_export(HEADER + RECEIPT_FLOW + '''
TYPE Envelope:
    receipt: Receipt

FLOW read_message(input: Receipt) -> String:
    3. IF true:
        1. CREATE Envelope:
            receipt = input
        2. RETURN (result_of(STEP 1).receipt.message)
''')
    original, _ = pipeline(ast, "make_receipt")
    branch, = pipeline(ast, "read_message")
    local, returned = branch["subSteps"]
    assert_reference(returned, local, "String", ("receipt", "message"))
    assert returned["targetExpression"]["symbolId"] != original["id"]


def test_legacy_reference_to_untyped_result_does_not_inherit_flow_return_type():
    ast = semantic_export(HEADER.replace("VERSION 1.2", "VERSION 1.1") + '''
FLOW make_receipt() -> Receipt:
    1. ACHIEVE "Find existing receipt"
        POSTCONDITION: result != null
    2. RETURN result_of(step 1)
''')
    achieve, returned = pipeline(ast, "make_receipt")
    assert_reference(returned, achieve, "Any")


def test_reference_resolves_member_type_through_an_import(tmp_path):
    (tmp_path / "records.gasd").write_text('''VERSION 1.1
CONTEXT: "Shared record types"
TARGET: "Go"
NAMESPACE: "lib.records"
TYPE Receipt:
    message: String
TYPE Envelope:
    receipt: Receipt
''', encoding="utf-8")
    caller = tmp_path / "app.gasd"
    caller.write_text('''VERSION 1.1
CONTEXT: "Read a member of an imported type"
TARGET: "Go"
NAMESPACE: "example.step_reference"
IMPORT "records.gasd" AS Records
FLOW read_message() -> String:
    1. CREATE Records.Envelope:
        receipt = null
    2. RETURN result_of(step 1).receipt.message
''', encoding="utf-8")
    run = run_cli(None, path=str(caller))
    assert run.returncode == 0, run.stderr.decode()
    create, returned = pipeline(json.loads(run.stdout), "read_message")
    assert_reference(returned, create, "String", ("receipt", "message"))


def test_syntax_mode_preserves_grouped_reference_and_target_text():
    """DT-BUG8-01."""
    source = HEADER + RECEIPT_FLOW.replace("result_of(step 1)", "(result_of(step 99).message)")
    run = run_cli(source, "--no-validate")
    assert run.returncode == 0, run.stderr.decode()
    returned = json.loads(run.stdout)["flows"][0]["steps"][1]
    assert returned["target"] == "(result_of(step99).message)"
    assert returned["stepReference"]["stepNumber"] == 99
    assert returned["stepReference"]["memberPath"] == ["message"]


def test_legacy_references_preserve_dependencies_and_ordinary_operands():
    """RT-BUG8-01."""
    legacy_flow = RECEIPT_FLOW.replace("result_of(step 1)", "result_of(step 1) DEPENDS_ON STEP 1")
    source = HEADER.replace("VERSION 1.2", "VERSION 1.1") + legacy_flow + '''
FLOW quoted() -> String:
    1. RETURN "result_of(step 1)"

FLOW ordinary_call() -> String:
    1. RETURN result_of(step1)
'''
    ast = semantic_export(source)
    create, returned = pipeline(ast, "make_receipt")
    quoted, = pipeline(ast, "quoted")
    ordinary_call, = pipeline(ast, "ordinary_call")
    assert_reference(returned, create, "Receipt")
    assert returned["dependsOn"] == ["1"]
    assert quoted["targetExpression"]["kind"] == "String"
    assert quoted["targetExpression"]["value"] == '"result_of(step 1)"'
    assert ordinary_call["targetExpression"]["kind"] == "String"
    assert ordinary_call["targetExpression"]["value"] == "result_of(step1)"


def test_reference_fingerprints_across_destinations_and_targets(tmp_path):
    source = HEADER + '''
FLOW make_receipt() -> Receipt:
    1. CREATE Receipt:
        message = "Hello"
    2. CREATE Receipt:
        message = "Goodbye"
    3. RETURN result_of(step 1)
'''
    stdout_ast = semantic_export(source)
    output = tmp_path / "ast.json"
    run = run_cli(source, "--ast-output", str(output))
    assert run.returncode == 0, run.stderr.decode()
    assert run.stdout == b""
    file_bytes = output.read_bytes()
    file_ast = json.loads(file_bytes)
    assert json.loads(run.stderr)["semantic_ast_sha512"] == hashlib.sha512(file_bytes).hexdigest()
    first, _, returned = pipeline(stdout_ast, "make_receipt")
    first_in_file, _, returned_in_file = pipeline(file_ast, "make_receipt")
    assert first["id"] != first_in_file["id"]
    assert_reference(returned, first, "Receipt")
    assert_reference(returned_in_file, first_in_file, "Receipt")
    digest = "semantic_ast_content_sha512"
    assert stdout_ast["semantic_validate"][digest] == file_ast["semantic_validate"][digest]

    changed = semantic_export(source.replace("result_of(step 1)", "result_of(step 2)"))
    _, second, returned = pipeline(changed, "make_receipt")
    assert_reference(returned, second, "Receipt")
    assert changed["semantic_validate"][digest] != file_ast["semantic_validate"][digest]


@pytest.mark.parametrize(("before_return", "number", "other_flow"), [
    ('    1. LOG "existing"\n', 9, ""),
    ('    1. LOG "existing"\n', 9, '\nFLOW other():\n    9. RETURN "other"\n'),
    ('    1. LOG "existing"\n', 2, ""),
    ('    1. LOG "first"\n    1. LOG "second"\n', 1, ""),
], ids=["missing", "other-flow", "self", "ambiguous"])
def test_invalid_reference_prevents_publication(tmp_path, before_return, number, other_flow):
    """NT-BUG8-01 and AC-SEMAST-006-03."""
    source = HEADER + "\nFLOW make_receipt() -> Receipt:\n" + before_return
    return_line = source.count("\n") + 1
    source += f"    2. RETURN result_of(step {number})\n" + other_flow
    output = tmp_path / "ast.json"
    output.write_bytes(b"previous export")
    run = run_cli(source, "--ast-output", str(output))
    assert run.returncode == 1, run.stderr.decode()
    assert run.stdout == b""
    assert output.read_bytes() == b"previous export"
    report = json.loads(run.stderr)
    assert report["semantic_validate"]["status"] == "FAILED"
    assert "semantic_ast_sha512" not in report
    assert any(
        error["type"] == "SEMANTIC"
        and error["location"]["line"] == return_line
        and f"step {number}" in error["message"]
        for source_report in report["reports"]
        for error in source_report["errors"]
    )
