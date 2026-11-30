# GASD Parser & Validator 2.2.3

Validated semantic ASTs export `RETURN result_of(step N)` as a `StepReference`. The operand includes the step number, a `symbolId` matching the producer step’s `id`, and any dotted member path. A `CREATE` producer supplies its type, including known field types along the member path. Results without an inferred type use `Any`.

Missing, ambiguous, and self references produce a semantic error at the RETURN action and prevent validated AST publication.

```sh
gasd_parser --json --ast-output ast.json design.gasd 2> parse-report.json
```

Install on Python 3.9 or later. [Wheel](../Installation/dist/gasd_parser-2.2.3-py3-none-any.whl) · [Source distribution](../Installation/dist/gasd_parser-2.2.3.tar.gz) · [Installation guide](../Installation/README.md)
