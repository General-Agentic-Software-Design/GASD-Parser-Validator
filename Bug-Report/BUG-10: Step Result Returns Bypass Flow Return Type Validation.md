# BUG-10 Step result returns bypass flow return type validation

`gasd_parser` 2.2.4 (build `2026-11-29T19:47:26Z`) resolves `RETURN result_of(step N)` to its producer and reports semantic validation as `PASSED` even when the producer's known type is incompatible with the flow's declared output. When the producer's type is unknown, the parser exports the reference as `Any`. POX 1.2.3 (build `2026-11-29T19:53:59Z`) requires explicit type evidence to extract the return obligation.

## Steps to reproduce

Save this input as `input.gasd` in a scratch directory.

```gasd
VERSION 1.2
CONTEXT: "Test the POX return type requirement"
TARGET: "Go"
NAMESPACE: "example.return_check"

FLOW flow_render_help() -> Void:
    1. ACHIEVE "Format and print usage summary to stdout":
        POSTCONDITION:
            result != null
    2. RETURN result_of(step 1)
```

```sh
gasd_parser --json --ast-output ast.json input.gasd 2> report.json
jq -r '.semantic_validate.status, (.namespaces["example.return_check"].flows.flow_render_help | .output.baseType, .pipeline[-1].targetExpression.type.baseType)' ast.json
pox --pot-output pot.json ast.json
```

## Actual behavior

The parser exits `0`. The `jq` command prints `PASSED`, `Void`, and `Any`. The `RETURN` operand is a `StepReference` with `stepNumber: 1` and a `symbolId` that points to the correct producer. POX exits `1` with this diagnostic.

```text
[UNVERIFIABLE_OBLIGATION] RETURN step 1 has no whole-result type assertion (result IS T) at input.gasd:10:4
```

The original failure occurs at `pox/EPIC-005/component_design.gasd:329:4`, where step 4 of `flow_render_help` returns the result of step 3.

To reproduce a known type mismatch, replace the flow in `input.gasd` with the following type and flow, then rerun the parser and `jq` commands.

```gasd
TYPE Receipt:
    message: String

FLOW flow_render_help() -> Void:
    1. CREATE Receipt:
        message = "Hello"
    2. RETURN result_of(step 1)
```

The parser still exits `0`. The `jq` command prints `PASSED`, `Void`, and `Receipt`.

In 2.2.5, the normal combined export `gasd_parser --ast-sem --ast-combine --ast-output ast.json ./pox/*` still succeeds for the untyped case. It records `Any` at the original `RETURN`, so running POX on that AST produces the same error.

## Expected behavior

- Report a semantic error at the `RETURN` when the resolved operand type is incompatible with the flow output. The `Receipt` example should exit `1` and produce no validated AST.
- Use an explicit whole-result postcondition such as `result IS Void` as type evidence for a producing step. Export `Void` for that step reference and accept the compatible return.
- The ordinary semantic validation command must report `MissingStepResultType` at the `RETURN` when a GASD 1.2 flow has a declared output and the producer supplies insufficient type evidence for that output. The `Void` example must fail before exporting an AST. Declared `Any` positions can still accept a dynamic value. The standard command exercises this check with the existing flags. [Step-result return design](../Design/step_result_return_type_design.gasd)

## Root cause

`_step_result_type` derives the reference type from the producer's `createdType` and any selected fields. It does not use the producer's postconditions. `FlowAnalyzer.check_consistency` marks a `RETURN` as a terminator for reachability checking without comparing its operand type to the declared flow output. [Step-result type resolution](../Impl/semantic/SemanticPipeline.py#L304) · [Flow consistency check](../Impl/semantic/FlowAnalyzer.py#L51)

## Workaround

If the producer returns `Void`, replace its `result != null` postcondition with `result IS Void` and regenerate the AST. POX successfully extracts obligations for the minimal example with that change. Parser 2.2.4 still exports the reference type as `Any`.

## Resolution in 2.2.6

The standard combined export rejects the untyped example and preserves an existing destination. The corrected `Void` producer exports a typed step reference that POX accepts. [Release notes](../Build/ver-2.2/RELEASE_NOTES_2.2.6.md)
