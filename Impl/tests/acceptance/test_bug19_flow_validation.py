import hashlib
import json
import subprocess
import sys

import pytest


HEADER = 'VERSION 1.2\nCONTEXT: "BUG-19 parser regression"\nTARGET: "go-lang"\nNAMESPACE: "audit"\n\n'
ACHIEVE = '    1. ACHIEVE "Produce a Boolean"\n        POSTCONDITION: result == true\n'
PARTIAL_IF = '    1. IF flag:\n        2. RETURN true\n'
PARTIAL_ENSURE = '    1. ENSURE flag OTHERWISE RETURN false\n'
AMBIGUOUS = '''FLOW check() -> Boolean:
    1. ACHIEVE "First candidate"
        POSTCONDITION: result == true
    1. ACHIEVE "Second candidate"
        POSTCONDITION: result == true
    2. ACHIEVE "Consumer" DEPENDS_ON STEP 1
        POSTCONDITION: result == true
    3. RETURN true
'''
UNIQUE = (AMBIGUOUS.replace('1. ACHIEVE "Second', '2. ACHIEVE "Second')
          .replace('2. ACHIEVE "Consumer', '3. ACHIEVE "Consumer')
          .replace('3. RETURN', '4. RETURN'))
TYPED_GUARD = '''FLOW check(input: Boolean) -> Boolean:
    1. ENSURE input == true
        OTHERWISE THROW "invalid input"
    2. RETURN true
'''
QUOTED_STEP = 'FLOW check():\n    1. ACHIEVE "Check"\n        POSTCONDITION: "The outcome was observed"\n'


def write_source(directory, body, name="repro"):
    path = directory / f"{name}.gasd"
    path.write_text(HEADER + body, encoding="utf-8")
    return path


def cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "Impl.cli", *map(str, args)],
        capture_output=True, text=True, check=False,
    )


def export(source, destination, *args):
    run = cli("--ast-sem", "--ast-combine", "--json", "--ast-output", destination, source, *args)
    assert run.stdout == ""
    return run, json.loads(run.stderr)


def reject(source, code, line, column, *other_sources, previous=False):
    ordinary = cli(source)
    assert ordinary.returncode == 1, ordinary.stderr
    diagnostics = ordinary.stdout + ordinary.stderr
    assert code in diagnostics
    assert f"{source.name}:{line}:{column}" in diagnostics

    destination = source.parent / "repro.ast.json"
    if previous:
        destination.write_bytes(b"earlier AST")
    run = cli("--ast-sem", "--json", "--ast-output", destination, source)
    assert run.stdout == ""
    report = json.loads(run.stderr)
    assert run.returncode == 1, report
    assert report["semantic_validate"]["status"] == "FAILED"
    assert "semantic_ast_sha512" not in report
    if previous:
        assert destination.read_bytes() == b"earlier AST"
    else:
        assert not destination.exists()
    if other_sources:
        combined, combined_report = export(source, destination, *other_sources)
        assert combined.returncode == 1, combined_report
        assert combined_report["semantic_validate"]["status"] == "FAILED"
        assert not destination.exists()
    error, = [
        error for item in report["reports"] if item["sourceFile"].endswith(source.name)
        for error in item["errors"] if error["code"] == code
    ]
    assert error["severity"] == "ERROR"
    assert (error["location"]["line"], error["location"]["column"]) == (line, column)
    return error


def validated_flow(source):
    ordinary = cli(source)
    assert ordinary.returncode == 0, ordinary.stderr
    destination = source.with_suffix(".ast.json")
    run, report = export(source, destination)
    assert run.returncode == 0, report
    data = destination.read_bytes()
    assert report["semantic_ast_sha512"] == hashlib.sha512(data).hexdigest()
    ast = json.loads(data)
    assert ast["semantic_validate"]["status"] == "PASSED"
    return ast["namespaces"]["audit"]["flows"]["check"]


