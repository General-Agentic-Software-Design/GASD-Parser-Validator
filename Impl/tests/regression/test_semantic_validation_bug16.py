import json
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[3]
HEADER = 'VERSION 1.2\nCONTEXT: "BUG-16 validation"\nTARGET: "Python3"\nNAMESPACE: "audit"\n\n'
SIGNATURES = """\
TYPE Record:
    count: Integer

COMPONENT Metrics:
    PATTERN: "Adapter"
    INTERFACE:
        compare(value: Integer, offset: Integer) -> Integer

FLOW produce(value: Integer) -> Integer:
    1. RETURN value

STRATEGY measure:
    ALGORITHM: "Read the record"
    INPUT: item: Record
    OUTPUT: Record

"""


def run_cli(source, *options):
    return subprocess.run(
        [sys.executable, "-m", "Impl.cli", *options, str(source)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def write_source(tmp_path, body, header=HEADER):
    path = tmp_path / "audit.gasd"
    path.write_text(header + body, encoding="utf-8")
    return path


def export(source, tmp_path, *options):
    destination = tmp_path / "ast.json"
    result = run_cli(source, "--ast-sem", "--ast-combine", "--ast-output", str(destination), *options)
    assert result.returncode == 0, result.stderr
    return json.loads(destination.read_text(encoding="utf-8"))


def objects(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from objects(child)


def at_pointer(document, pointer):
    for token in pointer.split("/")[1:]:
        key = token.replace("~1", "/").replace("~0", "~")
        document = document[int(key)] if isinstance(document, list) else document[key]
    return document


def test_nested_predicates_keep_types_and_source_occurrences(tmp_path):
    source = write_source(tmp_path, SIGNATURES + """\
FLOW verify(item: Record, content: String, metadata: Any, extra: Optional<Integer>) -> Integer:
    1. APPLY STRATEGY measure(item)
        POSTCONDITION: result.count == produce(item.count)
    2. IF true:
        ACHIEVE "Check the content and the computed count":
            POSTCONDITION:
                content IS String
                result_of(step 1).count + 1 >= item.count
                extra != null
                metadata.length IS Integer
    3. RETURN produce(7)
""")
    ordinary = run_cli(source)
    assert ordinary.returncode == 0, ordinary.stderr
    artifact = export(source, tmp_path)
    assert artifact["semantic_validate"]["status"] == "PASSED"
    nodes = list(objects(artifact))
    achieve = next(node for node in nodes if node.get("operation") == "ACHIEVE")
    assert "content IS String" in achieve["postconditions"]
    type_check, arithmetic, optional, dynamic = achieve["conditionNodes"]
    assert type_check["operator"] == "IS"
    assert type_check["left"]["type"]["baseType"] == "String"
    assert type_check["assertedType"]["baseType"] == "String"
    assert arithmetic["operator"] == ">="
    assert arithmetic["left"]["operator"] == "+"
    assert arithmetic["left"]["type"]["baseType"] == "Integer"
    assert optional["operator"] == "!="
    assert dynamic["left"]["type"]["baseType"] == "Any"
    assert dynamic["assertedType"]["baseType"] == "Integer"
    apply = next(node for node in nodes if node.get("operation") == "APPLY")
    comparison, = apply["conditionNodes"]
    assert comparison["left"]["type"]["baseType"] == "Integer"
    assert comparison["right"]["callee"] == "audit.produce"
    assert comparison["right"]["type"]["baseType"] == "Integer"
    line = next(i for i, text in enumerate(source.read_text().splitlines(), 1) if "content IS" in text)
    inventory = artifact["source_inventory"]
    assert any(entry["line"] == line and at_pointer(artifact, entry["pointer"]) == type_check for entry in inventory)


def test_dynamic_comparison_requires_evidence_for_export(tmp_path):
    source = write_source(tmp_path, """\
FLOW verify(metadata: Any):
    1. ACHIEVE "Check the length":
        POSTCONDITION: metadata.length >= 0
""")
    ordinary = run_cli(source)
    assert ordinary.returncode == 0, ordinary.stderr
    result = run_cli(source, "--json")
    assert result.returncode == 1 and not result.stdout
    error, = json.loads(result.stderr)["reports"][0]["errors"]
    assert (error["code"], error["severity"]) == ("MissingObservationType", "ERROR")
    assert "Integer" in error["message"]


def test_return_keeps_component_and_nested_flow_calls(tmp_path):
    source = write_source(tmp_path, SIGNATURES + """\
FLOW verify() -> Integer:
    1. RETURN Metrics.compare(produce(7), 5)
""")
    artifact = export(source, tmp_path)
    call = next(node["targetExpression"] for node in objects(artifact)
                if node.get("operation") == "RETURN"
                and node.get("targetExpression", {}).get("kind") == "Call")
    assert call["callee"] == "audit.Metrics.compare"
    assert call["type"]["baseType"] == "Integer"
    nested, offset = call["arguments"]
    assert nested["kind"] == "Call"
    assert nested["callee"] == "audit.produce"
    assert nested["type"]["baseType"] == "Integer"
    assert nested["arguments"][0]["value"] == 7
    assert offset["value"] == 5
    assert any(
        entry["kind"] == "step" and at_pointer(artifact, entry["pointer"]).get("targetExpression") == call
        for entry in artifact["source_inventory"]
    )


@pytest.mark.parametrize(
    "predicate, diagnostic",
    [
        ("item.count == undefined", "undefined"),
        ("item.count == SHA512_HEX(item.count)", "SHA512_HEX"),
        ("item.missing == 7", "missing"),
        ("item.count IS MissingType", "MissingType"),
        ("item.count == produce()", "produce"),
        ('item.count == produce("wrong")', "produce"),
        ('item.count == "wrong"', "Integer"),
        ("item.count != false", "Integer"),
        ("item.count IS String", "String"),
        ("content + 1 >= 2", "String"),
        ("content", "comparison"),
    ],
)
def test_invalid_predicate_blocks_both_validated_routes(tmp_path, predicate, diagnostic):
    source = write_source(tmp_path, SIGNATURES + f"""\
FLOW verify(item: Record, content: String) -> Integer:
    1. APPLY STRATEGY measure(item)
        POSTCONDITION: {predicate}
    2. RETURN 0
""")
    destination = tmp_path / "ast.json"
    destination.write_text("previous artifact", encoding="utf-8")
    location = next(i for i, text in enumerate(source.read_text().splitlines(), 1) if "POSTCONDITION" in text)
    ordinary = run_cli(source)
    exported = run_cli(source, "--ast-sem", "--ast-combine", "--ast-output", str(destination))
    for result in (ordinary, exported):
        assert result.returncode == 1, result.stderr
        assert diagnostic.lower() in result.stderr.lower()
        assert f"{source.name}:{location}:" in result.stderr
    assert ordinary.stderr.split("error[", 1)[1].splitlines()[0] == exported.stderr.split("error[", 1)[1].splitlines()[0]
    assert destination.read_text(encoding="utf-8") == "previous artifact"


def test_syntax_only_inspection_retains_compatibility_extensions(tmp_path):
    source = write_source(tmp_path, SIGNATURES + """\
FLOW verify():
    1. EXECUTE produce(7)
        POSTCONDITION: result == 7
    2. ACHIEVE "Record the outcome":
        POSTCONDITION: "The outcome was recorded"
""")
    result = run_cli(source, "--no-validate", "--json")
    assert result.returncode == 0, result.stderr
    steps = json.loads(result.stdout)["flows"][-1]["steps"]
    assert steps[0]["action"] == "EXECUTE"
    assert steps[1]["postconditions"] == ['"The outcome was recorded"']


@pytest.mark.parametrize(
    "step, diagnostic",
    [
        ('ACHIEVE "Check":\n        POSTCONDITION: "Observed"', "quoted"),
        ("EXECUTE produce(7)", "EXECUTE"),
        ('RECORD "Observed"', "RECORD"),
        ('MATCH content:\n        IS String -> LOG "matched"\n        DEFAULT -> LOG "fallback"', "MATCH"),
    ],
)
def test_unsupported_actions_and_patterns(tmp_path, step, diagnostic):
    source = write_source(tmp_path, SIGNATURES + f"FLOW verify(content: String):\n    1. {step}\n")
    result = run_cli(source)
    assert result.returncode == 1, result.stderr
    assert diagnostic.lower() in result.stderr.lower()
    assert f"{source.name}:" in result.stderr


def test_standard_match_and_quoted_contract_case(tmp_path):
    source = write_source(tmp_path, SIGNATURES + """\
CONTRACT Metrics.compare:
    INPUT: value: Integer, offset: Integer
    OUTPUT: Integer
    BEHAVIORS:
        CASE compared:
            POSTCONDITION: "The comparison preserves the offset"

FLOW verify(content: String) -> Integer:
    1. MATCH content:
        "one" | "two" -> RETURN 1
        CONTAINS "three" -> RETURN 3
        DEFAULT -> RETURN 0

FLOW check(item: Record):
    1. APPLY measure TO item POSTCONDITION: result.count == produce(2 ^ 3)
        POSTCONDITION: result.count / 2 >= 1.0
""")
    export(source, tmp_path)


@pytest.mark.parametrize("changed", ["operator", "operand", "callee"])
def test_source_reconciliation_rejects_changed_semantic_operands(tmp_path, monkeypatch, capsys, changed):
    from Impl import cli
    from Impl.semantic.SemanticASTExporter import SemanticASTExporter

    source = write_source(tmp_path, SIGNATURES + """\
FLOW verify(content: String) -> Integer:
    1. ACHIEVE "Check content":
        POSTCONDITION: content IS String
    2. RETURN produce(7)
""")
    destination = tmp_path / "ast.json"
    relativize = SemanticASTExporter.relativize_dict

    def alter(self, obj, cwd):
        output = relativize(self, obj, cwd)
        if isinstance(output, dict) and output.get("kind") == "SemanticSystem":
            check, returned = output["namespaces"]["audit"]["flows"]["verify"]["pipeline"]
            condition, = check["conditionNodes"]
            if changed == "operator":
                condition["operator"] = "=="
            elif changed == "operand":
                condition["left"]["value"] = "other"
            else:
                returned["targetExpression"]["callee"] = "audit.measure"
        return output

    monkeypatch.setattr(SemanticASTExporter, "relativize_dict", alter)
    monkeypatch.setattr(sys, "argv", ["gasd_parser", "--json", "--ast-output", str(destination), str(source)])
    with pytest.raises(SystemExit) as stopped:
        cli.main()
    assert stopped.value.code == 1
    assert "CPC-RECONCILIATION" in capsys.readouterr().err
    assert not destination.exists()


def test_syntax_only_and_legacy_validation_remain_available(tmp_path):
    body = """\
FLOW verify():
    1. ACHIEVE "Check":
        POSTCONDITION: missing == 1
"""
    source = write_source(tmp_path, body)
    syntax = export(source, tmp_path, "--no-validate")
    assert "semantic_validate" not in syntax
    legacy = write_source(tmp_path, body, HEADER.replace("1.2", "1.1"))
    result = run_cli(legacy)
    assert result.returncode == 0, result.stderr
