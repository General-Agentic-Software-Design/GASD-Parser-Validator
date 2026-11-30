# GASD Parser & Validator 2.2.11

This release links BUG-14 to its design, validation scenarios, and executable tests. The fix first shipped in 2.2.10. Under GASD 1.2, the parser checks numeric equality on an implicit `ACHIEVE` result when exactly one declared record in the flow's namespace contains every result field path in the step's formal postconditions. [BUG-14](../../Bug-Report/BUG-14%3A%20ACHIEVE%20Accepts%20Mixed%20Numeric%20Equality%20on%20Implicit%20Results.md) · [Regression tests](../../Impl/tests/regression/test_achieve_postcondition_equality.py)

The EPIC-001 comparison `result.coverage_percentage == 100` raises `PostconditionTypeMismatch` and blocks validated AST export. The corrected comparison with `100.0` passes semantic validation and exports successfully.

```sh
gasd_parser --json --ast-output ast.json input.gasd 2> parse-report.json
```

Install on Python 3.9 or later. [Wheel](../Installation/dist/gasd_parser-2.2.11-py3-none-any.whl) · [Source distribution](../Installation/dist/gasd_parser-2.2.11.tar.gz) · [Installation guide](../Installation/README.md)