# AT-BUG19-001, NT-BUG19-001, DT-BUG19-001
@pytest.mark.parametrize(("output", "body"), [
    ("Boolean", ACHIEVE),
    ("Result<Boolean>", ACHIEVE),
    ("Boolean", PARTIAL_IF),
    ("Boolean", PARTIAL_ENSURE),
    ("Boolean", '    1. MATCH flag:\n        true -> RETURN true\n'),
    ("Boolean", '    1. THROW "failed"\n        ON_ERROR: LOG "recovered"\n'),
    ("Boolean", ACHIEVE + "        ON_ERROR:\n            2. RETURN false\n"),
])
def test_fallthrough_blocks_validation_and_export(tmp_path, output, body):
    source = write_source(tmp_path, f"FLOW check(flag: Boolean) -> {output}:\n{body}")
    valid = write_source(tmp_path, "FLOW control() -> Boolean:\n    1. RETURN true\n", "valid")
    error = reject(source, "MissingReturn", 6, 0, valid)
    assert "check" in error["message"]


# RT-BUG19-001, DT-BUG19-001
@pytest.mark.parametrize(("output", "body"), [
    ("Result<Boolean>", ACHIEVE + "    2. RETURN true\n"),
    ("Void", ACHIEVE),
    ("Boolean", '    1. THROW "failed"\n'),
    ("Boolean", PARTIAL_IF + "    3. RETURN false\n"),
    ("Boolean", PARTIAL_IF + "    ELSE:\n        3. RETURN false\n"),
    ("Boolean", PARTIAL_ENSURE + "    2. RETURN true\n"),
    ("Boolean", '    1. MATCH flag:\n        true -> RETURN true\n        DEFAULT -> RETURN false\n'),
    ("Boolean", '    1. IF true:\n        2. RETURN true\n'),
    ("Boolean", '    1. ENSURE false OTHERWISE RETURN false\n'),
    ("Boolean", '    1. THROW "failed"\n        ON_ERROR: LOG "recovered"\n    2. RETURN true\n'),
    ("Boolean", '    1. THROW "failed"\n        ON_ERROR:\n            2. LOG "recovered"\n    3. RETURN true\n'),
    ("Boolean", ACHIEVE + '        ON_ERROR:\n            2. THROW "failed"\n    3. RETURN true\n'),
])
def test_complete_and_void_flows_publish(tmp_path, output, body):
    source = write_source(tmp_path, f"FLOW check(flag: Boolean) -> {output}:\n{body}")
    validated_flow(source)


# AT-BUG19-002, DT-BUG19-002
@pytest.mark.parametrize("nested", [False, True])
def test_ambiguous_numeric_dependency_is_located_at_reference(tmp_path, nested):
    body = AMBIGUOUS
    if nested:
        body = body.replace("check()", "check(flag: Boolean)").replace(
            '    1. ACHIEVE "Second candidate"\n        POSTCONDITION: result == true',
            '    5. IF flag:\n        1. ACHIEVE "Second candidate"\n            POSTCONDITION: result == true',
        ).replace("DEPENDS_ON STEP 1", "DEPENDS_ON STEP 5, STEP 1")
    source = write_source(tmp_path, body)
    valid = write_source(tmp_path, "FLOW control():\n    1. LOG \"ok\"\n", "valid")
    lines = source.read_text(encoding="utf-8").splitlines()
    line, text = next((i, text) for i, text in enumerate(lines, 1) if "DEPENDS_ON" in text)
    column = text.index("STEP 1")
    error = reject(source, "AmbiguousStepDependency", line, column, valid)
    assert (error["location"]["endLine"], error["location"]["endColumn"]) == (line, column + 6)
    for i, text in enumerate(lines, 1):
        if "candidate" in text:
            assert f"line {i}" in error["message"]


# AT-BUG19-002, NT-BUG19-002
def test_dependency_controls(tmp_path):
    flow = validated_flow(write_source(tmp_path, UNIQUE, "unique"))
    assert flow["pipeline"][2]["dependsOn"] == ["1"]
    missing = write_source(tmp_path, UNIQUE.replace("STEP 1", "STEP 9"), "missing")
    reject(missing, "LINT-008", 11, 37)
    cyclic = write_source(tmp_path, '''FLOW check():
    1. LOG "first" DEPENDS_ON STEP 2
    2. LOG "second" DEPENDS_ON STEP 1
''', "cycle")
    run, report = export(cyclic, tmp_path / "cycle.ast.json")
    assert run.returncode == 1, report
    assert "LINT-009" in {error["code"] for item in report["reports"] for error in item["errors"]}
    assert not (tmp_path / "cycle.ast.json").exists()


