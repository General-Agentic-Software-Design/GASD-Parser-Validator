import pytest
import subprocess
import os
import json
import tempfile

# The project root — pytest is always invoked from here
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))

def run_cli(*args, input_content=None, file_paths=None):
    """Helper to invoke the CLI and return the result."""
    paths = []
    if file_paths:
        paths = file_paths
    else:
        tmp = tempfile.NamedTemporaryFile(suffix=".gasd", delete=False, mode="w")
        tmp.write(input_content or 'CONTEXT: "Test"\nTARGET: "Py"\n')
        tmp.close()
        paths = [tmp.name]

    result = subprocess.run(
        ["python3", "-m", "Impl.cli", *paths, *args],
        capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": PROJECT_ROOT},
        cwd=PROJECT_ROOT
    )
    
    # Return paths so they can be cleaned up
    return result, paths

def cleanup(paths):
    for p in paths:
        if os.path.exists(p):
            os.unlink(p)

def test_cli_version_matches_12():
    """A project file and its 1.2 selector agree."""
    content = 'VERSION 1.2\nCONTEXT: "Test"\nTARGET: "Py"\nTYPE T: f: String\n'
    result, paths = run_cli("--gasd-ver", "1.2", input_content=content)
    try:
        assert result.returncode == 0, result.stderr
        assert "LINT-013" not in result.stderr
    finally:
        cleanup(paths)


def test_cli_version_mismatch_12_vs_11():
    """AT-V2-119: --gasd-ver 1.2 Override on VERSION 1.1 file results in LINT-013."""
    content = 'VERSION 1.1\nCONTEXT: "Test"\nTARGET: "Py"\nTYPE T: f: String\n'
    result, paths = run_cli("--gasd-ver", "1.2", input_content=content)
    try:
        assert result.returncode == 1
        assert result.stderr.count("LINT-013") == 1
        assert "Version mismatch" in result.stderr
    finally:
        cleanup(paths)

def test_cli_version_defaulting_to_12():
    """AT-V2-120: No flag on empty version file defaults to 1.2 (strict rules)."""
    # ACHIEVE without POSTCONDITION is LINT-001 error in 1.2
    content = 'CONTEXT: "Test"\nTARGET: "Py"\nFLOW f():\n  1. ACHIEVE "Missing Post"\n'
    result, paths = run_cli(input_content=content)
    try:
        assert result.returncode == 1
        assert "LINT-001" in result.stderr
        assert "POSTCONDITION" in result.stderr
    finally:
        cleanup(paths)


def test_version_mismatch_report_is_attached_to_its_file(tmp_path):
    good = tmp_path / "first.gasd"
    bad = tmp_path / "second.gasd"
    directives = 'CONTEXT: "Test"\nTARGET: "Py"\n'
    good.write_text(f"VERSION 1.2\n{directives}TYPE Current: value: String\n", encoding="utf-8")
    bad.write_text(f"VERSION 1.1\n{directives}TYPE Legacy: value: String\n", encoding="utf-8")
    result, _ = run_cli("--gasd-ver", "1.2", "--json", file_paths=[str(good), str(bad)])
    assert result.returncode == 1
    reports = json.loads(result.stderr)["reports"]
    assert [(report["success"], [error["code"] for error in report["errors"]])
            for report in reports] == [(True, []), (False, ["LINT-013"])]

def test_cli_version_batch_12(tmp_path):
    """AT-V2-121. Both unversioned and explicitly versioned files use 1.2 rules."""
    sources = []
    for name, header in [("first", "VERSION 1.2\n"), ("second", "")]:
        path = tmp_path / f"{name}.gasd"
        path.write_text(
            f'{header}CONTEXT: "Batch"\nTARGET: "P"\nFLOW {name}():\n    1. ACHIEVE "Task"\n',
            encoding="utf-8",
        )
        sources.append(str(path))
    result, _ = run_cli("--gasd-ver", "1.2", file_paths=sources)
    assert result.returncode == 1
    assert result.stderr.count("error[SEMANTIC LINT-001]") == 2
    assert "Failed:          2" in result.stderr


def test_gep6_enforcement_lint_001():
    """AT-V2-122: --gasd-ver 1.2 enforces LINT-001 (Missing POSTCONDITION)."""
    content = 'VERSION 1.2\nCONTEXT: "Test"\nTARGET: "Py"\nFLOW f():\n  1. ACHIEVE "No Post"\n'
    result, paths = run_cli("--gasd-ver", "1.2", input_content=content)
    try:
        assert result.returncode == 1
        assert "LINT-001" in result.stderr
    finally:
        cleanup(paths)

def test_gep6_enforcement_lint_002():
    """AT-V2-123: --gasd-ver 1.2 enforces LINT-002 (Missing CONTRACT)."""
    # Create the imported file in a temporary location
    other_path = os.path.join(tempfile.gettempdir(), "other_v2_acceptance.gasd")
    with open(other_path, "w") as f:
        f.write('VERSION 1.2\nCONTEXT: "Other"\nTARGET: "Py"\nNAMESPACE: "Other"\n')
        
    content = f'VERSION 1.2\nCONTEXT: "Test"\nTARGET: "Py"\nIMPORT "{other_path}"\n'
    result, paths = run_cli("--gasd-ver", "1.2", input_content=content)
    try:
        assert result.returncode == 1
        assert "LINT-002" in result.stderr
    finally:
        cleanup(paths)
        if os.path.exists(other_path):
            os.unlink(other_path)

def test_gep6_enforcement_lint_011():
    """AT-V2-124: --gasd-ver 1.2 enforces LINT-011 (Missing AS identifier)."""
    content = 'VERSION 1.2\nCONTEXT: "Test"\nTARGET: "Py"\n@retry(3)\nTYPE T: f: String\n'
    result, paths = run_cli("--gasd-ver", "1.2", input_content=content)
    try:
        assert result.returncode == 1
        assert "LINT-011" in result.stderr
    finally:
        cleanup(paths)

# --- Flag Consolidation (US-PARSER-007) ---

def test_cli_ast_flag_removal():
    """AT-PARSER-007-01. The CLI rejects the removed AST flag."""
    result, paths = run_cli("--ast", input_content='VERSION 1.2\n')
    try:
        assert result.returncode == 1
        assert "unrecognized arguments: --ast" in result.stderr or "unknown argument" in result.stderr
    finally:
        cleanup(paths)

def test_cli_default_mode_is_semantic():
    """AT-PARSER-007-02: Running without AST flags still produces a Semantic AST (default)."""
    # Simply running with --json should show Semantic AST structure in Phase 4
    # For Ph3, we verify it doesn't fail.
    result, paths = run_cli("--json", input_content='VERSION 1.2\nNAMESPACE: "T"\n')
    try:
        assert result.returncode == 0
    finally:
        cleanup(paths)

def test_cli_no_validate_skips_deep_checks():
    """AT-PARSER-007-03: Running with --no-validate skips semantic validation checks."""
    # LINT-001 error (Missing Post) should be skipped
    content = 'VERSION 1.2\nNAMESPACE: "T"\nFLOW f():\n  1. ACHIEVE "Task"\n'
    result, paths = run_cli("--no-validate", input_content=content)
    try:
        # Should pass even though POSTCONDITION is missing
        assert result.returncode == 0
    finally:
        cleanup(paths)
