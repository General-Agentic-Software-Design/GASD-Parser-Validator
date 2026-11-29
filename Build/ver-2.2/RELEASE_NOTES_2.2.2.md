# GASD Parser & Validator 2.2.2

GASD 1.2 `ACHIEVE` postconditions now require a comparison or an `IS` type check when written as expressions. A bare identifier such as `result_syntactically_valid` produces a syntax error at its source location and blocks AST export in both inline and indented layouts. Quoted outcome descriptions remain supported.

Update a bare Boolean check to `POSTCONDITION: result_syntactically_valid == true` and regenerate the semantic AST before passing it to POX.

```sh
gasd_parser --json --ast-output ast.json design.gasd 2> parse-report.json
```

Install on Python 3.9 or later. [Wheel](../Installation/dist/gasd_parser-2.2.2-py3-none-any.whl) · [Source distribution](../Installation/dist/gasd_parser-2.2.2.tar.gz) · [Installation guide](../Installation/README.md)
