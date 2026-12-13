import hashlib
import json
import subprocess
import sys

import pytest


NAMESPACE = "example.return_check"
HEADER = f'''VERSION 1.2
CONTEXT: "Verify step result return types"
TARGET: "Go"
NAMESPACE: "{NAMESPACE}"

'''
UNTYPED = '''FLOW f() -> Void:
    1. ACHIEVE "Print help"
        POSTCONDITION: result != null
    2. RETURN result_of(step 1)
'''
CREATE_RECEIPT = '''TYPE Receipt:
    message: String

FLOW f() -> Void:
    1. CREATE Receipt:
        message = "Hello"
    2. RETURN result_of(step 1)
'''
GUARD = '    1. ENSURE ready == true OTHERWISE THROW InputError("AST_EMPTY")\n'
GUARD_RETURN = "FLOW f(ready: Boolean) -> Any:\n" + GUARD + "    2. RETURN result_of(step 1)\n"
GUARDED_RESULT = "FLOW f(ready: Boolean) -> Any:\n" + GUARD + '''    2. ACHIEVE "Produce a value" DEPENDS_ON STEP 1
        POSTCONDITION: result != null
    3. RETURN result_of(step 2)
'''


def run_cli(source, *flags, path="-"):
    return subprocess.run(
        [sys.executable, "-m", "Impl.cli", "--json", *flags, str(path)],
        input=source, capture_output=True, text=True,
    )


def flow(ast):
    return ast["namespaces"][NAMESPACE]["flows"]["f"]


def operand(ast):
    producer, returned = flow(ast)["pipeline"]
    reference = returned["targetExpression"]
    assert reference["kind"] == "StepReference"
    assert reference["symbolId"] == producer["id"]
    assert reference["stepNumber"] == producer["stepNumber"] == 1
    return reference


def passed_ast(run):
    assert run.returncode == 0, run.stderr
    ast = json.loads(run.stdout)
    assert ast["semantic_validate"]["status"] == "PASSED"
    return ast


def export_error(run):
    assert run.returncode == 1, run.stderr
    assert not run.stdout
    report = json.loads(run.stderr)
    assert report["semantic_validate"]["status"] == "FAILED"
    assert "semantic_ast_sha512" not in report
    errors = [error for item in report["reports"] for error in item["errors"]]
    error, = errors
    assert error["severity"] == "ERROR"
    return error


def return_error(run, source):
    error = export_error(run)
    return_line, = (line for line in source.splitlines() if "RETURN result_of" in line)
    assert error["location"]["line"] == source.splitlines().index(return_line) + 1
    assert error["location"]["column"] == len(return_line) - len(return_line.lstrip())
    return error


def assert_guard_return_error(run, source, step_number):
    error = return_error(run, source)
    assert error["code"] == "StepHasNoResult"
    assert f"step {step_number}" in error["message"] and "ENSURE" in error["message"]


@pytest.mark.parametrize("predicate", ["result IS Void", "\n            result IS Void"])
def test_achieve_whole_result_assertion_supplies_void_type(predicate):
    """AT-BUG10-01: Inline and indented type evidence."""
    ast = passed_ast(run_cli(HEADER + UNTYPED.replace("result != null", predicate)))
    assert operand(ast)["type"]["baseType"] == flow(ast)["output"]["baseType"] == "Void"


def test_apply_whole_result_assertion_supplies_type():
    """AT-BUG10-01: Read evidence from a producer with an APPLY action."""
    source = HEADER + '''STRATEGY generate_code:
    ALGORITHM: "Generate code from source"
    INPUT: source: String
    OUTPUT: Any

FLOW f(source: String) -> String:
    1. APPLY generate_code TO source
        POSTCONDITION: result IS String
    2. RETURN result_of(step 1)
'''
    assert operand(passed_ast(run_cli(source)))["type"]["baseType"] == "String"


def test_result_success_payload_retains_generic_arguments():
    """AT-BUG10-01: Result success wrapping and equivalent assertions."""
    source = HEADER + '''FLOW f() -> Result<List<String>>:
    1. ACHIEVE "Get names"
        POSTCONDITION:
            result IS Any
            result IS List<String>
            result IS List<String>
    2. RETURN result_of(step 1)
'''
    ast = passed_ast(run_cli(source))
    result_type = operand(ast)["type"]
    assert result_type["baseType"] == "List"
    assert [arg["baseType"] for arg in result_type["args"]] == ["String"]
    assert flow(ast)["output"]["baseType"] == "Result"


