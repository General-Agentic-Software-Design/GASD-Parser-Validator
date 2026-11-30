# BUG-8 Step result references are exported as strings

`gasd_parser` 2.2.2 (build `2026-11-29T17:40:57Z`) accepts `RETURN result_of(step 1)` and marks the semantic AST `PASSED`. The exported return operand is a generic `String` expression, so the AST contains no structured link to the referenced step.

## Steps to reproduce

Save this input as `step_reference.gasd` in a scratch directory.

```gasd
VERSION 1.2
CONTEXT: "Reproduce a missing semantic step reference"
TARGET: "Go"
NAMESPACE: "example.step_reference"

TYPE Receipt:
    message: String

FLOW make_receipt() -> Receipt:
    1. CREATE Receipt:
        message = "Hello"
    2. RETURN result_of(step 1)
```

```sh
gasd_parser --json --ast-output ast.json step_reference.gasd 2> report.json
jq '.semantic_validate.status' ast.json
jq '.. | objects | select(.operation? == "RETURN") | .targetExpression' ast.json
```

## Actual behavior

The parser exits with status `0` and the AST has `semantic_validate.status = "PASSED"`. The `RETURN` step has this `targetExpression`.

```json
{
  "kind": "String",
  "type": {
    "baseType": "String",
    "args": [],
    "constraints": []
  },
  "dependencies": [],
  "value": "result_of(step1)"
}
```

## Expected behavior

The semantic AST models the `RETURN` operand as a `StepReferenceNode` that resolves to step 1 of `make_receipt`. Step 1 produces the `Receipt` declared as the flow’s return type. [AC-SEMAST-001-12](../Requirements/ver-1.x/ver-1.2/GASD%20Semantic%20AST.md#L85)

## Root cause

The AST generator reads the `RETURN` operand with `getText()`, which concatenates the tokens into `result_of(step1)`. The semantic pipeline wraps that text in `ResolvedExpression("String", TypeContract("String"), target)`, leaving the step reference unresolved. [AST generator](../Impl/ast/ASTGenerator.py#L761) · [Semantic pipeline](../Impl/semantic/SemanticPipeline.py#L236)

## Proposed fix

Preserve the step number during AST construction, resolve it against the enclosing flow, and serialize the resulting `StepReferenceNode`. Add a regression check that the sample exports a reference from step 2 to step 1.
