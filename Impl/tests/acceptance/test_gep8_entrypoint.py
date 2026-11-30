import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[3]
HEADER = 'VERSION 1.2\nCONTEXT: "Command-line application"\nTARGET: "Go"\n'
GREET = '''FLOW greet():
    1. ACHIEVE "Write Hello, World! followed by a newline to standard output":
        POSTCONDITION:
            stdout.line_count == 1
            stdout.last_line == "Hello, World!"
'''
OTHER = 'FLOW other() -> String:\n    1. RETURN "unused"\n'
SERVICE = 'COMPONENT Service:\n    INTERFACE:\n        ping() -> Void\n'
EXPORT_OPTIONS = ("--ast-combine", "--json", "--ast-output")


def _write(directory, name, source):
    (directory / name).write_text(source, encoding="utf-8")
    return name


def _run(directory, *args):
    return subprocess.run(
        [sys.executable, "-m", "Impl.cli", *args],
        cwd=directory,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
        capture_output=True,
    )


def _semantic(directory, *args):
    result = _run(directory, "--json", *args)
    assert result.returncode == 0, result.stderr.decode()
    return json.loads(result.stdout)


def _export_args(option, output):
    return (option, output.name) if option == "--ast-output" else (option,)


def _export_bytes(result, option, output):
    assert result.returncode == 0, result.stderr.decode()
    if option == "--ast-output":
        assert not result.stdout
        return output.read_bytes()
    return result.stdout


def _errors(result):
    assert result.returncode == 1, result.stderr.decode()
    assert not result.stdout
    report = json.loads(result.stderr)
    assert not report["success"]
    return [(item["sourceFile"], error) for item in report["reports"] for error in item["errors"]]


def _import(path, alias):
    return f'IMPORT "{path}" AS {alias}\n' + f"""CONTRACT {alias}.Service.ping:
    OUTPUT: Void
    BEHAVIORS:
        CASE passes:
            POSTCONDITION: result == void
"""


def test_hello_world_and_explicit_selection_survive_both_exports(tmp_path):
    """AT-GEP8-001 and AT-GEP8-002."""
    header = HEADER + 'NAMESPACE: "example.hello"\n'
    path = _write(tmp_path, "hello.gasd", header + "ENTRYPOINT: greet\n" + GREET + OTHER)
    syntax = _semantic(tmp_path, "--no-validate", path)
    directive, = [item for item in syntax["directives"] if item["directiveType"] == "ENTRYPOINT"]
    assert (directive["values"], directive["line"], directive["column"]) == (["greet"], 5, 0)

    expected = {"document_path": path, "flow_name": "greet"}
    executable = _semantic(tmp_path, path)
    assert executable["entrypoint"] == expected
    assert executable["compilationUnit"]["fileNodes"][path]["entrypoint"] == expected
    assert "greet" in executable["namespaces"]["example.hello"]["flows"]

    _write(tmp_path, path, header + OTHER + GREET + "ENTRYPOINT: greet\n")
    assert _semantic(tmp_path, path)["entrypoint"] == expected


@pytest.mark.parametrize("version", ["1.2", "1.2.0", "1.2.1"])
def test_typed_startup_flow_uses_ordinary_validation(tmp_path, version):
    """AT-GEP8-006, with target checks left to downstream generation per NT-GEP8-005/006."""
    path = _write(
        tmp_path, "typed.gasd",
        HEADER.replace("1.2", version).replace('"Go"', '"Hosted DSL"')
        + 'NAMESPACE: "example.typed"\nENTRYPOINT: greet\n'
        + "FLOW greet(name: String) -> String:\n    1. RETURN name\n",
    )
    ast = _semantic(tmp_path, path)
    assert ast["entrypoint"] == {"document_path": path, "flow_name": "greet"}
    doc = ast["compilationUnit"]["fileNodes"][path]
    assert any(item["directive"] == "TARGET" and item["values"] == ['"Hosted DSL"'] for item in doc["directives"])
    flow = ast["namespaces"]["example.typed"]["flows"]["greet"]
    assert [(item["name"], item["typeRef"]["baseType"]) for item in flow["inputs"]] == [("name", "String")]
    assert flow["output"]["baseType"] == "String"


def test_native_launch_name_remains_an_ordinary_flow_name(tmp_path):
    """Parser handoff for AT-GEP8-004, AT-GEP8-007, and AT-GEP8-009."""
    path = _write(
        tmp_path, "main.gasd",
        HEADER + 'NAMESPACE: "example.cli"\nENTRYPOINT: main\n'
        + "FLOW main(args: List<String>) -> Integer:\n"
        + "    1. IF args.length == 0:\n        1. RETURN 2\n    2. RETURN 0\n"
        + "FLOW caller(args: List<String>) -> Integer:\n    1. RETURN main(args)\n",
    )
    ast = _semantic(tmp_path, path)
    assert ast["entrypoint"] == {"document_path": path, "flow_name": "main"}
    flows = ast["namespaces"]["example.cli"]["flows"]
    assert flows["main"]["inputs"][0]["typeRef"]["args"][0]["baseType"] == "String"
    assert flows["main"]["output"]["baseType"] == "Integer"
    assert "main" in json.dumps(flows["caller"]["pipeline"])