def test_declared_dynamic_generic_argument_accepts_any():
    """AT-BUG10-01: Evidence is required at concrete output positions."""
    source = HEADER + UNTYPED.replace("-> Void", "-> List<Any>").replace(
        "result != null", "result IS List<Any>",
    )
    result_type = operand(passed_ast(run_cli(source)))["type"]
    assert result_type["baseType"] == "List"
    assert [arg["baseType"] for arg in result_type["args"]] == ["Any"]


def test_equivalent_literal_type_assertions_accept_both_quote_styles():
    """AT-BUG10-01: Compare equivalent literal types by their values."""
    source = HEADER + '''FLOW f() -> "READY":
    1. ACHIEVE "Get the status"
        POSTCONDITION:
            result IS "READY"
            result IS 'READY'
    2. RETURN result_of(step 1)
'''
    assert operand(passed_ast(run_cli(source)))["type"]["baseType"] == "literal"


def imported_source(tmp_path, flow_source):
    library = '''VERSION 1.1
CONTEXT: "Imported types"
TARGET: "Go"
NAMESPACE: "{namespace}"

TYPE Receipt:
    message: String

TYPE Envelope:
    receipt: Receipt
'''
    for name in ("first", "second"):
        (tmp_path / f"{name}.gasd").write_text(library.format(namespace=name))
    source = (
        HEADER.replace("VERSION 1.2", "VERSION 1.1")
        + 'IMPORT "first.gasd" AS A\nIMPORT "second.gasd" AS B\n\n'
        + flow_source
    )
    path = tmp_path / "main.gasd"
    path.write_text(source)
    return source, path


def test_projects_fields_from_an_imported_asserted_type(tmp_path):
    """DT-BUG10-01: An asserted alias resolves transitively along the member path."""
    _, path = imported_source(tmp_path, '''FLOW f() -> String:
    1. ACHIEVE "Get an envelope"
        POSTCONDITION: result IS A.Envelope
    2. RETURN (result_of(step 1).receipt.message)
''')
    reference = operand(passed_ast(run_cli(None, path=path)))
    assert reference["memberPath"] == ["receipt", "message"]
    assert reference["type"]["baseType"] == "String"


def test_typed_return_matches_across_export_destinations(tmp_path):
    """DT-BUG10-01: Preserve the typed reference and source-checked export."""
    source = HEADER + UNTYPED.replace("result != null", "result IS Void")
    stdout_ast = passed_ast(run_cli(source))
    path = tmp_path / "ast.json"
    run = run_cli(source, "--ast-output", str(path))
    assert run.returncode == 0 and not run.stdout, run.stderr
    delivered = path.read_bytes()
    file_ast = json.loads(delivered)
    report = json.loads(run.stderr)
    assert operand(file_ast)["type"] == operand(stdout_ast)["type"]
    assert operand(file_ast)["type"]["baseType"] == "Void"
    assert file_ast["semantic_validate"]["semantic_ast_content_sha512"] == (
        stdout_ast["semantic_validate"]["semantic_ast_content_sha512"]
    )
    assert report["semantic_ast_sha512"] == hashlib.sha512(delivered).hexdigest()


def test_legacy_unknown_result_exports_as_any():
    """RT-BUG10-01: Preserve legacy step references."""
    source = HEADER.replace("VERSION 1.2", "VERSION 1.1") + UNTYPED
    ast = passed_ast(run_cli(source))
    assert operand(ast)["type"]["baseType"] == "Any"


@pytest.mark.parametrize("body", [
    UNTYPED.replace("-> Void", "-> Any"),
    UNTYPED.replace(" -> Void", ""),
    GUARDED_RESULT,
], ids=["declared-any", "no-output", "guard-dependency"])
def test_untyped_returns_validate_but_block_semantic_export(body):
    """RT-BUG10-01, RT-BUG12-01 and BUG-21: Only export requires concrete evidence."""
    source = HEADER + body
    ordinary = subprocess.run(
        [sys.executable, "-m", "Impl.cli", "-"], input=source, capture_output=True, text=True,
    )
    assert ordinary.returncode == 0, ordinary.stderr
    error = export_error(run_cli(source))
    assert error["code"] == "MissingObservationType"
    assert error["location"]["line"] == len(source.splitlines())
    assert error["location"]["column"] == source.splitlines()[-1].index("result_of")
    assert error["context"] == f"Producer at line {len(source.splitlines()) - 2}, column 4"


