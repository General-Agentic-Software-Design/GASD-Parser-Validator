# BUG-6 Inline `DEPENDS_ON` becomes part of the `RETURN` operand

`gasd_parser` 2.2.0 (build `2026-11-28T02:22:17Z`) accepts a GASD 1.2 `RETURN` step with an inline `DEPENDS_ON` clause, reports successful semantic validation, and exports an incorrect AST. The return operand contains the clause, and the explicit dependency is missing. POX 1.2.0 then fails to extract proof obligations from that AST.

## Steps to reproduce

Save the following as `inline_dependency.gasd` in a scratch directory.

```gasd
VERSION 1.2
CONTEXT: "Reproduce an inline RETURN step dependency"
TARGET: "Go"
NAMESPACE: "example.booking"

TYPE BookingDecision:
    seatCount: Integer

FLOW plan_booking() -> BookingDecision:
    1. CREATE BookingDecision:
        seatCount = 5
    2. RETURN BookingDecision DEPENDS_ON STEP 1
```

```sh
gasd_parser --json --ast-output ast.json inline_dependency.gasd 2> report.json
jq '.. | objects | select(.operation? == "RETURN") | {targetExpression: {value: .targetExpression.value}, dependsOn}' ast.json
pox --pot-output pot.json ast.json
```

## Actual behavior

The parser exits with status `0` and sets `semantic_validate.status` to `PASSED`. The exported `RETURN` step includes these fields.

```json
{
  "targetExpression": {"value": "BookingDecision DEPENDS_ON STEP 1"},
  "dependsOn": []
}
```

POX exits with status `1` and reports the following diagnostic.

```text
[UNVERIFIABLE_OBLIGATION] RETURN operand has no declared type: BookingDecision DEPENDS_ON STEP 1 at inline_dependency.gasd:12:4
```

The original `workshop_booking.gasd` reproduction produces the corresponding diagnostic for the nested `RETURN` at line 327.

```text
[UNVERIFIABLE_OBLIGATION] RETURN operand has no declared type: BookingDecision DEPENDS_ON STEP 3 at workshop_booking.gasd:327:8
```

Replacing `STEP 1` with `STEP 99` in the minimal inline example also passes semantic validation. Putting that same invalid reference on an indented line produces `LINT-008` and exits with status `1`.

## Expected behavior

GASD 1.2 permits an optional dependency clause after a flow-step action. Both layouts should export the same return operand and dependency. A reference to a nonexistent step should report `LINT-008` in either layout. [GASD 1.2 §7.2](../GASDSpecs/GASD-1.2/GASD_Specification.md#72-explicit-step-dependencies--depends_on-gasd-12-addition) · [GASD 1.2 EBNF](../GASDSpecs/GASD-1.2/GASD_Specification.md#L1060)

```json
{
  "targetExpression": {"value": "BookingDecision"},
  "dependsOn": ["1"]
}
```

## Root cause

The `RETURN` action ends with `permissive_token*`. That rule accepts `soft_id`, which includes `DEPENDS_ON` and `STEP`, and also accepts integer tokens. The action consumes the entire suffix before `flow_step` can parse it as a `depends_clause`. [Action and permissive tokens](../Impl/grammar/GASDParser.g4#L201) · [Soft keywords](../Impl/grammar/GASDParser.g4#L618) · [Flow step](../Impl/grammar/GASDParser.g4#L144)

The AST generator joins the consumed action tokens into the return operand. With no `depends_clause` on the flow step, `dependsOn` stays empty and dependency validation has no reference to check. [Return operand generation](../Impl/ast/ASTGenerator.py#L761) · [Dependency extraction](../Impl/ast/ASTGenerator.py#L497) · [Dependency validation](../Impl/semantic/LintEngine.py#L213)

## Workaround

Put `DEPENDS_ON` on its own indented line and regenerate the semantic AST before rerunning POX.

```gasd
    2. RETURN BookingDecision
        DEPENDS_ON STEP 1
```

With this layout, the minimal example exports the expected fields and POX extracts 9 obligations. The supplied `workshop_booking.gasd` with indented dependency clauses also passes validation, and POX extracts 301 obligations.
