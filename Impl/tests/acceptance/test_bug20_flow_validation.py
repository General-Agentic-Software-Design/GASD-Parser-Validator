"""CLI coverage for BUG-20 flow validation and BUG-21 export failures."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[3]


def source(path, body, namespace="audit"):
    path.write_text(
        f'VERSION 1.2\nCONTEXT: "BUG-20 regression"\nTARGET: "Go"\nNAMESPACE: "{namespace}"\n\n'
        + body,
        encoding="utf-8",
    )
    return path


def cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "Impl.cli", *map(str, args)],
        cwd=ROOT,
        capture_output=True,
    )


def at_pointer(node, pointer):
    for part in pointer[1:].split("/"):
        key = part.replace("~1", "/").replace("~0", "~")
        node = node[int(key)] if isinstance(node, list) else node[key]
    return node


def pipeline(ast, name, namespace="audit"):
    return ast["namespaces"][namespace]["flows"][name]["pipeline"]


def diagnostics(report):
    return [
        (Path(row["sourceFile"]).name, issue)
        for row in report["reports"]
        for issue in row["errors"]
    ]


def assert_delivered(data, report):
    ast = json.loads(data)
    marker = ast["semantic_validate"]
    assert marker["status"] == report["semantic_validate"]["status"] == "PASSED"
    assert hashlib.sha512(data).hexdigest() == report["semantic_ast_sha512"]
    embedded = marker["semantic_ast_bytes_sha512"].encode()
    assert data.count(embedded) == 1
    assert hashlib.sha512(data.replace(embedded, b"0" * 128, 1)).hexdigest() == embedded.decode()
    assert ast["source_inventory"]
    for row in ast["source_inventory"]:
        assert isinstance(at_pointer(ast, row["pointer"]), dict)
    return ast


def assert_failed_export(run):
    assert run.returncode == 1 and not run.stdout, run.stderr
    report = json.loads(run.stderr)
    assert report["success"] is False
    assert report["semantic_validate"]["status"] == "FAILED"
    assert "semantic_ast_sha512" not in report
    assert not any(key.startswith("semantic_ast_") for key in report["semantic_validate"])
    for row in report["reports"]:
        assert row["warningCount"] == 0
        assert row["errorCount"] == sum(issue["severity"] == "ERROR" for issue in row["errors"])
    return report


def test_prose_blocks_only_validated_exports(tmp_path):
    """AT-BUG20-001 and AT-BUG21-001."""
    path = source(tmp_path / "prose.gasd", """\
FLOW check(items: Integer) -> Boolean:
    1. IF "Items are present":
        LOG "present"
    ELSE:
        LOG "absent"
    2. ENSURE "Evidence is present" OTHERWISE THROW "missing"
    3. RETURN false
