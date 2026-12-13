# GASD Parser & Validator 2.2.17

Validated AST exports now report proof-readiness advisories at quoted flow guards and at operands that lack concrete observation types. Advisory-only exports preserve the authored actions and carry a `PASSED` marker. GASD 1.2 validation rejects executable guards that lack Boolean evidence. [BUG-20](../../Bug-Report/BUG-20-GASD-parser-prose-guard-diagnostics.md)

- Whole-result Boolean equality supplies typed producer evidence. Incompatible assertions are reported at the conflicting evidence, and a numbered result must be available on every continuing path to its consumer.
- `MATCH` selectors and patterns, `CREATE` initializers, `UPDATE` assignments, `PERSIST` operands, and `VALIDATE` bindings are checked and exported with their resolved types and source locations. Assumptions and numbered step dependencies retain the resolved target identity.
- Validation collects independent errors across declarations, flows, branches, and files. Failed exports preserve an existing destination and omit the publication digest. Successful exports continue to verify source occurrences and report the SHA-512 digest of the delivered bytes.

Install the release wheel and export a validated AST from the repository root.

```sh
python3 -m pip install Build/Installation/dist/gasd_parser-2.2.17-py3-none-any.whl
gasd_parser --json --ast-output ast.json file.gasd 2> parse-report.json
```
