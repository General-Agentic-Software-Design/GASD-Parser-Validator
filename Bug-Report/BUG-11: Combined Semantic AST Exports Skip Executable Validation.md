# BUG-11 Combined semantic AST exports skip executable validation

`gasd_parser` 2.2.5 accepts multiple GASD 1.2 `ENTRYPOINT` declarations in a combined semantic AST export unless the caller adds `--executable`. A combined export with one declaration also omits the system-level `entrypoint` by default, leaving downstream generators without the resolved startup flow at the root of the AST.

## Steps to reproduce

Save these two documents in a scratch directory.

`app.gasd`

```gasd
VERSION 1.2
CONTEXT: "ENTRYPOINT export check"
TARGET: "Go"
NAMESPACE: "example.app"
ENTRYPOINT: start

FLOW start() -> String:
    1. RETURN "ready"
```

`helper.gasd`

```gasd
VERSION 1.2
CONTEXT: "ENTRYPOINT export check"
TARGET: "Go"
NAMESPACE: "example.helper"
ENTRYPOINT: serve

FLOW serve() -> String:
    1. RETURN "ready"
```

```sh
gasd_parser --ast-combine app.gasd > app.json
gasd_parser --ast-combine app.gasd helper.gasd > combined.json
gasd_parser --executable --ast-combine app.gasd helper.gasd
```

## Actual behavior

The first two commands exit `0`. Both report a `SemanticSystem` with no root `entrypoint`, and `combined.json` includes both declarations in its file records. The same behavior occurs with `--json` or `--ast-output` in place of `--ast-combine`. The third command exits `1` and reports `ENTRYPOINT-DUPLICATE` at line 5 in each document.

## Expected behavior

- Combined semantic export through `--ast-combine`, `--json`, or `--ast-output` allows zero or one `ENTRYPOINT` across the inputs and all transitive imports.
- With one valid declaration, the export includes the resolved `document_path` and `flow_name` in the root `entrypoint`. A conflict reports each declaration and blocks AST publication, preserving any existing export at the destination.
- `--executable` remains available to apply the same check in a validation-only run. `--no-validate` continues to select syntax-only output.

## Root cause

The CLI determines whether to export a combined semantic AST independently of whether to resolve entry points across the full input. It passes the raw `--executable` flag to entry-point resolution, the semantic pipeline, and source reconciliation, even when those stages are preparing a combined export. [CLI implementation](../Impl/cli.py)
