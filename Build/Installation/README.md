# GASD Parser-Validator Installation

Version 2.2.19

## Prerequisites

- Python 3.9+
- `antlr4-python3-runtime==4.13.1`

## Installation
From this directory, run:
```bash
python3 -m pip install dist/gasd_parser-2.2.19-py3-none-any.whl
```

## Running the Parser

The standard commands use the updated source checks automatically. Project verification uses POX 1.2.14 and Lean 4.35.0 to verify the two proof pairs. Normal parsing and AST export require only the Python package and its dependencies.

Once installed, use:
```bash
gasd_parser file.gasd
```
To write the AST as JSON on stdout:
```bash
gasd_parser --json file.gasd > ast.json
```

To write the same AST format directly to a file and capture the JSON validation report on stderr:
```bash
gasd_parser --json --ast-output ast.json file.gasd 2> parse-report.json
```

Source reconciliation runs automatically for every validated semantic export. The AST includes `provenance.sources`, the verified `source_inventory`, and a `PASSED` validation marker. The JSON report's root `semantic_ast_sha512` is the SHA-512 digest of every byte written to `ast.json`. The `semantic_validate` object in the JSON report also carries the exact-byte and semantic-content fingerprints.

Validated exports through `--json`, `--ast-output` or `--ast-combine` treat every warning in the input files and their imports as an error. This includes legacy lint warnings, `ProseGuard` for quoted flow guards and `MissingObservationType` for observations without concrete type evidence. Ordinary validation keeps version-specific lint severity.

On validation failure the parser exits 1, emits no AST or digest and marks the JSON report `FAILED`. Use `--ast-output` to preserve an existing file on failure. Shell redirection with `>` can truncate that file before the parser runs.

Omit `--json` to get a human-readable report with the same exact-byte digest on stderr.

```bash
gasd_parser --ast-output ast.json file.gasd
```

Combined semantic AST exports validate GASD 1.2 startup selection across the input files and their transitive imports. A single `ENTRYPOINT` appears in the AST root with its `document_path` and `flow_name`. Conflicting declarations block publication and preserve any existing output file.

```bash
gasd_parser --ast-output executable.json app.gasd helpers.gasd
```

Validation-only runs check `ENTRYPOINT` per document. Use `--no-validate` for syntax-only exports.

Ordinary GASD 1.2 validation checks that producers referenced by `RETURN result_of(step N)` are earlier, available on every continuing return path, and supply enough type evidence for the flow's output. A declared call, `CREATE` declaration, or whole-result postcondition can establish the producer's type. `POSTCONDITION: result == true` establishes a Boolean result.

Returning the result of an `ENSURE` guard raises `StepHasNoResult` at the `RETURN` and blocks validated AST export.

GASD 1.2 validation also checks implicit results and known direct return types. It checks document header order, per-import contract coverage, comments on global invariants, `MATCH` exhaustiveness, and required fields in typed record construction.

GASD 1.2 requires a compatible return on every reachable normal path of a value-returning flow. Each numbered `DEPENDS_ON STEP n` reference must identify exactly one step in its flow and be visible in the current or an enclosing block. A validation failure preserves any existing AST and blocks publication to a new destination.

Ordinary validation and validated AST export enforce GASD 1.2 conformance by default. Use formal step postconditions and declare optional parameters with `Optional<T>`. Quoted `CONTRACT CASE` outcomes remain valid. The `--strict` option has been removed.

Use `gasd_parser --version` to check the installed version and build timestamp. [Release notes](../ver-2.2/RELEASE_NOTES_2.2.19.md) · [AST export requirements](../../Requirements/ver-2.x/ver-2.1/GASD_Parser_AST_Requirements.md)
