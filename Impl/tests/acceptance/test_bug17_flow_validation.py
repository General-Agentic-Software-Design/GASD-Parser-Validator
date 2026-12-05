import hashlib
import json
import subprocess
import sys

import pytest


HEADER = 'VERSION 1.2\nCONTEXT: "Flow audit"\nTARGET: "Python3"\nNAMESPACE: "audit"\n\n'
PRODUCE = "FLOW produce(count: Integer) -> Integer:\n    1. RETURN count\n\n"
WRITE = "FLOW write_file(path: String) -> Integer:\n    1. RETURN 1\n\n"


def source_file(tmp_path, body):
    source = tmp_path / "audit.gasd"
    source.write_text(HEADER + body, encoding="utf-8")
    return source


def parser(source, *args):
    return subprocess.run(
        [sys.executable, "-m", "Impl.cli", *args, str(source)],
        capture_output=True,
        check=False,
    )


def export(source, *args):
    run = parser(source, "--ast-sem", "--ast-combine", "--json", *args)
    report = json.loads(run.stderr)
    assert run.returncode == 0, report
    ast = json.loads(run.stdout)
    assert ast["semantic_validate"]["status"] == "PASSED"
    assert report["semantic_ast_sha512"] == hashlib.sha512(run.stdout).hexdigest()
    return ast


def pipeline(ast, name="run"):
    return ast["namespaces"]["audit"]["flows"][name]["pipeline"]


# NT-BUG17-001, NT-BUG17-002
@pytest.mark.parametrize("mode", [(), ("--strict",)], ids=["default", "strict"])
@pytest.mark.parametrize(
    ("body", "code", "token"),
    [
        ("    1. RETURN missing()\n", "UnresolvedOperation", "missing"),
        ('    1. RETURN produce("wrong")\n', "OperationArgumentMismatch", "produce"),
        ("    1. RETURN produce()\n", "OperationArgumentMismatch", "produce"),
        ("    1. APPLY STRATEGY missing(input)\n    2. RETURN input\n",
         "UnresolvedOperation", "missing"),
        ("    1. IF undeclared == 1:\n        RETURN 1\n    2. RETURN 2\n",
         "UnresolvedPredicateReference", "undeclared"),
        ('    1. ENSURE "text" > 1 OTHERWISE RETURN 2\n    2. RETURN 3\n',
         "GuardTypeMismatch", '"text"'),
        ("    1. IF input:\n        RETURN 1\n    2. RETURN 2\n",
         "GuardTypeMismatch", "input"),
        ('    1. IF input == 1:\n        2. ACHIEVE "count"\n'
         "            POSTCONDITION: result IS Integer\n    3. RETURN result_of(step 2)\n",
         "UnresolvedStepReference", "result_of"),
        ('    1. RETURN result_of(step 2)\n    2. ACHIEVE "late count"\n'
         "        POSTCONDITION: result IS Integer\n",
         "UnresolvedStepReference", "result_of"),
        ('    1. RETURN "null"\n', "ReturnTypeMismatch", '"null"'),
    ],
)
def test_invalid_flow_preserves_previous_export(tmp_path, mode, body, code, token):
    source = source_file(tmp_path, PRODUCE + "FLOW run(input: Integer) -> Integer:\n" + body)
    assert parser(source, *mode).returncode == 1
    destination = tmp_path / "ast.json"
    destination.write_bytes(b"previous artifact")
    run = parser(source, *mode, "--ast-sem", "--json", "--ast-output", str(destination))
    assert run.returncode == 1
    assert run.stdout == b""
    assert destination.read_bytes() == b"previous artifact"
    report = json.loads(run.stderr)
    assert report["semantic_validate"]["status"] == "FAILED"
    lines = source.read_text(encoding="utf-8").splitlines()
    issues = [error for item in report["reports"] for error in item["errors"]]
    assert any(
        error["code"] == code
        and token in lines[error["location"]["line"] - 1]
        and error["location"]["column"] >= 0
        for error in issues
    ), issues