# DT-BUG19-002
def test_numbered_dependency_uses_declaration_even_if_target_has_same_value(tmp_path):
    source = write_source(tmp_path, '''FLOW check() -> Integer:
    1. LOG "first"
    2. RETURN 1 DEPENDS_ON STEP 01
''')
    assert validated_flow(source)["pipeline"][1]["dependsOn"] == ["01"]


# AT-BUG19-003, DT-BUG19-003
def test_malformed_multiline_guard_range(tmp_path):
    source = write_source(tmp_path, '''FLOW check(input: Boolean) -> Boolean:
    1. ENSURE "Decision affects [
        "first",
        "second"
    ]"
        OTHERWISE THROW "invalid input"
    2. RETURN true
''')
    error = reject(source, "UnresolvedPredicateReference", 7, 14, previous=True)
    assert (error["location"]["endLine"], error["location"]["endColumn"]) == (10, 6)

    description = '"The decision affects \\"first\\" and \\"second\\""'
    control = write_source(tmp_path, TYPED_GUARD.replace("input == true", description), "control")
    assert cli(control).returncode == 0
    run, report = export(control, tmp_path / "escaped.json")
    assert run.returncode == 1 and not (tmp_path / "escaped.json").exists()
    error, = report["reports"][0]["errors"]
    assert (error["code"], error["severity"]) == ("ProseGuard", "ERROR")
    assert error["location"] == {"line": 7, "column": 14, "endLine": 7, "endColumn": 14 + len(description)}


# NT-BUG19-003
@pytest.mark.parametrize(("body", "code", "line", "column", "end"), [
    (TYPED_GUARD.replace("input ==", "missing =="), "UnresolvedPredicateReference", 7, 14, 21),
    (TYPED_GUARD.replace("input: Boolean", "input: String"), "GuardTypeMismatch", 7, 14, 27),
    (TYPED_GUARD.replace("input: Boolean", "input: String").replace(" == true", ""),
     "GuardTypeMismatch", 7, 14, 19),
    ('FLOW check() -> Result<Boolean>:\n    1. RETURN 42\n', "ReturnTypeMismatch", 7, 4, None),
    ('FLOW check() -> Result<Boolean>:\n    1. RETURN "true"\n', "ReturnTypeMismatch", 7, 4, None),
])
def test_invalid_typed_operands(tmp_path, body, code, line, column, end):
    error = reject(write_source(tmp_path, body), code, line, column)
    if end is not None:
        assert (error["location"]["endLine"], error["location"]["endColumn"]) == (line, end)


# RT-BUG19-001, RT-BUG19-002
@pytest.mark.parametrize("predicate", ["result == true", "result  ==     true", "result==true"])
def test_typed_exports_and_authored_ranges(tmp_path, predicate):
    body = TYPED_GUARD.replace("-> Boolean:", "-> Result<Boolean>:").replace(
        "    2. RETURN true", ACHIEVE.replace("1.", "2.").replace("result == true", predicate)
        + "    3. RETURN true",
    )
    source = write_source(tmp_path, body)
    flow = validated_flow(source)
    assert flow["output"]["baseType"] == "Result"
    assert [argument["baseType"] for argument in flow["output"]["args"]] == ["Boolean"]
    guard, achieve, returned = flow["pipeline"]
    condition, = guard["conditionNodes"]
    assert guard["targetExpression"] == condition
    assert (condition["kind"], condition["operator"], condition["type"]["baseType"]) == (
        "Comparison", "==", "Boolean",
    )
    assert (condition["left"]["kind"], condition["left"]["value"],
            condition["left"]["type"]["baseType"]) == ("Reference", "input", "Boolean")
    assert condition["sourceMap"]["startCol"] == 14
    assert condition["sourceMap"]["endCol"] == 27
    assert guard["otherwisePath"]["operation"] == "THROW"
    postcondition, = achieve["conditionNodes"]
    lines = source.read_text(encoding="utf-8").splitlines()
    for node, spelling in [(postcondition, predicate), (postcondition["right"], "true")]:
        span = node["sourceMap"]
        assert span["startLine"] == span["endLine"]
        assert lines[span["startLine"] - 1][span["startCol"]:span["endCol"]] == spelling
    for expression in (condition["right"], returned["targetExpression"]):
        assert (expression["kind"], expression["type"]["baseType"]) == ("Boolean", "Boolean")
        assert expression["value"] is True


