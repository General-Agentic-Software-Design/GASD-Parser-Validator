# GASD Parser & Validator 2.2.18

[BUG-21](../../Bug-Report/BUG-21-GASD-parser-proof-readiness-errors.md) makes every warning an error during validated semantic AST export. This applies to all entry files and resolved imports, including files that already have errors. Both human and JSON reports retain the diagnostic code, message, source range and producer context.

- An export with errors exits 1 and emits no AST or publication digest. The JSON report shows `FAILED`. A previous `--ast-output` file stays intact.
- Replace quoted `IF` and `ENSURE` guards with Boolean expressions to resolve `ProseGuard`. Supply concrete type evidence for operands flagged by `MissingObservationType`.
- Ordinary validation keeps version-specific lint behavior. A GASD 1.1 `LINT-001` warning blocks validated export. Informational diagnostics, syntax-only inspection and quoted contract outcomes retain their previous behavior.

Install from the repository root, then export the combined Design AST and capture its report.

```sh
python3 -m pip install Build/Installation/dist/gasd_parser-2.2.18-py3-none-any.whl
gasd_parser --version
gasd_parser --ast-combine Design --ast-output ast.json --json 2> parse-report.json
```

For validation alone, run `gasd_parser Validation`. Requesting an AST also checks proof readiness. The original BUG-21 snapshot produced 358 export errors across 54 files. The corrected GASD 1.2 sources pass combined export.