@pytest.mark.parametrize("producer", [
    GUARD,
    '    1. ENSURE ready == true\n        OTHERWISE THROW InputError("AST_EMPTY")\n',
    GUARD + '        POSTCONDITION: result IS Boolean\n',
], ids=["inline", "block", "with-assertion"])
def test_return_of_guard_blocks_combined_ast_export(tmp_path, producer):
    source = HEADER + "FLOW f(ready: Boolean) -> Any:\n" + producer + "    2. RETURN result_of(step 1)\n"
    source_path = tmp_path / "component_design.gasd"
    source_path.write_text(source)
    output = tmp_path / "ast.json"
    output.write_bytes(b"previous export")

    run = run_cli(None, "--ast-sem", "--ast-combine", "--ast-output", str(output), path=source_path)

    assert_guard_return_error(run, source, 1)
    assert output.read_bytes() == b"previous export"


@pytest.mark.parametrize("file_output", [False, True], ids=["stdout", "file"])
def test_guard_return_publishes_no_ast(tmp_path, file_output):
    """AT-BUG12-01: A guard result blocks publication at either destination."""
    source = HEADER + GUARD_RETURN
    source_path = tmp_path / "input.gasd"
    source_path.write_text(source)
    output = tmp_path / "ast.json"
    flags = ("--ast-output", str(output)) if file_output else ()

    run = run_cli(None, "--ast-sem", "--ast-combine", *flags, path=source_path)

    assert_guard_return_error(run, source, 1)
    assert not output.exists()


@pytest.mark.parametrize(("version", "output_type", "postcondition"), [
    ("1.2", " -> Boolean", "        POSTCONDITION: result IS Boolean\n"),
    ("1.2", "", ""),
    ("1.1", " -> Any", ""),
], ids=["typed-assertion", "undeclared-output", "gasd-1.1"])
def test_guard_return_rejected_independent_of_flow_output(tmp_path, version, output_type, postcondition):
    """NT-BUG12-01: Validation rejects the guard before considering types."""
    source = (
        HEADER.replace("VERSION 1.2", f"VERSION {version}")
        + f"FLOW f(ready: Boolean){output_type}:\n"
        + GUARD + postcondition + "    2. RETURN result_of(step 1)\n"
    )
    output = tmp_path / "ast.json"
    output.write_bytes(b"previous export")

    assert_guard_return_error(run_cli(source, "--ast-output", str(output)), source, 1)
    assert output.read_bytes() == b"previous export"


def test_nested_guard_return_rejected_before_member_resolution():
    """DT-BUG12-01: Even an asserted record type supplies no guard result."""
    source = HEADER + '''TYPE Receipt:
    message: String

FLOW f(ready: Boolean) -> String:
    1. IF ready == true:
        2. ENSURE ready == true OTHERWISE THROW InputError("AST_EMPTY")
            POSTCONDITION: result IS Receipt
        3. RETURN result_of(step 2).message
    4. THROW InputError("NOT_READY")
'''
    assert_guard_return_error(run_cli(source), source, 2)


def test_guard_is_valid_dependency_for_typed_result():
    """RT-BUG12-01: A producer can depend on a guard in an Any flow."""
    source = HEADER + GUARDED_RESULT.replace("result != null", "result IS String")
    _, producer, returned = flow(passed_ast(run_cli(source)))["pipeline"]
    assert producer["dependsOn"] == ["1"]
    reference = returned["targetExpression"]
    assert reference["kind"] == "StepReference"
    assert reference["stepNumber"] == 2
    assert reference["symbolId"] == producer["id"]
    assert reference["type"]["baseType"] == "String"


def test_syntax_only_preserves_authored_guard_return():
    """RT-BUG12-01: The authored operand remains available in the syntax AST."""
    run = run_cli(HEADER + GUARD_RETURN, "--no-validate")
    assert run.returncode == 0, run.stderr
    ast = json.loads(run.stdout)
    assert "semantic_validate" not in ast
    returned = ast["flows"][0]["steps"][-1]
    assert returned["target"] == "result_of(step1)"
    assert returned["stepReference"]["stepNumber"] == 1


def test_combined_ast_rejects_unresolved_result_for_any_output(tmp_path):
    source_path = tmp_path / "component_design.gasd"
    source_path.write_text(HEADER + UNTYPED.replace("-> Void", "-> Any"))
    output = tmp_path / "ast.json"
    output.write_bytes(b"previous export")

    run = run_cli(None, "--ast-sem", "--ast-combine", "--ast-output", str(output), path=source_path)

    assert export_error(run)["code"] == "MissingObservationType"
    assert output.read_bytes() == b"previous export"


def test_flow_without_declared_output_keeps_resolved_producer_type():
    """RT-BUG10-01: Preserve flows without an output declaration."""
    ast = passed_ast(run_cli(HEADER + CREATE_RECEIPT.replace(" -> Void", "")))
    assert operand(ast)["type"]["baseType"] == "Receipt"


