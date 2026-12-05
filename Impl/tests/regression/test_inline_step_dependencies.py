"""Executable design, acceptance, regression, and negative coverage for BUG-6."""

import json
import subprocess
import sys
from pathlib import Path
from textwrap import indent

import pytest


ROOT = Path(__file__).resolve().parents[3]


def _run_cli(tmp_path, steps, *flags, version="1.2"):
    source = tmp_path / "inline_dependency.gasd"
    source.write_text(
        f"VERSION {version}\n"
        'CONTEXT: "Verify step dependencies"\n'
        'TARGET: "Go"\n'
        'NAMESPACE: "example.booking"\n'
        "\n"
        "TYPE BookingDecision:\n"
        "    seatCount: Integer\n"
        "\n"
        "FLOW plan_booking(flag: Boolean) -> BookingDecision:\n"
        + indent(steps, "    ") + "\n",
        encoding="utf-8",
    )
    return subprocess.run(
        [sys.executable, "-m", "Impl.cli", "--json", *flags, str(source)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def _dependency(layout, step):
    separator = " " if layout == "inline" else "\n    "
    return f"{separator}DEPENDS_ON STEP {step}"


def _syntactic_steps(tmp_path, steps, version="1.2"):
    result = _run_cli(tmp_path, steps, "--no-validate", version=version)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)["flows"][0]["steps"]


@pytest.mark.parametrize("layout", ["inline", "indented"])
@pytest.mark.parametrize("nested", [False, True], ids=["top-level", "nested"])
def test_semantic_return_operand_and_dependency(tmp_path, layout, nested):
    create_step, return_step = (2, 3) if nested else (1, 2)
    steps = (
        f"{create_step}. CREATE BookingDecision:\n"
        "    seatCount = 5\n"
        f"{return_step}. RETURN BookingDecision{_dependency(layout, create_step)}"
    )
    if nested:
        steps = "1. IF flag:\n" + indent(steps, "    ") + '\n4. THROW "No booking requested"'

    output = tmp_path / "ast.json"
    result = _run_cli(tmp_path, steps, "--ast-output", str(output))
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert json.loads(result.stderr)["semantic_validate"]["status"] == "PASSED"

    ast = json.loads(output.read_text(encoding="utf-8"))
    assert ast["semantic_validate"]["status"] == "PASSED"
    pipeline = ast["namespaces"]["example.booking"]["flows"]["plan_booking"]["pipeline"]
    if nested:
        conditional, _ = pipeline
        assert conditional["operation"] == "IF"
        pipeline = conditional["subSteps"]
    _, returned = pipeline
    assert returned["operation"] == "RETURN"
    assert returned["targetExpression"]["value"] == "BookingDecision"
    assert returned["dependsOn"] == [str(create_step)]


def test_syntactic_export_keeps_dependency_order(tmp_path):
    steps = _syntactic_steps(
        tmp_path,
        '1. LOG "start"\n'
        '2. LOG "ready" DEPENDS_ON STEP 1\n'
        "3. RETURN BookingDecision DEPENDS_ON STEP 2, STEP 1",
    )
    _, logged, returned = steps
    assert returned["target"] == "BookingDecision"
    assert returned["dependsOn"] == ["2", "1"]
    assert logged["target"] == '"ready"'
    assert logged["dependsOn"] == ["1"]


@pytest.mark.parametrize("version", ["1.1", "1.2"])
@pytest.mark.parametrize("operand", ["DEPENDS_ON", "record.DEPENDS_ON", '"DEPENDS_ON STEP 99"'])
def test_unambiguous_return_operands(tmp_path, version, operand):
    [returned] = _syntactic_steps(tmp_path, f"1. RETURN {operand}", version=version)
    assert returned["action"] == "RETURN"
    assert returned["target"] == operand
    assert returned["dependsOn"] == []


@pytest.mark.parametrize("layout", ["inline", "indented"])
@pytest.mark.parametrize("code", ["LINT-008", "LINT-009"])
def test_invalid_dependencies_prevent_semantic_export(tmp_path, layout, code):
    steps = "1. CREATE BookingDecision:\n    seatCount = 5\n"
    if code == "LINT-008":
        reference = 99
    else:
        steps += "    DEPENDS_ON STEP 2\n"
        reference = 1
    steps += f"2. RETURN BookingDecision{_dependency(layout, reference)}"

    output = tmp_path / "ast.json"
    result = _run_cli(tmp_path, steps, "--ast-output", str(output))
    assert result.returncode == 1, result.stderr
    assert result.stdout == ""
    assert not output.exists()

    report = json.loads(result.stderr)
    assert report["semantic_validate"]["status"] == "FAILED"
    [diagnostic] = report["reports"][0]["errors"]
    assert diagnostic["code"] == code
    assert diagnostic["severity"] == "ERROR"
    if code == "LINT-008":
        assert "'99'" in diagnostic["message"]
        assert diagnostic["location"]["line"] == (12 if layout == "inline" else 13)
