import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[3]


def write_spec(directory, name, body, *, version="1.2", namespace="audit"):
    source = directory / f"{name}.gasd"
    source.write_text(
        f'VERSION {version}\nCONTEXT: "Check step annotations and proof inputs"\n'
        f'TARGET: "Python3"\nNAMESPACE: "{namespace}"\n\n{body}',
        encoding="utf-8",
    )
    return source


def run_cli(source, *options):
    return subprocess.run(
        [sys.executable, "-m", "Impl.cli", *options, str(source)],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )


def source_position(source, token):
    return next(
        (line_no, line.index(token))
        for line_no, line in enumerate(source.read_text(encoding="utf-8").splitlines(), 1)
        if token in line
    )


@pytest.mark.parametrize("version", ["1.2", "1.2.1"])
def test_missing_step_alias_fails_validation_and_preserves_ast(tmp_path, version):
    source = write_spec(
        tmp_path, "missing", 'FLOW repro():\n    1. LOG "Observe" @trace #AT-MISSING\n',
        version=version,
    )
    ordinary = run_cli(source)
    assert ordinary.returncode == 1
    assert "LINT-011" in ordinary.stdout + ordinary.stderr

    destination = tmp_path / "spec.ast.json"
    previous = b'{"previous": true}\n'
    destination.write_bytes(previous)
    expected_line, expected_column = source_position(source, "@trace")
    export = run_cli(
        source, "--ast-sem", "--ast-combine", "--json",
        "--ast-output", str(destination),
    )
    assert export.returncode == 1
    assert export.stdout == ""
    assert destination.read_bytes() == previous
    report = json.loads(export.stderr)
    assert report["failureCount"] == 1
    assert report["semantic_validate"]["status"] == "FAILED"
    assert "semantic_ast_sha512" not in report
    error, = report["reports"][0]["errors"]
    assert (error["code"], error["severity"]) == ("LINT-011", "ERROR")
    assert (error["location"]["line"], error["location"]["column"]) == (
        expected_line, expected_column
    )


@pytest.mark.parametrize("steps", [
    pytest.param(
        '    1. LOG "two traces" @trace #AT-FIRST AS FIRST @trace #AT-MISSING\n',
        id="second-annotation",
    ),
    pytest.param(
        '    1. IF value >= 0:\n        2. LOG "nested" @trace #AT-MISSING\n',
        id="if-step",
    ),
    pytest.param(
        '    1. IF value >= 0:\n        2. LOG "success"\n    ELSE:\n'
        '        3. LOG "fallback" @trace #AT-MISSING\n',
        id="else-step",
    ),
    pytest.param(
        '    1. ENSURE value >= 0 OTHERWISE THROW InvalidValue @trace #AT-MISSING\n',
        id="otherwise",
    ),
    pytest.param(
        '    1. MATCH value:\n        0 -> LOG "zero" @trace #AT-MISSING\n'
        '        DEFAULT -> LOG "other"\n',
        id="match-arm",
    ),
    pytest.param(
        '    1. ACHIEVE "Check input":\n        POSTCONDITION: value >= 0\n'
        '        ON_ERROR: THROW InvalidValue @trace #AT-MISSING\n',
        id="on-error-action",
    ),
    pytest.param(
        '    1. ACHIEVE "Check input":\n        POSTCONDITION: value >= 0\n'
        '        ON_ERROR:\n            2. LOG "Recover" @trace #AT-MISSING\n',
        id="on-error-step",
    ),
])
def test_step_alias_error_is_at_the_unaliased_annotation(tmp_path, steps):
    source = write_spec(tmp_path, "branch", "FLOW repro(value: Integer):\n" + steps)
    result = run_cli(source, "--ast-combine", "--json")
    assert result.returncode == 1
    assert result.stdout == ""
    report = json.loads(result.stderr)
    error, = report["reports"][0]["errors"]
    assert (error["code"], error["severity"]) == ("LINT-011", "ERROR")
    assert (error["location"]["line"], error["location"]["column"]) == source_position(
        source, "@trace #AT-MISSING"
    )


def test_unaliased_step_remains_valid_in_legacy_and_syntax_only_modes(tmp_path):
    body = 'FLOW repro():\n    1. LOG "Observe" @trace #AT-LEGACY\n'
    legacy = write_spec(tmp_path, "legacy", body, version="1.1")
    result = run_cli(legacy, "--ast-combine", "--json")
    assert result.returncode == 0, result.stderr
    ast = json.loads(result.stdout)
    assert ast["semantic_validate"]["status"] == "PASSED"
    annotation, = (entry for entry in ast["source_inventory"] if entry["kind"] == "annotation")
    assert annotation["alias"] is None

    syntax_input = write_spec(tmp_path, "syntax", body)
    result = run_cli(syntax_input, "--no-validate", "--json")
    assert result.returncode == 0, result.stderr
    assert "LINT-011" not in result.stderr
    assert "semantic_validate" not in json.loads(result.stdout)


