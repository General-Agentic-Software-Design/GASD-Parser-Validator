# GASD Parser & Validator 2.2.7

Combined semantic AST exports through `--ast-combine`, `--json`, or `--ast-output` validate executable entry points across all inputs and their transitive imports. A single valid `ENTRYPOINT` adds a root `entrypoint` with the declaring `document_path` and resolved `flow_name`. A design with zero declarations exports successfully without that field. [BUG-11](../../Bug-Report/BUG-11%3A%20Combined%20Semantic%20AST%20Exports%20Skip%20Executable%20Validation.md)

When declarations conflict, `gasd_parser` exits with status 1 and reports `ENTRYPOINT-DUPLICATE` at each declaration. No AST is published, and any existing file selected by `--ast-output` is preserved.

```sh
gasd_parser --json --ast-output executable.json app.gasd helpers.gasd 2> parse-report.json
```

`--executable` is now an unknown option. Validation-only runs check `ENTRYPOINT` per document. Use `--no-validate` for syntax-only exports.

Install on Python 3.9 or later. [Wheel](../Installation/dist/gasd_parser-2.2.7-py3-none-any.whl) · [Source distribution](../Installation/dist/gasd_parser-2.2.7.tar.gz) · [Installation guide](../Installation/README.md)
