# GASD Parser & Validator 2.2.13

GASD 1.2 validation resolves names, fields, and call signatures in inline and indented step postconditions. Unresolved operands and type mismatches produce source-located errors in ordinary validation and block validated AST publication. [BUG-16](../../Bug-Report/BUG-16%3A%20Semantic%20Validation%20Accepts%20Unresolved%20Postconditions%20and%20Loses%20Operand%20Types.md) · [Design](../../Design/semantic_validation_bug16_design.gasd)

The semantic AST preserves structured comparisons and `IS` checks. Resolved return calls include the qualified callee, ordered arguments, and return type. Source inventory revision 1 verifies typed predicates and return calls through the existing postcondition and step entries.

Use `--strict` to reject quoted step outcomes, `EXECUTE`, free-form actions, and nonstandard `MATCH` syntax in GASD 1.2. Quoted `CONTRACT CASE` outcomes are valid in strict mode. Semantic ASTs identify accepted compatibility extensions on the relevant steps.

The quality gate passed 994 tests, all 54 design files, and all 33 GASD 1.2 examples. The design files and GASD 1.2 examples produced zero warnings. All 16 GASD 1.1 examples passed with legacy warnings.

POX 1.2.9 accepted the combined Design AST envelope and reported `UNVERIFIABLE_OBLIGATION` for the declared SHA-512 call used in a nonliteral comparison.

Install on Python 3.9 or later. [Wheel](../Installation/dist/gasd_parser-2.2.13-py3-none-any.whl) · [Source distribution](../Installation/dist/gasd_parser-2.2.13.tar.gz) · [Installation guide](../Installation/README.md)