""")
    target = tmp_path / "ast.json"
    for args in [("--json",), ("--json", "--ast-output", target)]:
        report = assert_failed_export(cli(path, *args))
        issues = [issue for _, issue in diagnostics(report)]
        assert report["failureCount"] == 1 and not target.exists()
        assert [(i["location"]["line"], i["location"]["column"], i["location"]["endColumn"]) for i in issues] == [
            (7, 10, 29), (11, 14, 35),
        ]
        assert all(i["severity"] == "ERROR" and i["code"] == "ProseGuard"
                   and i["category"] == "proof-readiness" for i in issues)
    before = b"previous AST\n"
    target.write_bytes(before)
    for args in [("--ast-combine",), ("--ast-output", target), ("--ast-sem", "--ast-combine", "--ast-output", target)]:
        human = cli(path, *args)
        assert human.returncode == 1 and not human.stdout
        assert human.stderr.count(b"error[proof-readiness ProseGuard]") == 2
        assert b"warning[" not in human.stderr and b"semantic_ast_sha512" not in human.stderr
        assert target.read_bytes() == before
    ordinary = cli(path)
    assert ordinary.returncode == 0 and b"proof-readiness" not in ordinary.stderr.lower()
    syntax = cli(path, "--no-validate", "--json")
    assert syntax.returncode == 0 and b"proof-readiness" not in syntax.stderr
    guard, ensure, _ = json.loads(syntax.stdout)["flows"][0]["steps"]
    assert guard["target"] == '"Items are present"'
    assert ensure["target"] == '"Evidence is present" OTHERWISE THROW "missing"'

    path.write_text(path.read_text().replace('"Items are present"', 'items > 0')
                    .replace('"Evidence is present"', 'items != 0'))
    direct = cli(path, "--json")
    written = cli(path, "--json", "--ast-output", target)
    assert direct.returncode == written.returncode == 0 and not written.stdout
    fingerprints = []
    for run, data in ((direct, direct.stdout), (written, target.read_bytes())):
        ast = assert_delivered(data, json.loads(run.stderr))
        guard, ensure, _ = pipeline(ast, "check")
        assert all(step["targetExpression"]["type"]["baseType"] == "Boolean" for step in (guard, ensure))
        assert [(action["branch"], action["operation"]) for action in guard["subSteps"]] == [
            ("then", "LOG"), ("else", "LOG"),
        ]
        assert ensure["otherwisePath"]["operation"] == "THROW"
        steps = [at_pointer(ast, r["pointer"]) for r in ast["source_inventory"] if r["kind"] == "step"]
        assert guard in steps and ensure in steps
        fingerprints.append(ast["semantic_validate"]["semantic_ast_content_sha512"])
    assert fingerprints[0] == fingerprints[1]


def test_typed_controls(tmp_path):
    """AT-BUG20-002, DT-BUG20-001 and DT-BUG21-001."""
    path = source(tmp_path / "observations.gasd", """\
TYPE Observation:
    ready: Boolean

FLOW checked(value: Any, items: List<Any>) -> Boolean:
    1. IF value IS Boolean:
        ENSURE value OTHERWISE THROW "bad"
    2. IF items.length > 0:
        RETURN true
    3. RETURN false

FLOW concrete(input: Observation) -> Boolean:
    1. ACHIEVE "Read record"
        POSTCONDITION: result IS Observation
    2. ENSURE result_of(step 1).ready == true OTHERWISE THROW "bad"
    3. RETURN input.ready
""")
    result = cli(path, "--json")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stderr)
    ast = assert_delivered(result.stdout, report)
    assert not diagnostics(report)
    producer, guard, _ = pipeline(ast, "concrete")
    member = guard["targetExpression"]["left"]
    assert member["type"]["baseType"] == "Boolean"
    assert member["receiver"]["symbolId"] == producer["id"]
    checked = pipeline(ast, "checked")
    assert checked[0]["subSteps"][0]["targetExpression"]["type"]["baseType"] == "Boolean"
    assert checked[1]["targetExpression"]["left"]["type"]["baseType"] == "Integer"
    assert any(
        row["kind"] == "guard"
        and at_pointer(ast, row["pointer"])["type"]["baseType"] == "Boolean"
        for row in ast["source_inventory"]
    )


@pytest.mark.parametrize("assertions", [
    "result == true",
    "true == result",
    "result IS Boolean\n        POSTCONDITION: result == true",
])
def test_boolean_producer_evidence(tmp_path, assertions):
    """RT-BUG20-002 and DT-BUG20-001."""
    path = source(tmp_path / "boolean.gasd", f"""\
FLOW check() -> Boolean:
    1. ACHIEVE "Evaluate the check"
        POSTCONDITION: {assertions}
    2. ENSURE result_of(step 1) == true OTHERWISE THROW "check failed"
    3. RETURN true
