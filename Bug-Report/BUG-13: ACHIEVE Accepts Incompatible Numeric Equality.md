# BUG-13 ACHIEVE accepts incompatible numeric equality

GASD Parser 2.2.8 accepts a GASD 1.2 `ACHIEVE` postcondition that compares a declared `Float` field with an `Integer` literal using `==`. The step explicitly declares its result type. The parser marks the semantic AST `PASSED`, and POX 1.2.3 rejects the comparison during extraction.

## Steps to reproduce

Save this input as `coverage.gasd` in a scratch directory.

```gasd
VERSION 1.2
CONTEXT: "Coverage postcondition type reproduction"
TARGET: "Lean 4"
NAMESPACE: "test.coverage_postcondition"

TYPE CoverageReport:
    coverage_percentage: Float

FLOW check_coverage() -> Boolean:
    1. ACHIEVE "Validate 100% coverage"
        POSTCONDITION:
            result IS CoverageReport
            result.coverage_percentage == 100
    2. RETURN true
```

```sh
gasd_parser coverage.gasd
gasd_parser --json --ast-output ast.json coverage.gasd 2> report.json
jq -r '.semantic_validate.status' ast.json
pox --pot-output pot.json ast.json
```

## Actual behavior

Both parser commands exit `0`, and the export writes an AST with `semantic_validate.status` set to `PASSED`. POX exits `1` and reports the comparison at line 13, column 12.

```text
[UNVERIFIABLE_OBLIGATION] Unbound or incompatible result field result.coverage_percentage at coverage.gasd:13:12
```

The original POX design reports the same error at `Design/EPIC-001/component_design.gasd:313:12`. That step leaves its result type implicit, so POX infers it from the referenced fields. The reproduction supplies `result IS CoverageReport` to establish the result type directly.

## Expected behavior

Default semantic validation should flag this comparison at the GASD 1.2 `ACHIEVE` postcondition when the step's result type is resolved. The diagnostic should identify `result.coverage_percentage` as `Float` and `100` as `Integer`. Running `gasd_parser coverage.gasd` should exit `1`, and validated AST exports should fail with the same diagnostic. The comparison with `100.0` should pass both commands. [GASD 1.2 strict type semantics](../GASDSpecs/GASD-1.2/GASD_Specification.md#51-strict-type-semantics) · [ACHIEVE postconditions](../GASDSpecs/GASD-1.2/GASD_Specification.md#71-achieve-postconditions-gasd-12-addition)

## Validation gap

The parser checks the predicate shape and uses whole-result assertions when binding step-result `RETURN` references. The semantic pipeline currently has no operand type check for this `ACHIEVE` equality. A regression test should verify that the explicitly typed example fails in ordinary validation and validated export, and that the `Float` literal version passes. [Predicate shape check](../Impl/parser/ParseTreeAPI.py#L41) · [Step result type resolution](../Impl/semantic/SemanticPipeline.py#L313)

## Workaround

Change the comparison to `result.coverage_percentage == 100.0` and regenerate the AST. The corrected reproduction passes parser validation, POX extraction, and `pox --verify-pair ast.json pot.json lean_pos.lean`.
