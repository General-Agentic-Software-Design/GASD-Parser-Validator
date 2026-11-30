# GASD Parser & Validator 2.2.5

Semantic validation rejects `RETURN result_of(step N)` when the resolved operand type conflicts with the declared flow output. The diagnostic points to the `RETURN`, and the parser withholds the validated AST. Explicit `ACHIEVE` postconditions of the form `result IS T` now supply the step result type, including named and generic types. A flow returning `Result<T>` can return a compatible success payload of type `T`. [BUG-10](../../Bug-Report/BUG-10%3A%20Step%20Result%20Returns%20Bypass%20Flow%20Return%20Type%20Validation.md)

Ordinary validation still accepts unresolved result types as `Any`. Use `--pox-check-step-returns` to require explicit whole-result type evidence and a known operand type before exporting to POX.

```sh
gasd_parser --pox-check-step-returns --json --ast-output ast.json design.gasd 2> parse-report.json
```

Install on Python 3.9 or later. [Wheel](../Installation/dist/gasd_parser-2.2.5-py3-none-any.whl) · [Source distribution](../Installation/dist/gasd_parser-2.2.5.tar.gz) · [Installation guide](../Installation/README.md)