# AT-BUG19-004, NT-BUG19-004
def test_conformance_option_and_quoted_contract_outcome(tmp_path):
    assert "--strict" not in cli("--help").stdout
    old_option = cli("--strict")
    assert old_option.returncode == 2
    assert "unrecognized arguments: --strict" in old_option.stderr
    source = write_source(tmp_path, '''COMPONENT Witness:
    INTERFACE:
        check() -> Boolean
CONTRACT Witness.check:
    OUTPUT: Boolean
    BEHAVIORS:
        CASE checked:
            POSTCONDITION: "A witness observed the check"
FLOW check() -> Boolean:
    1. RETURN true
''')
    validated_flow(source)


# NT-BUG19-004
@pytest.mark.parametrize(("body", "code", "line", "column"), [
    (QUOTED_STEP, "QuotedStepPostcondition", 8, 23),
    ('FLOW check():\n    1. EXECUTE measure()\n\nFLOW measure() -> Boolean:\n    1. RETURN true\n',
     "UnsupportedAction", 7, 4),
    ('FLOW check():\n    1. RECORD "Observed"\n', "UnsupportedAction", 7, 4),
    ('FLOW check(flag: Boolean):\n    1. MATCH flag:\n        true:\n            2. LOG "one"\n'
     '        DEFAULT:\n            3. LOG "other"\n', "InvalidMatchPattern", 7, 7),
    ('FLOW check(flag: Boolean @optional AS OPT_FLAG):\n    1. LOG "observe"\n',
     "UnsupportedParameterAnnotation", 6, 25),
])
def test_gasd_12_extensions_fail_by_default(tmp_path, body, code, line, column):
    reject(write_source(tmp_path, body), code, line, column)


# NT-BUG19-004
def test_imported_source_must_conform(tmp_path):
    leaf = tmp_path / "leaf.gasd"
    leaf.write_text(HEADER.replace('"audit"', '"leaf"') + QUOTED_STEP.replace("check()", "observe()") + '''
COMPONENT Worker:
    INTERFACE:
        check() -> Boolean
''', encoding="utf-8")
    entry = write_source(tmp_path, '''IMPORT "leaf.gasd" AS Leaf
CONTRACT Leaf.Worker.check:
    OUTPUT: Boolean
    BEHAVIORS:
        CASE observed:
            POSTCONDITION: result == true
''')
    ordinary = cli(entry)
    assert ordinary.returncode == 1, ordinary.stderr
    assert "leaf.gasd:8:23" in ordinary.stderr
    destination = tmp_path / "combined.ast.json"
    run, report = export(entry, destination)
    assert run.returncode == 1, report
    assert not destination.exists()
    assert report["semantic_validate"]["status"] == "FAILED"
    imported, = [item for item in report["reports"] if item["sourceFile"].endswith("leaf.gasd")]
    error, = imported["errors"]
    assert (error["code"], error["location"]["line"], error["location"]["column"]) == (
        "QuotedStepPostcondition", 8, 23,
    )


# RT-BUG19-003
def test_legacy_and_syntax_only_controls(tmp_path):
    source = write_source(tmp_path, QUOTED_STEP)
    syntax = cli("--no-validate", "--json", source)
    assert syntax.returncode == 0, syntax.stderr
    assert "semantic_validate" not in json.loads(syntax.stdout)
    source.write_text(HEADER.replace("1.2", "1.1") + QUOTED_STEP, encoding="utf-8")
    assert cli(source).returncode == 0
