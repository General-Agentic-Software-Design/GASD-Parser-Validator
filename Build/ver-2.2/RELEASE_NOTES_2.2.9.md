# GASD Parser & Validator 2.2.9

GASD 1.2 semantic validation now rejects mixed `Float` and `Integer` equality comparisons involving a typed `ACHIEVE` result or one of its fields. The parser reports `PostconditionTypeMismatch` at the equality, names both operand types, and exits with status 1. For example, `result.coverage_percentage == 100.0` passes when `coverage_percentage` is declared as `Float`. [BUG-13](../../Bug-Report/BUG-13%3A%20ACHIEVE%20Accepts%20Incompatible%20Numeric%20Equality.md)

Default validation and validated AST export apply the same rule. A failed export preserves an existing destination file.

```sh
gasd_parser input.gasd
gasd_parser --json input.gasd > ast.json
gasd_parser --json --ast-output ast.json input.gasd 2> parse-report.json
```

Install on Python 3.9 or later. [Wheel](../Installation/dist/gasd_parser-2.2.9-py3-none-any.whl) · [Source distribution](../Installation/dist/gasd_parser-2.2.9.tar.gz) · [Installation guide](../Installation/README.md)