""")
    result = cli(path, "--json")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stderr)
    assert not diagnostics(report)
    producer, guard, _ = pipeline(assert_delivered(result.stdout, report), "check")
    assert producer["conditionNodes"][-1]["left"]["type"]["baseType"] == "Boolean"
    assert producer["conditionNodes"][-1]["right"]["type"]["baseType"] == "Boolean"
    assert guard["targetExpression"]["left"]["type"]["baseType"] == "Boolean"
    assert guard["targetExpression"]["left"]["symbolId"] == producer["id"]
    assert guard["otherwisePath"]["operation"] == "THROW"


@pytest.mark.parametrize("types", [("Optional<Item>", "Item"), ("Item", "Optional<Item>"), ("Integer", None)])
def test_conflicting_result_evidence(tmp_path, types):
    """RT-BUG20-002."""
    first, second = types
    evidence = f"result IS {second}" if second else "result == true"
    path = source(tmp_path / "conflict.gasd", f"""\
TYPE Item:
    count: Integer

FLOW check() -> Boolean:
    1. ACHIEVE "Read"
        POSTCONDITION: result IS {first}
        POSTCONDITION: {evidence}
    2. ENSURE result_of(step 1) != null OTHERWISE THROW "missing"
    3. RETURN true
""")
    result = cli(path, "--json")
    assert result.returncode == 1 and not result.stdout
    assert any(i["location"]["line"] == 12 and "result" in i["message"].lower()
               for _, i in diagnostics(json.loads(result.stderr)))


def test_typed_match_and_record_operations(tmp_path):
    """AT-BUG20-003."""
    path = source(tmp_path / "operations.gasd", """\
TYPE Item:
    count: Integer

COMPONENT Store:
    INTERFACE:
        put(input: Item) -> Void

FLOW check(value: String) -> Boolean:
    1. MATCH value:
        "VIP" -> RETURN true
        DEFAULT -> RETURN false

FLOW mutate(input: Item) -> Item:
    1. VALIDATE input AS TYPE.Item
    2. CREATE Item:
        count = input.count
    3. UPDATE result_of(step 2).count = 2
    4. PERSIST Item via Store
    5. RETURN result_of(step 2)
""")
    result = cli(path, "--json")
    assert result.returncode == 0, result.stderr
    ast = assert_delivered(result.stdout, json.loads(result.stderr))
    match, = pipeline(ast, "check")
    assert match["targetExpression"]["type"]["baseType"] == "String"
    assert match["targetExpression"].get("value") != "value" or match["targetExpression"]["kind"] != "String"
    arm, default = match["subSteps"]
    assert arm["patternNodes"][0]["value"] == "VIP"
    assert arm["patternNodes"][0]["sourceMap"]["startCol"] == 8
    assert arm["sourceMap"]["endCol"] > arm["sourceMap"]["startCol"]
    assert default["patterns"] == ["DEFAULT"]
    validate, create, update, persist, _ = pipeline(ast, "mutate")
    assert validate["targetExpression"]["type"]["baseType"] == "Item"
    assert create["subSteps"][0]["targetExpression"]["type"]["baseType"] == "Integer"
    assert update["targetExpression"]["type"]["baseType"] == "Integer"
    assert update["targetExpression"]["receiver"]["symbolId"] == create["id"]
    assert persist["targetExpression"].get("symbolId")


def test_independent_errors_survive_combined_failure(tmp_path):
    """RT-BUG20-001 and NT-BUG20-001."""
    declarations = source(tmp_path / "01_declarations.gasd", """\
TYPE First:
    value: MissingFirst

TYPE Second:
    value: MissingSecond
""", "audit.declarations")
    flows = source(tmp_path / "02_flows.gasd", """\
TYPE Item:
    count: Integer

FLOW bad_guards(count: Integer, payload: Any) -> Boolean:
    1. IF count:
        RETURN true
    2. IF payload:
        RETURN true
    3. RETURN false

FLOW bad_match(flag: Boolean) -> Boolean:
    1. MATCH missing_selector:
        true -> RETURN true
        DEFAULT -> RETURN false

FLOW bad_create() -> Item:
    1. CREATE Item:
        count = "invalid"
        extra = 17
    2. RETURN result_of(step 1)

FLOW prose_only() -> Boolean:
    1. ENSURE "Evidence is present" OTHERWISE THROW "missing"
    2. RETURN true