def test_two_aliased_step_annotations_keep_distinct_source_occurrences(tmp_path):
    source = write_spec(
        tmp_path, "aliased", 'FLOW repro():\n'
        '    1. LOG "Observe" @trace #AT-FIRST AS FIRST @trace #AT-SECOND AS SECOND\n',
    )
    result = run_cli(source, "--ast-combine", "--json")
    assert result.returncode == 0, result.stderr
    ast = json.loads(result.stdout)
    assert ast["semantic_validate"]["status"] == "PASSED"
    step_pointer = "/namespaces/audit/flows/repro/pipeline/0"
    step = ast["namespaces"]["audit"]["flows"]["repro"]["pipeline"][0]
    entries = [entry for entry in ast["source_inventory"] if entry["kind"] == "annotation"]
    assert len(entries) == len(step["annotations"]) == 2
    for index, alias in enumerate(("FIRST", "SECOND")):
        annotation = step["annotations"][index]
        entry = entries[index]
        assert entry["pointer"] == f"{step_pointer}/annotations/{index}"
        assert entry["owner"] == "audit.repro.step[1]"
        assert entry["alias"] == annotation["alias"] == alias
        assert annotation["scope"] == "STEP"
        assert annotation["arguments"]["value"] == f"#AT-{alias}"
        assert (entry["line"], entry["column"]) == source_position(source, f"@trace #AT-{alias}")


@pytest.fixture
def pox_command():
    executable = shutil.which("pox")
    if not executable:
        pytest.skip("POX CLI is not installed")
    return executable


@pytest.mark.parametrize("body", [
    'FLOW repro():\n    1. LOG "Observe" @trace #AT-STEP AS TRACE_ALIAS\n',
    'FLOW repro(value: Integer):\n    1. ACHIEVE "Check input":\n'
    '        POSTCONDITION: value >= 0\n',
], ids=["aliased-trace", "typed-postcondition"])
def test_pox_extracts_proofs_from_valid_step_controls(tmp_path, pox_command, body):
    source = write_spec(tmp_path, "control", body)
    destination = tmp_path / "control.ast.json"
    export = run_cli(source, "--ast-combine", "--ast-output", str(destination))
    assert export.returncode == 0, export.stderr
    pot = tmp_path / "control.pot.json"
    proof = subprocess.run(
        [pox_command, str(destination), "--pot-output", str(pot)],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert proof.returncode == 0, proof.stderr
    assert pot.stat().st_size > 0
    assert (tmp_path / "lean_pos.lean").stat().st_size > 0


@pytest.mark.parametrize("imported", [False, True], ids=["entry", "transitive-import"])
def test_parser_rejects_quoted_step_at_its_source(tmp_path, imported):
    quoted = '"The input is nonnegative"'
    provider = "COMPONENT LeafService:\n    INTERFACE:\n        check() -> String\n"
    leaf = write_spec(
        tmp_path, "leaf", provider + 'FLOW repro(value: Integer):\n'
        f'    1. ACHIEVE "Check input":\n        POSTCONDITION: {quoted}\n',
        namespace="leaf",
    )
    entry = leaf
    if imported:
        contract = (
            "    OUTPUT: String\n    BEHAVIORS:\n        CASE check:\n"
            '            POSTCONDITION: result == "ok"\n'
        )
        write_spec(
            tmp_path, "middle", 'IMPORT "leaf.gasd" AS Leaf\n'
            "CONTRACT Leaf.LeafService.check:\n" + contract
            + provider.replace("LeafService", "MiddleService"), namespace="middle",
        )
        entry = write_spec(
            tmp_path, "entry", 'IMPORT "middle.gasd" AS Middle\n'
            "CONTRACT Middle.MiddleService.check:\n" + contract,
        )

    line, column = source_position(leaf, quoted)
    destination = tmp_path / "quoted.ast.json"
    previous = b"previous AST"
    destination.write_bytes(previous)
    export = run_cli(entry, "--ast-combine", "--json", "--ast-output", str(destination))
    assert export.returncode == 1, export.stderr
    assert export.stdout == ""
    assert destination.read_bytes() == previous
    report = json.loads(export.stderr)
    assert report["semantic_validate"]["status"] == "FAILED"
    leaf_report, = (item for item in report["reports"] if Path(item["sourceFile"]).name == leaf.name)
    error, = leaf_report["errors"]
    assert error["code"] == "QuotedStepPostcondition"
    assert (error["location"]["line"], error["location"]["column"]) == (line, column)
