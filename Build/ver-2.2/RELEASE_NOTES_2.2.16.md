# GASD Parser & Validator 2.2.16

GASD 1.2 validation reports `MissingReturn` when a value-returning flow has a reachable normal path that can end without a result. It reports `AmbiguousStepDependency` at a numbered `DEPENDS_ON` reference that matches multiple steps and identifies the candidate declarations. A validation error blocks publication of a validated AST, including a combined export, and preserves any existing destination. [BUG-19](../../Bug-Report/BUG-19-GASD-parser-validation-and-AST-export.md)

Malformed multiline guard diagnostics span the authored tokens through the exclusive end on the actual final line. Validated ASTs preserve typed Boolean guard and return operands and the full authored spans of step postconditions.

The CLI enforces GASD 1.2 conformance by default. Migrate quoted step postconditions to comparisons or `IS` type checks, use `Optional<T>` for optional parameters, and remove `--strict` from invocation scripts. Quoted `CONTRACT CASE` outcomes remain valid. Use `gasd_parser spec.gasd --json` to export a validated AST to stdout or add `--ast-output spec.ast.json` to write it to a file.

The quality gate passed 1,074 tests, 57 design files, 142 validation files, and all 49 bundled examples across GASD 1.1 and 1.2. Both the checkout and the installed wheel rejected the original Scaff-Gen-Smithy corpus at the malformed guard and withheld the AST. The repaired corpus passed all 136 files with zero warnings and exported 415 typed Boolean returns and 774 complete postcondition spans.

A clean wheel installation passed byte-for-byte AST output parity with fixed run metadata, source occurrence verification, exact-byte digest checks, and GEP-7 contract verification.

Install on Python 3.9 or later. [Wheel](../Installation/dist/gasd_parser-2.2.16-py3-none-any.whl) · [Source distribution](../Installation/dist/gasd_parser-2.2.16.tar.gz) · [Installation guide](../Installation/README.md)
