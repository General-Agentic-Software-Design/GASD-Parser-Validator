# GASD Parser & Validator 2.2.6

Ordinary semantic validation now reports `MissingStepResultType` at `RETURN result_of(step N)` when a GASD 1.2 producer supplies insufficient type evidence for the flow's declared output. Known incompatibilities report `ReturnTypeMismatch`. Both errors prevent validated AST publication. [BUG-10](../../Bug-Report/BUG-10%3A%20Step%20Result%20Returns%20Bypass%20Flow%20Return%20Type%20Validation.md)

The check uses the producer's `CREATE` type or a whole-result `POSTCONDITION: result IS T`, including on `ACHIEVE` and `APPLY` steps. Declared `Any` positions and flows with no declared output still accept unresolved types. Legacy GASD 1.1 retains its existing treatment of unresolved types.

The standard export command runs this check before handing the AST to POX.

```sh
gasd_parser --ast-sem --ast-combine --ast-output ast.json ./pox/* &&
  pox ast.json --pot-output pot.json
```

Install on Python 3.9 or later. [Wheel](../Installation/dist/gasd_parser-2.2.6-py3-none-any.whl) · [Source distribution](../Installation/dist/gasd_parser-2.2.6.tar.gz) · [Installation guide](../Installation/README.md)
