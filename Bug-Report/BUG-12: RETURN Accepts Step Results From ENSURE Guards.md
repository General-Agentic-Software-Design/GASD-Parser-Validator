# BUG-12 RETURN accepts step results from ENSURE guards

GASD Parser 2.2.6 accepts `RETURN result_of(step N)` when step `N` is an `ENSURE` guard and the flow declares `-> Any`. The guard checks a condition and has no step result. The combined semantic AST marks validation `PASSED` and exports the operand as a `StepReference` of type `Any`.

## Steps to reproduce

Save this input as `input.gasd` in a scratch directory.

```gasd
VERSION 1.2
CONTEXT: "Check that guards do not produce step results"
TARGET: "Go"
NAMESPACE: "example.guard_return"

FLOW f(ready: Boolean) -> Any:
    1. ENSURE ready == true OTHERWISE THROW InputError("AST_EMPTY")
    2. RETURN result_of(step 1)
```

Run these commands with GASD Parser 2.2.6 and POX 1.2.3.

```sh
gasd_parser --ast-sem --ast-combine --ast-output ast.json input.gasd
pox ast.json --pot-output pot.json
```

The parser exits `0` and writes an AST marked `PASSED`. POX exits `1` with `UNVERIFIABLE_OBLIGATION` at `input.gasd:8:4` because step 1 has no whole-result type assertion.

The original case is `validate_input_pipeline` in the Proof-Obligation-Extractor checkout. Run the same parser command there with `./Design/*` as the input. POX flags `Design/EPIC-006/component_design.gasd:386:4`, where `RETURN result_of(step 22)` references the guard at line 355.

## Expected behavior

The parser should report a semantic error at the `RETURN`, exit `1`, and block validated AST export. A value-producing step with an unresolved result type, such as an `ACHIEVE` step with only `POSTCONDITION: result != null`, remains valid when the flow declares `-> Any`.

## Root cause and fix

`_res_flow_steps` used `Any` as the fallback type for every step without type evidence, including guards. A flow that declares `Any` accepts that fallback. The resolver now checks whether the referenced operation produces a result before inferring its type or testing compatibility. A reference to an `ENSURE` guard raises `StepHasNoResult` at the `RETURN` even if the guard carries a whole-result type assertion. [Semantic resolver](../Impl/semantic/SemanticPipeline.py) · [CLI regression tests](../Impl/tests/regression/test_step_result_return_types.py)