""", "audit.flows")
    prior = tmp_path / "prior.json"
    before = b"previous AST\n"
    prior.write_bytes(before)
    fresh = tmp_path / "fresh.json"
    expected = {
        ("01_declarations.gasd", "ERROR", 7, 11, 23),
        ("01_declarations.gasd", "ERROR", 10, 11, 24),
        ("02_flows.gasd", "ERROR", 10, 10, 15),
        ("02_flows.gasd", "ERROR", 12, 10, 17),
        ("02_flows.gasd", "ERROR", 17, 13, 29),
        ("02_flows.gasd", "ERROR", 23, 16, 25),
        ("02_flows.gasd", "ERROR", 24, 8, 13),
        ("02_flows.gasd", "ERROR", 28, 14, 35),
    }
    for args in (
        (declarations, flows, "--ast-output", prior),
        (flows, declarations, "--ast-output", fresh),
        (flows, declarations),
    ):
        run = cli(*args, "--ast-combine", "--json")
        report = assert_failed_export(run)
        assert report["failureCount"] == 2 and not report.get("incompleteCount")
        assert len(diagnostics(report)) == len(expected)
        found = {
            (name, issue["severity"], loc["line"], loc["column"], loc["endColumn"])
            for name, issue in diagnostics(report)
            for loc in (issue["location"],)
        }
        assert found == expected
        assert prior.read_bytes() == before and not fresh.exists()
    human = cli(declarations, flows, "--ast-combine", "--ast-output", prior)
    assert human.returncode == 1 and not human.stdout and prior.read_bytes() == before
    assert all(token in human.stderr for token in (b"MissingFirst", b"MissingSecond", b"missing_selector", b"proof-readiness"))


def test_mistyped_match_and_other_invalid_operands(tmp_path):
    """NT-BUG20-001 and NT-BUG20-002."""
    path = source(tmp_path / "invalid.gasd", """\
TYPE Item:
    count: Integer

FLOW match_input(input: String) -> Boolean:
    1. MATCH input:
        42 -> RETURN true
        DEFAULT -> RETURN false

FLOW mutate(input: Item, number: Integer) -> Boolean:
    1. IF true:
        CREATE Missing:
            count = 1
    2. CREATE Item:
        count = "invalid"
        extra = 2
        count = missing_initializer
    3. UPDATE input.count = "bad"
    4. UPDATE input.missing_field = 17
    5. PERSIST missing_value via missing_store
    6. VALIDATE missing_input AS TYPE.Item
    7. VALIDATE input AS TYPE.MissingType
    8. VALIDATE number AS TYPE.Item
    9. RETURN true
""")
    run = cli(path, "--json")
    assert run.returncode == 1 and not run.stdout
    issues = [issue for _, issue in diagnostics(json.loads(run.stderr))]
    assert {i["location"]["line"] for i in issues} >= {11, 16, 19, 20, 21, 22, 23, 24, 25, 26, 27}
    for word in ("missing_initializer", "missing_field", "missing_value", "missing_store", "missing_input", "MissingType"):
        assert any(word in i["message"] for i in issues), word


def test_unknown_decision_and_component_targets_have_operand_ranges(tmp_path):
    """NT-BUG20-001."""
    path = source(tmp_path / "declarations.gasd", """\
DECISION "Implementation choice":
    CHOSEN: "Direct implementation"
    RATIONALE: "One service owns the operation"
    ALTERNATIVES: ["Direct implementation", "Adapter"]
    AFFECTS: [MissingDecisionTarget]

COMPONENT Service:
    DEPENDENCIES: [MissingDependency]
    INTERFACE:
        execute() -> Void
""")
    run = cli(path, "--json")
    assert run.returncode == 1 and not run.stdout
    found = {
        (loc["line"], loc["column"], loc["endColumn"])
        for _, issue in diagnostics(json.loads(run.stderr))
        for loc in (issue["location"],)
    }
    assert found == {(10, 14, 35), (13, 19, 36)}


@pytest.mark.parametrize("handler", ['RETURN "missing"', 'LOG "missing"'])
def test_numbered_result_requires_successful_predecessor(tmp_path, handler):
    """DT-BUG20-002 and NT-BUG20-003."""
    path = source(tmp_path / "recover.gasd", f"""\