@pytest.mark.parametrize("option", EXPORT_OPTIONS)
def test_combined_executable_deduplicates_transitive_and_direct_sources(tmp_path, option):
    """AT-GEP8-003 and BUG-11."""
    leaf = _write(tmp_path, "leaf.gasd", HEADER + 'NAMESPACE: "leaf"\nENTRYPOINT: greet\n' + SERVICE + GREET)
    bridge = _write(tmp_path, "bridge.gasd", HEADER + 'NAMESPACE: "bridge"\n' + _import(leaf, "Leaf") + SERVICE)
    first = _write(tmp_path, "first.gasd", HEADER + 'NAMESPACE: "first"\n' + _import(bridge, "Bridge") + OTHER)
    second = _write(tmp_path, "second.gasd", HEADER + 'NAMESPACE: "second"\n' + _import(leaf, "Leaf") + OTHER)
    alias = tmp_path / "alias.gasd"
    alias.symlink_to(leaf)
    output = tmp_path / "ast.json"
    for files in [(first,), (first, bridge, second, leaf, alias.name), (alias.name, leaf, second, bridge, first)]:
        result = _run(tmp_path, *_export_args(option, output), *files)
        payload = _export_bytes(result, option, output)
        ast = json.loads(payload)
        expected = {"document_path": leaf, "flow_name": "greet"}
        assert ast["entrypoint"] == ast["compilationUnit"]["fileNodes"][leaf]["entrypoint"] == expected
        assert [item["path"] for item in ast["source_inventory"] if item["kind"] == "entrypoint"] == [leaf]
        assert ast["semantic_validate"]["status"] == "PASSED"
        assert hashlib.sha512(payload).hexdigest().encode() in result.stderr


@pytest.mark.parametrize("option", EXPORT_OPTIONS)
def test_no_entrypoint_in_executable_or_library_is_valid(tmp_path, option):
    """AT-GEP8-005, RT-GEP8-001, and BUG-11."""
    files = [
        _write(tmp_path, "first.gasd", HEADER + 'NAMESPACE: "first"\n' + GREET),
        _write(tmp_path, "second.gasd", HEADER + 'NAMESPACE: "second"\n' + OTHER),
    ]
    output = tmp_path / "ast.json"
    result = _run(tmp_path, *_export_args(option, output), *files)
    ast = json.loads(_export_bytes(result, option, output))
    assert ast["kind"] == "SemanticSystem"
    assert "entrypoint" not in ast
    assert set(ast["compilationUnit"]["fileNodes"]) == set(files)
    assert all("entrypoint" not in doc for doc in ast["compilationUnit"]["fileNodes"].values())


@pytest.mark.parametrize("option", EXPORT_OPTIONS)
def test_combined_syntax_only_export_preserves_independent_declarations(tmp_path, option):
    """BUG-11 and RT-PARSER-013-02."""
    first = _write(tmp_path, "first.gasd", HEADER + 'NAMESPACE: "first"\nENTRYPOINT: greet\n' + GREET)
    second = _write(tmp_path, "second.gasd", HEADER + 'NAMESPACE: "second"\nENTRYPOINT: other\n' + OTHER)
    output = tmp_path / "ast.json"
    result = _run(tmp_path, *_export_args(option, output), "--no-validate", first, second)
    documents = json.loads(_export_bytes(result, option, output))
    assert len(documents) == 2
    assert {
        (tuple(directive["values"]), directive["line"], directive["column"])
        for document in documents
        for directive in document["directives"]
        if directive["directiveType"] == "ENTRYPOINT"
    } == {(("greet",), 5, 0), (("other",), 5, 0)}
    assert all({"entrypoint", "semantic_validate", "source_inventory"}.isdisjoint(doc) for doc in documents)
    assert b"semantic_ast_sha512" not in result.stderr