@pytest.mark.parametrize("body", [CREATE_RECEIPT, UNTYPED], ids=["mismatch", "missing"])
def test_syntax_only_skips_return_type_validation(body):
    """RT-BUG10-01: Syntax exports retain the authored operand."""
    run = run_cli(HEADER + body, "--no-validate")
    assert run.returncode == 0, run.stderr
    ast = json.loads(run.stdout)
    assert "semantic_validate" not in ast
    assert ast["flows"][0]["steps"][-1]["stepReference"]["stepNumber"] == 1


@pytest.mark.parametrize("body, actual, expected", [
    (CREATE_RECEIPT, "Receipt", "Void"),
    (CREATE_RECEIPT.replace("    2. RETURN", "    2. IF true:\n        3. RETURN"), "Receipt", "Void"),
    (UNTYPED.replace("-> Void", "-> List<String>").replace("result != null", "result IS List<Integer>"),
     "List<Integer>", "List<String>"),
])
def test_incompatible_return_blocks_validated_export(tmp_path, body, actual, expected):
    """NT-BUG10-01: Check concrete nominal and generic mismatches at the RETURN."""
    source = HEADER + body
    path = tmp_path / "ast.json"
    path.write_bytes(b"previous export")
    error = return_error(run_cli(source, "--ast-output", str(path)), source)
    assert error["code"] == "ReturnTypeMismatch"
    assert actual in error["message"] and expected in error["message"]
    assert path.read_bytes() == b"previous export"


def test_same_short_name_in_distinct_namespaces_is_incompatible(tmp_path):
    """NT-BUG10-01: Compare the producer and flow output by resolved type identity."""
    source, path = imported_source(tmp_path, '''FLOW f() -> A.Receipt:
    1. ACHIEVE "Get a receipt"
        POSTCONDITION: result IS B.Receipt
    2. RETURN result_of(step 1)
''')
    error = return_error(run_cli(None, path=path), source)
    assert error["code"] == "ReturnTypeMismatch"
    assert "first.Receipt" in error["message"] and "second.Receipt" in error["message"]


@pytest.mark.parametrize("predicate, names", [
    ("\n            result IS Void\n            result IS String", ("Void", "String")),
    ("result IS MissingType", ("MissingType",)),
])
def test_invalid_producer_assertion_is_reported_at_evidence(predicate, names):
    """NT-BUG10-01 and BUG-20: Locate the conflicting or unresolved type evidence."""
    source = HEADER + UNTYPED.replace("result != null", predicate)
    run = run_cli(source)
    assert run.returncode == 1 and not run.stdout
    report = json.loads(run.stderr)
    error, = report["reports"][0]["errors"]
    assert error["code"] == "InvalidStepResultType"
    line = source.splitlines()[error["location"]["line"] - 1]
    assert line[error["location"]["column"]:error["location"]["endColumn"]] == names[-1]
    assert all(name in error["message"] for name in names)


@pytest.mark.parametrize("body", [
    UNTYPED,
    UNTYPED.replace("result != null", "result.message IS String"),
    UNTYPED.replace("result != null", "result IS Any"),
    UNTYPED.replace("-> Void", "-> List<String>").replace("result != null", "result IS List<Any>"),
], ids=["non-null", "field-predicate", "any", "unknown-generic-argument"])
def test_standard_validation_requires_type_evidence_for_concrete_returns(body):
    """NT-BUG10-01: Ordinary validation reports missing evidence at the RETURN."""
    source = HEADER + body
    error = return_error(run_cli(source), source)
    assert error["code"] == "MissingStepResultType"
    assert "result IS T" in error["message"]


def test_quoted_assertion_is_rejected_as_return_type_evidence():
    source = HEADER + UNTYPED.replace("result != null", '"result IS Void"')
    run = run_cli(source)
    assert run.returncode == 1 and not run.stdout, run.stderr
    report = json.loads(run.stderr)
    errors = report["reports"][0]["errors"]
    assert {error["code"] for error in errors} == {"QuotedStepPostcondition", "MissingStepResultType"}


def test_standard_combined_export_preserves_previous_ast_on_missing_type(tmp_path):
    """NT-BUG10-01: Catch the original example with the standard command."""
    source = tmp_path / "component_design.gasd"
    source.write_text(HEADER + UNTYPED)
    path = tmp_path / "ast.json"
    path.write_bytes(b"previous export")
    run = subprocess.run(
        [sys.executable, "-m", "Impl.cli", "--ast-sem", "--ast-combine", "--ast-output", str(path), str(source)],
        capture_output=True, text=True,
    )
    assert run.returncode == 1 and not run.stdout, run.stderr
    assert "MissingStepResultType" in run.stderr
    assert "component_design.gasd:9:4" in run.stderr
    assert path.read_bytes() == b"previous export"
