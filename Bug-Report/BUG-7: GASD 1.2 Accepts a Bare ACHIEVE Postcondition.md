# BUG-7 GASD 1.2 accepts a bare `ACHIEVE` postcondition

`gasd_parser` 2.2.1 (build `2026-11-29T03:06:03Z`) accepts a bare identifier as a GASD 1.2 `ACHIEVE` postcondition and exports a semantic AST marked `PASSED`. POX 1.2.0 rejects that AST during proof-obligation extraction.

## Steps to reproduce

Save this input as `postcondition.gasd` in a scratch directory.

```gasd
VERSION 1.2
CONTEXT: "Reproduce ACHIEVE postcondition validation"
TARGET: "Go"
NAMESPACE: "example.postcondition"

FLOW check_result() -> String:
    1. ACHIEVE "Validate generated Lean syntax":
        POSTCONDITION: result_syntactically_valid
```

```sh
gasd_parser --json --ast-output ast.json postcondition.gasd 2> report.json
jq '.semantic_validate.status' ast.json
jq '.. | objects | select(.operation? == "ACHIEVE") | .postconditions' ast.json
pox --pot-output pot.json ast.json
```

## Actual behavior

The parser exits with status `0` and reports success with no errors. The AST contains `semantic_validate.status = "PASSED"` and exports `["result_syntactically_valid"]` as the step's `postconditions`.

POX exits with status `1` and reports this diagnostic.

```text
[UNVERIFIABLE_OBLIGATION] Unsupported postcondition shape: result_syntactically_valid at postcondition.gasd:8:23
```

Moving the same bare identifier onto an indented line below `POSTCONDITION:` also passes parser validation and fails in POX. The original POX example in Code-Agent-Orchestrator reports the same error at `examples/pox/EPIC-007/component_design.gasd:32:23`.

## Expected behavior

The GASD 1.2 grammar requires a comparison or an `IS` type check for an `ACHIEVE` postcondition. The parser should report an error at the bare identifier in both layouts, exit with status `1`, and emit no semantic AST for the invalid source. [GASD 1.2 §7.1](../GASDSpecs/GASD-1.2/GASD_Specification.md#71-achieve-postconditions-gasd-12-addition) · [Postcondition EBNF](../GASDSpecs/GASD-1.2/GASD_Specification.md#L1081)

## Root cause

Both layouts in `postcondition_stmt` use `postcondition_expr`, which delegates to the general `expr` rule and accepts a lone identifier. The AST generator copies the expression text into the step, and `LINT-001` checks only whether a postcondition is present. [Parser grammar](../Impl/grammar/GASDParser.g4#L177) · [AST generation](../Impl/ast/ASTGenerator.py#L582) · [`LINT-001`](../Impl/semantic/LintEngine.py#L240)

## Workaround

Use an explicit Boolean comparison and regenerate the semantic AST before rerunning POX.

```gasd
        POSTCONDITION: result_syntactically_valid == true
```

The minimal reproduction passes both tools with this change. It also passes with an `IS` check such as `POSTCONDITION: result IS String`.

## Proposed fix

Enforce the GASD 1.2 predicate shape for `ACHIEVE` postconditions in both layouts. Add regression coverage for rejection of a bare identifier at its source location and acceptance of a comparison and an `IS` check.
