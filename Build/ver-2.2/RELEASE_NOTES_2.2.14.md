# GASD Parser & Validator 2.2.14

Ordinary and strict GASD 1.2 validation check flow guards, executable calls, and whether a referenced step result is available on the current path. Null guards refine optional parameters and members on paths where their value is present. Validated semantic ASTs preserve typed guards and return expressions with source locations. [BUG-17](../../Bug-Report/BUG-17%3A%20Flow%20Validation%20and%20Semantic%20AST%20Export%20Defects.md) · [Design](../../Design/flow_validation_bug17_design.gasd)

The semantic content fingerprint now normalizes generated references inside call arguments. The validation report also records the SHA-512 digest of the exact delivered AST bytes.

Use the existing `--strict` option to reject inline parameter annotations in GASD 1.2. Declare an optional parameter with `Optional<T>`. Default semantic exports preserve the annotation and mark its parameter with the `parameter-annotation` extension.

The quality gate passed 1,038 tests. The combined Design export covered 55 files and produced a stable content fingerprint across independent runs. All 33 GASD 1.2 examples passed with zero warnings, and all 16 GASD 1.1 examples passed with legacy warnings.

The current POX checkout accepted the five focused AST fixtures. On the combined Design export it requires an explicit whole-result type assertion for step 2 of `canonical_content`. [Guard source](../../Design/ast_provenance_design.gasd#L264)

Install on Python 3.9 or later. [Wheel](../Installation/dist/gasd_parser-2.2.14-py3-none-any.whl) · [Source distribution](../Installation/dist/gasd_parser-2.2.14.tar.gz) · [Installation guide](../Installation/README.md)