def test_source_inventory_and_fingerprints_cover_the_selection(tmp_path):
    path = _write(tmp_path, "app.gasd", HEADER + "ENTRYPOINT: greet\n" + GREET + OTHER)
    output = tmp_path / "app.json"
    stdout = _run(tmp_path, "--json", path)
    file = _run(tmp_path, "--json", "--ast-output", output.name, path)
    assert stdout.returncode == file.returncode == 0, (stdout.stderr, file.stderr)
    assert not file.stdout
    artifacts = (stdout.stdout, output.read_bytes())
    for result, artifact in zip((stdout, file), artifacts):
        ast = json.loads(artifact)
        report = json.loads(result.stderr)
        assert report["semantic_ast_sha512"] == hashlib.sha512(artifact).hexdigest()
        occurrence, = [item for item in ast["source_inventory"] if item["kind"] == "entrypoint"]
        assert (occurrence["path"], occurrence["line"], occurrence["column"]) == (path, 4, 0)
        selected = ast
        for part in occurrence["pointer"].split("/")[1:]:
            selected = selected[part.replace("~1", "/").replace("~0", "~")]
        assert selected == ast["entrypoint"]
    stdout_ast, file_ast = map(json.loads, artifacts)
    assert stdout_ast["entrypoint"] == file_ast["entrypoint"]
    assert stdout_ast["source_inventory"] == file_ast["source_inventory"]
    old_digest = stdout_ast["semantic_validate"]["semantic_ast_content_sha512"]
    _write(tmp_path, path, HEADER + "ENTRYPOINT: other\n" + GREET + OTHER)
    ast = _semantic(tmp_path, path)
    assert ast["semantic_validate"]["semantic_ast_content_sha512"] != old_digest


@pytest.mark.parametrize("version", ["1.1", "1.2"])
def test_entrypoint_remains_a_soft_keyword(tmp_path, version):
    """RT-GEP8-001."""
    declaration = "ENTRYPOINT: ENTRYPOINT\n" if version == "1.2" else ""
    path = _write(
        tmp_path, "soft.gasd", HEADER.replace("1.2", version) + declaration
        + "FLOW ENTRYPOINT() -> String:\n    1. RETURN \"ok\"\n"
        + "FLOW caller() -> String:\n    1. RETURN ENTRYPOINT()\n",
    )
    result = _run(tmp_path, path)
    assert result.returncode == 0, result.stderr.decode()


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (HEADER + 'ENTRYPOINT: "greet"\n' + GREET, "SYNTAX"),
        (HEADER + "ENTRYPOINT: example.greet\n" + GREET, "SYNTAX"),
        (HEADER.replace('TARGET: "Go"\n', 'ENTRYPOINT: greet\nTARGET: "Go"\n') + GREET, "SYNTAX"),
        (HEADER + "COMPONENT App:\n    ENTRYPOINT: greet\n" + GREET, "SYNTAX"),
        (HEADER + "ENTRYPOINT: greet\nENTRYPOINT: greet\n" + GREET, "ENTRYPOINT-DUPLICATE"),
        (HEADER + "ENTRYPOINT: absent\n" + GREET, "ENTRYPOINT-UNRESOLVED"),
        (HEADER + "ENTRYPOINT: Greet\n" + GREET, "ENTRYPOINT-UNRESOLVED"),
        (HEADER + "ENTRYPOINT: greet\n" + GREET + GREET, "ENTRYPOINT-AMBIGUOUS"),
        (HEADER.replace("1.2", "1.1") + "ENTRYPOINT: greet\n" + GREET, "ENTRYPOINT-VERSION"),
        (HEADER.split("\n", 1)[1] + "ENTRYPOINT: greet\n" + GREET, "ENTRYPOINT-VERSION"),
    ],
)
def test_invalid_document_entrypoint(tmp_path, source, expected):
    """NT-GEP8-001."""
    path = _write(tmp_path, "bad.gasd", source)
    assert expected in {error.get("code") or error["type"] for _, error in _errors(_run(tmp_path, "--json", path))}


def test_imported_only_flow_does_not_resolve(tmp_path):
    """NT-GEP8-001."""
    leaf = _write(tmp_path, "leaf.gasd", HEADER + 'NAMESPACE: "leaf"\n' + SERVICE + GREET)
    root = _write(tmp_path, "root.gasd", HEADER + "ENTRYPOINT: greet\n" + _import(leaf, "Leaf") + OTHER)
    errors = _errors(_run(tmp_path, "--json", root))
    assert [(error["code"], error["location"]["line"]) for _, error in errors] == [("ENTRYPOINT-UNRESOLVED", 4)]


def test_selected_flow_still_reports_ordinary_flow_errors(tmp_path):
    """NT-GEP8-001."""
    bad_flow = 'FLOW greet():\n    1. ACHIEVE "Write without a postcondition"\n'
    path = _write(tmp_path, "bad_flow.gasd", HEADER + "ENTRYPOINT: greet\n" + bad_flow)
    assert "LINT-001" in {error["code"] for _, error in _errors(_run(tmp_path, "--json", path))}


