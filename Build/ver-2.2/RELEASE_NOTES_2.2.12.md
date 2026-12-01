# GASD Parser & Validator 2.2.12

GASD 1.2 validation resolves implicit `RETURN result` operands against available producers and checks their types against the enclosing flow. It also checks known direct return types and diagnoses missing operands and unbound names. Validated exports represent implicit producers as typed step references, including unnumbered producers inside branches. [BUG-15](../../Bug-Report/BUG-15%3A%20Semantic%20Validation%20Misses%20Return%20and%20Design%20Errors.md) · [Design](../../Design/semantic_validation_bug15_design.gasd)

Validation checks the order of supplied document headers, corresponding contracts for imports, attached comments for global invariants, exhaustiveness of `MATCH`, and required fields in typed `CREATE` initializers. Headerless fragments retain compatibility. Failed semantic validation preserves an existing AST destination.

The quality gate passed 970 tests. All 53 design files and 33 GASD 1.2 examples validated with zero warnings. All 16 GASD 1.1 examples validated with legacy warnings. POX 1.2.9 extracted all 10 obligations from the implicit return reproduction.

Install on Python 3.9 or later. [Wheel](../Installation/dist/gasd_parser-2.2.12-py3-none-any.whl) · [Source distribution](../Installation/dist/gasd_parser-2.2.12.tar.gz) · [Installation guide](../Installation/README.md)