# AT-BUG17-001, DT-BUG17-001
@pytest.mark.parametrize("mode", [(), ("--strict",)], ids=["default", "strict"])
def test_typed_guards_calls_and_branch_exports(tmp_path, mode):
    source = source_file(tmp_path, PRODUCE + """FLOW run(input: Integer) -> Integer:
    1. IF input > 1:
        2. ACHIEVE "count"
            POSTCONDITION: result IS Integer
        3. RETURN result_of(step 2)
    4. ENSURE input != 0 OTHERWISE RETURN 2
    5. RETURN produce(input)
""")
    assert parser(source, *mode).returncode == 0
    ast = export(source, *mode)
    guard_step, ensure_step, call_step = pipeline(ast)
    for step, operator, literal in [(guard_step, ">", 1), (ensure_step, "!=", 0)]:
        (guard,) = step["conditionNodes"]
        assert guard["operator"] == operator
        assert guard["type"]["baseType"] == "Boolean"
        assert (guard["left"]["kind"], guard["left"]["value"]) == ("Reference", "input")
        assert guard["left"]["type"]["baseType"] == "Integer"
        assert (guard["right"]["kind"], guard["right"]["value"]) == ("Integer", literal)
        for operand, spelling in [(guard["left"], "input"), (guard["right"], str(literal))]:
            location = operand["sourceMap"]
            line = source.read_text(encoding="utf-8").splitlines()[location["startLine"] - 1]
            assert line[location["startCol"]:].startswith(spelling)
    producer, branch_return = guard_step["subSteps"]
    reference = branch_return["targetExpression"]
    assert (reference["kind"], reference["stepNumber"], reference["symbolId"]) == (
        "StepReference", 2, producer["id"]
    )
    assert ensure_step["otherwisePath"]["targetExpression"]["value"] == 2
    call = call_step["targetExpression"]
    assert (call["kind"], call["callee"], call["type"]["baseType"]) == (
        "Call", "audit.produce", "Integer"
    )
    assert call["arguments"][0]["type"]["baseType"] == "Integer"


# DT-BUG17-002, NT-BUG17-002
@pytest.mark.parametrize("mode", [(), ("--strict",)], ids=["default", "strict"])
@pytest.mark.parametrize(("body", "valid"), [
    ("    1. IF path == null:\n        RETURN 0\n    2. RETURN write_file(path)\n", True),
    ("    1. IF null != path:\n        RETURN write_file(path)\n    2. RETURN 0\n", True),
    ("    1. ENSURE path != null OTHERWISE RETURN 0\n    2. RETURN write_file(path)\n", True),
    ("    1. IF path != null:\n        LOG \"present\"\n    ELSE:\n        THROW Missing\n"
     "    2. RETURN write_file(path)\n", True),
    ("    1. RETURN write_file(path)\n", False),
    ("    1. IF path == null:\n        RETURN write_file(path)\n    2. RETURN 0\n", False),
    ("    1. IF path == null:\n        LOG \"missing\"\n    2. RETURN write_file(path)\n", False),
])
def test_optional_refinement_respects_continuing_paths(tmp_path, mode, body, valid):
    source = source_file(tmp_path, WRITE + "FLOW run(path: Optional<String>) -> Integer:\n" + body)
    if valid:
        ast = export(source, *mode)
        def calls(steps):
            for step in steps:
                expression = step.get("targetExpression") or {}
                if expression.get("kind") == "Call":
                    yield expression
                yield from calls(step.get("subSteps") or [])
        (call,) = calls(pipeline(ast))
        assert call["callee"] == "audit.write_file"
        assert call["arguments"][0]["type"]["baseType"] == "String"
    else:
        run = parser(source, *mode, "--ast-sem", "--json")
        assert run.returncode == 1
        assert run.stdout == b""
        assert b"OperationArgumentMismatch" in run.stderr