@pytest.mark.parametrize("namespaces", [("shared", "shared"), ("first", "second"), ("", "")])
@pytest.mark.parametrize("same_identifier", [True, False])
def test_combined_duplicate_reports_each_location(tmp_path, namespaces, same_identifier):
    """NT-GEP8-004."""
    first, second = [
        _write(
            tmp_path, f"{index}.gasd",
            HEADER + (f'NAMESPACE: "{namespace}"\n' if namespace else "")
            + ("ENTRYPOINT: greet\n" + GREET if index == 0 or same_identifier else "ENTRYPOINT: other\n" + OTHER),
        )
        for index, namespace in enumerate(namespaces)
    ]
    errors = _errors(_run(tmp_path, "--json", second, first))
    locations = {(path, error["location"]["line"]) for path, error in errors if error["code"] == "ENTRYPOINT-DUPLICATE"}
    assert locations == {(first, 4 + bool(namespaces[0])), (second, 4 + bool(namespaces[1]))}


def test_validation_without_export_allows_independent_selections_by_default(tmp_path):
    """RT-GEP8-001."""
    first = _write(tmp_path, "first.gasd", HEADER + 'NAMESPACE: "first"\nENTRYPOINT: greet\n' + GREET)
    second = _write(tmp_path, "second.gasd", HEADER + 'NAMESPACE: "second"\nENTRYPOINT: other\n' + OTHER)
    result = _run(tmp_path, first, second)
    assert result.returncode == 0, result.stderr.decode()
    assert not result.stdout


@pytest.mark.parametrize("option", EXPORT_OPTIONS)
def test_transitive_conflict_blocks_publication_and_reports_repetitions(tmp_path, option):
    """NT-GEP8-004 and BUG-11."""
    leaf = _write(tmp_path, "leaf.gasd", HEADER + 'NAMESPACE: "leaf"\nENTRYPOINT: greet\n' + SERVICE + GREET)
    bridge = _write(tmp_path, "bridge.gasd", HEADER + 'NAMESPACE: "bridge"\n' + _import(leaf, "Leaf") + SERVICE)
    root = _write(
        tmp_path, "root.gasd",
        HEADER + 'ENTRYPOINT: other\nENTRYPOINT: other\n' + _import(bridge, "Bridge") + OTHER,
    )
    output = tmp_path / "ast.json"
    output.write_bytes(b"previous output")
    result = _run(tmp_path, *_export_args(option, output), root)
    assert result.returncode == 1, result.stderr.decode()
    assert not result.stdout
    assert b"semantic_ast_sha512" not in result.stderr
    locations = {(root, 4, 0), (root, 5, 0), (leaf, 5, 0)}
    if option == "--json":
        errors = _errors(result)
        assert len(errors) == 3
        assert {(path, error["location"]["line"], error["location"]["column"])
                for path, error in errors if error["code"] == "ENTRYPOINT-DUPLICATE"} == locations
    else:
        assert result.stderr.count(b"ENTRYPOINT-DUPLICATE") == 3
        for path, line, column in locations:
            assert f"{path}:{line}:{column}".encode() in result.stderr
    if option == "--ast-output":
        assert output.read_bytes() == b"previous output"
        missing = tmp_path / "new.json"
        assert _run(tmp_path, "--ast-output", missing.name, root).returncode == 1
        assert not missing.exists()


def test_semantic_api_selects_executable_validation(tmp_path):
    from Impl.ast.ASTGenerator import ASTGenerator
    from Impl.parser.ParseTreeAPI import ParseTreeAPI
    from Impl.semantic.EntrypointResolver import EntrypointValidationError
    from Impl.semantic.SemanticPipeline import SemanticPipeline

    sources = [
        (tmp_path / "first.gasd", HEADER + 'NAMESPACE: "first"\nENTRYPOINT: greet\n' + GREET),
        (tmp_path / "second.gasd", HEADER + 'NAMESPACE: "second"\nENTRYPOINT: other\n' + OTHER),
    ]
    documents = []
    for path, source in sources:
        tree, report = ParseTreeAPI().parse(source, str(path))
        assert not report.has_errors()
        documents.append(ASTGenerator(str(path)).visit(tree))

    assert SemanticPipeline().run(documents).entrypoint is None
    selected = SemanticPipeline().run([documents[0], documents[0]], executable=True)
    assert selected.entrypoint.to_dict() == {"document_path": str(sources[0][0].resolve()), "flow_name": "greet"}

    pipeline = SemanticPipeline()
    with pytest.raises(EntrypointValidationError) as failure:
        pipeline.run(documents, executable=True)
    assert pipeline.get_reporter().errors == failure.value.diagnostics
    assert {(error.location.file, error.location.startLine) for error in failure.value.diagnostics} == {
        (str(path.resolve()), 5) for path, _ in sources
    }
