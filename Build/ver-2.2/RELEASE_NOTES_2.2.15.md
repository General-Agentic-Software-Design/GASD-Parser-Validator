# GASD Parser & Validator 2.2.15

GASD 1.2 semantic validation reports `LINT-011` at each flow step annotation that lacks an `AS` identifier, including annotations in nested steps, `MATCH` arms, and recovery actions. Ordinary and strict validation both enforce the rule. A rejected export reports `FAILED` and preserves any existing AST destination. GASD 1.1 validation and syntax-only export still accept unaliased step annotations. [BUG-18](../../Bug-Report/BUG-18%3A%20Missing%20Step%20Annotation%20Aliases%20Pass%20GASD%201.2%20Validation.md)

Use `gasd_parser spec.gasd --json` to write the validated semantic AST to stdout. Use `gasd_parser spec.gasd --json --ast-output spec.ast.json` to write it to a file and receive the validation report on stderr.

The quality gate passed 1,053 tests. All 33 GASD 1.2 examples passed with zero warnings, and all 16 GASD 1.1 examples passed. The combined Validation export passed 138 files, including imports, with zero warnings. POX produced POT and Lean files for the aliased trace and typed postcondition controls. Default proof extraction of the full Validation corpus still encounters a quoted step postcondition in an imported design.

Install on Python 3.9 or later. [Wheel](../Installation/dist/gasd_parser-2.2.15-py3-none-any.whl) · [Source distribution](../Installation/dist/gasd_parser-2.2.15.tar.gz) · [Installation guide](../Installation/README.md)
