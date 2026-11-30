# GASD Parser & Validator 2.2.10

Numeric equality validation now covers GASD 1.2 `ACHIEVE` steps with an implicit result type. If exactly one declared record in the flow's namespace contains all referenced result field paths, the parser uses that type to check equality. An ambiguous match defers the check. Explicit type assertions continue to take precedence. [BUG-13](../../Bug-Report/BUG-13%3A%20ACHIEVE%20Accepts%20Incompatible%20Numeric%20Equality.md)

The original POX EPIC-001 coverage predicate, `result.coverage_percentage == 100`, now reports `PostconditionTypeMismatch` at line 313, column 12. It exits with status 1 before semantic AST publication. The comparison with `100.0` passes parser validation.

```sh
gasd_parser --ast-sem --ast-combine --ast-output ast.json ./Design/* &&
    pox ast.json --pot-output pot.json
```

Install on Python 3.9 or later. [Wheel](../Installation/dist/gasd_parser-2.2.10-py3-none-any.whl) · [Source distribution](../Installation/dist/gasd_parser-2.2.10.tar.gz) · [Installation guide](../Installation/README.md)