TYPE Item:
    label: String

FLOW check(label: String) -> String:
    1. ACHIEVE "Read value"
        POSTCONDITION: result IS Item
        POSTCONDITION: result.label == label
        ON_ERROR: {handler}
    2. RETURN result_of(step 1).label
""")
    result = cli(path, "--json")
    report = json.loads(result.stderr)
    if handler.startswith("RETURN"):
        assert result.returncode == 0, result.stderr
        producer, consumer = pipeline(assert_delivered(result.stdout, report), "check")
        assert consumer["targetExpression"]["symbolId"] == producer["id"]
    else:
        assert result.returncode == 1 and not result.stdout
        assert any(i["location"]["line"] == 14 and "step 1" in i["message"] for _, i in diagnostics(report))


@pytest.mark.parametrize("predecessor", [1, 3])
def test_dependency_scope_keeps_branch_local_producer_links(tmp_path, predecessor):
    """DT-BUG20-002 and NT-BUG20-003."""
    path = source(tmp_path / "dependencies.gasd", f"""\
FLOW check(flag: Boolean) -> Boolean:
    1. LOG "outer"
    2. IF flag:
        3. LOG "inner" DEPENDS_ON STEP 1
        4. RETURN true DEPENDS_ON STEP 3
    5. RETURN false DEPENDS_ON STEP {predecessor}
""")
    result = cli(path, "--json")
    report = json.loads(result.stderr)
    if predecessor == 1:
        assert result.returncode == 0, result.stderr
        outer, branch, final = pipeline(assert_delivered(result.stdout, report), "check")
        inner, local = branch["subSteps"]
        assert final["dependencyNodes"][0]["symbolId"] == outer["id"]
        assert local["dependencyNodes"][0]["symbolId"] == inner["id"]
    else:
        assert result.returncode == 1 and not result.stdout
        assert any(i["location"]["line"] == 11 and "branch" in i["message"].lower()
                   for _, i in diagnostics(report))


def test_assumption_affects_uses_local_alias(tmp_path):
    """DT-BUG20-003."""
    first = source(tmp_path / "first.gasd", """\
TYPE First:
    label: String @min_length(1) AS READY

ASSUMPTION "Readiness evidence":
    AFFECTS: [READY]
    CONSEQUENCE: "Readiness is unknown"
""", "audit.first")
    second = source(tmp_path / "second.gasd", """\
TYPE Second:
    label: String @min_length(1) AS READY
""", "audit.second")
    result = cli(first, second, "--ast-combine", "--json")
    assert result.returncode == 0, result.stderr
    ast = assert_delivered(result.stdout, json.loads(result.stderr))
    target, = ast["assumptions"][0]["affectedTargets"]
    assert target["sourceMap"]["file"].endswith("first.gasd")
    first.write_text(first.read_text().replace("[READY]", "[MISSING]"))
    invalid = cli(first, second, "--ast-combine", "--json")
    assert invalid.returncode == 1 and not invalid.stdout
    assert any(i["location"]["line"] == 10 and "MISSING" in i["message"]
               for _, i in diagnostics(json.loads(invalid.stderr)))


def test_proof_readiness_collects_all_five_operands(tmp_path):
    """NT-BUG21-001. A quoted guard must not hide later observation errors."""
    path = tmp_path / "bug21.gasd"
    path.write_text("""\
VERSION 1.2
CONTEXT: "Proof readiness"
TARGET: "Python3"

FLOW check(data: Any) -> Boolean:
    1. IF "The data is present":
        LOG "present"
    2. ENSURE "The data is usable" OTHERWISE THROW "unusable"
    3. ACHIEVE "Check the exit code":
        POSTCONDITION: result.exit_code == 0
    4. IF data.valid == true:
        RETURN true
    5. RETURN data.valid
