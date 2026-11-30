# GASD Parser & Validator 2.2.8

This release documents and adds coverage for the guard-result check already present in 2.2.7. GASD Parser 2.2.6 accepted `RETURN result_of(step N)` when step `N` was an `ENSURE` guard and the flow declared `Any`. [BUG-12](../../Bug-Report/BUG-12%3A%20RETURN%20Accepts%20Step%20Results%20From%20ENSURE%20Guards.md)

Semantic validation reports `StepHasNoResult` at the `RETURN`, exits with status 1, and blocks validated AST publication. An existing `--ast-output` file is preserved. A value-producing `ACHIEVE` with unresolved type evidence can still supply the return value of an `Any` flow.

```sh
gasd_parser --json --ast-combine --ast-output ast.json input.gasd 2> parse-report.json
```

Install on Python 3.9 or later. [Wheel](../Installation/dist/gasd_parser-2.2.8-py3-none-any.whl) · [Source distribution](../Installation/dist/gasd_parser-2.2.8.tar.gz) · [Installation guide](../Installation/README.md)