# DT-BUG17-002
def test_optional_member_path_is_refined(tmp_path):
    source = source_file(tmp_path, WRITE + """TYPE Request:
    path: Optional<String>

FLOW run(request: Request) -> Integer:
    1. IF request.path == null:
        RETURN 0
    2. RETURN write_file(request.path)
""")
    call = pipeline(export(source, "--strict"))[1]["targetExpression"]
    assert call["arguments"][0]["type"]["baseType"] == "String"


# AT-BUG17-002
@pytest.mark.parametrize("mode", [(), ("--strict",)], ids=["default", "strict"])
def test_return_values_keep_validated_types(tmp_path, mode):
    source = source_file(tmp_path, PRODUCE + """FLOW literal() -> Integer:
    1. RETURN 42

FLOW absent() -> Optional<Integer>:
    1. RETURN null

FLOW text() -> String:
    1. RETURN "null"
""")
    ast = export(source, *mode)
    for flow, kind, base, value in [
        ("literal", "Integer", "Integer", 42),
        ("produce", "Reference", "Integer", "count"),
        ("absent", "Null", "Null", None),
        ("text", "String", "String", "null"),
    ]:
        expression = pipeline(ast, flow)[0]["targetExpression"]
        assert (expression["kind"], expression["type"]["baseType"], expression.get("value")) == (
            kind, base, value
        )
        assert "sourceMap" in expression


# RT-BUG17-001
def test_call_argument_fingerprint_uses_stable_producer_identity(tmp_path):
    body = PRODUCE + """FLOW run() -> Integer:
    1. ACHIEVE "first"
        POSTCONDITION: result IS Integer
    2. ACHIEVE "second"
        POSTCONDITION: result IS Integer
    3. RETURN produce(result_of(step {producer}))
"""
    source = source_file(tmp_path, body.format(producer=1))
    first = export(source, "--strict")
    second = export(source, "--strict")
    changed = export(source_file(tmp_path, body.format(producer=2)), "--strict")
    first_ref = pipeline(first)[2]["targetExpression"]["arguments"][0]
    second_ref = pipeline(second)[2]["targetExpression"]["arguments"][0]
    assert first_ref["symbolId"] != second_ref["symbolId"]
    key = "semantic_ast_content_sha512"
    assert first["semantic_validate"][key] == second["semantic_validate"][key]
    assert first["semantic_validate"][key] != changed["semantic_validate"][key]


# AT-BUG17-002, AT-BUG17-003, NT-BUG17-003
def test_parameter_annotation_dialect(tmp_path):
    body = """COMPONENT Worker:
    INTERFACE:
        lookup(path: String @optional AS OPT_METHOD) -> String

FLOW run(path: String @optional AS OPT_FLOW) -> Integer:
    1. RETURN 0
"""
    source = source_file(tmp_path, body)
    ast = export(source)
    aliases = {
        item["alias"] for item in ast["source_inventory"]
        if item["kind"] == "annotation" and "/inputs/" in item["pointer"]
    }
    assert aliases == {"OPT_METHOD", "OPT_FLOW"}
    assert "parameter-annotation" in json.dumps(ast)
    run = parser(source, "--strict", "--ast-sem", "--json")
    assert run.returncode == 1
    errors = [
        error for item in json.loads(run.stderr)["reports"] for error in item["errors"]
        if error["code"] == "UnsupportedParameterAnnotation"
    ]
    expected = {
        (line_no, line.index("@optional"))
        for line_no, line in enumerate((HEADER + body).splitlines(), 1)
        if "@optional" in line
    }
    assert {(error["location"]["line"], error["location"]["column"]) for error in errors} == expected

    control = body.replace("String @optional AS OPT_METHOD", "Optional<String>")
    control = control.replace("String @optional AS OPT_FLOW", "Optional<String>")
    ast = export(source_file(tmp_path, control), "--strict")
    assert not any(item["kind"] == "annotation" for item in ast["source_inventory"])