""")
    target = tmp_path / "ast.json"
    report = assert_failed_export(cli(path, "--ast-sem", "--ast-combine", "--json", "--ast-output", target))
    assert not target.exists()
    assert report["failureCount"] == 1
    issues = [issue for _, issue in diagnostics(report)]
    assert [issue["code"] for issue in issues] == ["ProseGuard"] * 2 + ["MissingObservationType"] * 3
    assert all(issue["severity"] == "ERROR" and issue["category"] == "proof-readiness" for issue in issues)
    assert [(loc["line"], loc["column"], loc["endLine"], loc["endColumn"])
            for loc in (issue["location"] for issue in issues)] == [
        (6, 10, 6, 31), (8, 14, 8, 34), (10, 23, 10, 39), (11, 10, 11, 20), (13, 14, 13, 24),
    ]
    assert "Integer" in issues[2]["message"] and "Producer at line 9, column 4" in issues[2]["context"]
    assert all("Boolean" in issue["message"] and not issue["context"] for issue in issues[3:])


def test_imported_observations_and_independent_errors(tmp_path):
    """RT-BUG21-001. Exercise imports, both entry orders and the literal wildcard."""
    provider = source(tmp_path / "provider.gasd", """\
COMPONENT Worker:
    INTERFACE:
        check() -> Boolean

FLOW observe():
    1. ACHIEVE "Read observations"
        POSTCONDITION: result != null
    2. ENSURE result_of(step 1).ready == true OTHERWISE THROW "not ready"
    3. ENSURE result_of(step 1).valid == true OTHERWISE THROW "invalid"
    4. ACHIEVE "Check status"
        POSTCONDITION: result == "SUCCESS"
    5. IF unbound:
        LOG "missing"
""", "provider")
    entry = source(tmp_path / "entry.gasd", """\
IMPORT "provider.gasd" AS External
CONTRACT External.Worker.check:
    OUTPUT: Boolean
    BEHAVIORS:
        CASE checked:
            POSTCONDITION: "Worker finished"

FLOW main():
    1. ENSURE "All checks passed" OTHERWISE THROW "failure"
""", "entry")
    for inputs in [(entry,), (provider, entry), (entry, provider), (tmp_path / "*",)]:
        report = assert_failed_export(cli("--ast-combine", "--json", *inputs))
        assert (report["successCount"], report["failureCount"]) == (0, 2)
        rows = {Path(row["sourceFile"]).name: row for row in report["reports"]}
        assert [e["code"] for e in rows[entry.name]["errors"]] == ["ProseGuard"]
        issues = rows[provider.name]["errors"]
        assert [(e["code"], e["location"]["line"]) for e in issues] == [
            ("MissingObservationType", 13), ("MissingObservationType", 14),
            ("MissingObservationType", 16), ("UnresolvedPredicateReference", 17),
        ]
        assert all(e["severity"] == "ERROR" for _, e in diagnostics(report))
        for issue in issues[:2]:
            assert "Producer at line 11, column 4" in issue["context"]
            assert "Boolean" in issue["message"] and "ENSURE" in issue["message"]
        assert "String" in issues[2]["message"] and "Producer at line 15" in issues[2]["context"]


@pytest.mark.parametrize("body, line", [
    ('    1. MATCH value:\n        true -> RETURN true\n        DEFAULT -> RETURN false\n', 7),
    ('    1. RETURN value\n', 7),
    ('    1. ACHIEVE "Read"\n        POSTCONDITION: result IS Any\n'
     '        POSTCONDITION: result.ready == true\n    2. RETURN true\n', 9),
])
def test_dynamic_observation_alone_stops_export(tmp_path, body, line):
    """AT-BUG20-002 and NT-BUG21-001."""
    path = source(tmp_path / "dynamic.gasd", "FLOW check(value: Any) -> Any:\n" + body)
    report = assert_failed_export(cli(path, "--json"))
    (_, issue), = diagnostics(report)
    assert (issue["code"], issue["severity"], issue["location"]["line"]) == (
        "MissingObservationType", "ERROR", line,
    )
