# BUG-14 ACHIEVE accepts mixed numeric equality on implicit results

**Fixed in GASD Parser 2.2.10.** GASD Parser 2.2.9 accepted `result.coverage_percentage == 100` in the GASD 1.2 EPIC-001 coverage step and exported a semantic AST marked `PASSED`. The field is declared `Float`, the literal is `Integer`, and `CoverageReport` is the only record in the flow's namespace with that field. Step 8 leaves its result type implicit. BUG-13 introduced the equality check for explicit result types. [BUG-13](BUG-13%3A%20ACHIEVE%20Accepts%20Incompatible%20Numeric%20Equality.md) · [2.2.10 release notes](../Build/ver-2.2/RELEASE_NOTES_2.2.10.md)

## Steps to reproduce

Save this input as `coverage.gasd` in a fresh directory.

```gasd
VERSION 1.2
CONTEXT: "Coverage postcondition"
TARGET: "Lean 4"
NAMESPACE: "test.coverage_postcondition"

TYPE CoverageReport:
    coverage_percentage: Float

FLOW check_coverage() -> Boolean:
    1. ACHIEVE "Validate 100% coverage"
        POSTCONDITION:
            result.coverage_percentage == 100
    2. RETURN true
```

Run ordinary validation and the combined export with GASD Parser 2.2.9 and POX 1.2.3.

```sh
gasd_parser coverage.gasd
gasd_parser --ast-sem --ast-combine --ast-output ast.json coverage.gasd &&
    pox ast.json --pot-output pot.json
```

The original failure occurs in `extract_proof_obligations` in the Proof-Obligation-Extractor design. The pre-correction `Design/EPIC-001/component_design.gasd` has the equality at line 313, column 12. Running the combined export on `./Design/*` reproduces the downstream error there.

## Actual behavior in 2.2.9

Both parser commands exit `0`, and the AST reports `semantic_validate.status` as `PASSED`. POX exits `1` with `UNVERIFIABLE_OBLIGATION` at `coverage.gasd:12:12` because the `Integer` literal is incompatible with the `Float` result field.

## Expected behavior and fix in 2.2.10

The parser infers an implicit `ACHIEVE` result type for equality validation when exactly one declared record in the flow's namespace contains every result field path referenced in the step's formal postconditions. The parser defers this check when the record is ambiguous. [Semantic validator](../Impl/semantic/SemanticPipeline.py) · [Regression tests](../Impl/tests/regression/test_achieve_postcondition_equality.py)

Ordinary validation and validated AST export both exit `1` and report `PostconditionTypeMismatch` at the equality. The export withholds the AST and preserves any existing destination file. The chained POX command runs only after a successful parser export.

```text
ACHIEVE postcondition compares result.coverage_percentage (Float) with 100 (Integer) using ==.
```

The EPIC-001 design uses `result.coverage_percentage == 100.0` to match the declared `Float` field. The corrected predicate passes parser validation and validated AST export.
