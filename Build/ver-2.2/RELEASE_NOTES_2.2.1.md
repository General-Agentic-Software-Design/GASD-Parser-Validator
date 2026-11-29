# GASD Parser & Validator 2.2.1

BUG-6 is fixed. For `RETURN BookingDecision DEPENDS_ON STEP 1`, AST exports preserve `BookingDecision` as the operand and record `1` in `dependsOn`. Inline and indented layouts work for nested returns as well. The missing-step and cycle checks report `LINT-008` and `LINT-009` for invalid references in either layout.

Regenerate the semantic AST before passing it to a downstream tool.

```sh
gasd_parser --json --ast-output ast.json inline_dependency.gasd 2> parse-report.json
```

Install on Python 3.9 or later. [Wheel](../Installation/dist/gasd_parser-2.2.1-py3-none-any.whl) · [Source distribution](../Installation/dist/gasd_parser-2.2.1.tar.gz) · [Installation guide](../Installation/README.md)
