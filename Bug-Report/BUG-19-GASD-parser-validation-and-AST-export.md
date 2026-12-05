# BUG-19 GASD parser certifies invalid flows and exports incorrect operand types and source ranges

GASD Parser 2.2.14 still certifies value-returning flows that can reach the end without a result and flows whose `DEPENDS_ON STEP n` resolves to two steps. It rejects a malformed multiline guard but reports an end column beyond the end of the opening line. In 2.2.13, the malformed guard and invalid typed guards also passed, Boolean returns were exported as strings, and postcondition ranges were truncated. The `PASSED` marker lets downstream tools consume each affected AST as validated. [GASD 1.2 flow semantics](../GASDSpecs/GASD-1.2/GASD_Specification.md#7-design-flows--flow) · [Semantic AST requirements](../Requirements/ver-2.x/ver-2.1/GASD_Parser_AST_Requirements.md#ast-req-002-verify-that-gasd-constraints-survive-parsing)

Reproduced December 5, 2026 on macOS ARM64 with the installed `gasd_parser` 2.2.13 (build `2026-12-01T23:52:37Z`) and the 2.2.14 checkout at `2f818e7` (build `2026-12-05T18:47:37Z`). The bundled 2.2.14 wheel gives the same corpus and focused export results as the checkout. The corpus is Scaff-Gen-Smithy at `acb0973`. The focused fixtures below use GASD 1.2 and run independently of that repository. [BUG-17](BUG-17%3A%20Flow%20Validation%20and%20Semantic%20AST%20Export%20Defects.md) · [2.2.14 release notes](../Build/ver-2.2/RELEASE_NOTES_2.2.14.md)

## Reproduce the corpus audit

Run from the GASD-Parser-Validator root with Scaff-Gen-Smithy checked out alongside it and the parser's Python dependencies installed. Check the two version strings before comparing the outputs. Each export has a fresh destination. JSON validation reports go to stderr. The two original-corpus runs on 2.2.14 are expected to exit `1`.

```sh
parser_root=$PWD
scaff_root=$(cd ../Scaff-Gen-Smithy && pwd)
audit_dir=$(mktemp -d)

checkout_parser() {
    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$parser_root" python3 -m Impl.cli "$@"
}

gasd_parser --version
checkout_parser --version

(
    cd "$audit_dir" || exit
    ln -s "$scaff_root/Validation" Validation
    for parser in gasd_parser checkout_parser; do
        for mode in default strict; do
            set --
            if [ "$mode" = strict ]; then set -- --strict; fi
            name="$parser-$mode"
            parser_exit=0
            "$parser" "$@" --ast-sem --ast-combine --json \
                --ast-output "$name.ast.json" Validation/* 2>"$name.report.json" || parser_exit=$?
            printf '%s exit=%s\n' "$name" "$parser_exit"
        done
    done
)

jq '{successCount, failureCount, warnings: ([.reports[].warningCount] | add),
     status: .semantic_validate.status,
     failed: [.reports[] | select(.errorCount > 0) | {sourceFile, errors}]}' \
    "$audit_dir"/*.report.json
```

| Corpus | Version and mode | Exit | Files passed / failed | Warnings | Semantic AST |
| --- | --- | ---: | ---: | ---: | --- |
| Original | 2.2.13, default and strict | 0 | 136 / 0 | 0 | Written with `semantic_validate.status: "PASSED"` |
| Original | 2.2.14, default and strict | 1 | 135 / 1 | 0 | Withheld. Report status is `FAILED`. |
| Scratch copy with only the malformed guard repaired | 2.2.14, default and strict | 0 | 136 / 0 | 0 | Written with `semantic_validate.status: "PASSED"` |

The original audit also exported the four categories and all 136 files individually with 2.2.13. The combined AST contains 415 flows, 774 step postconditions, and 78 `ENSURE` steps with an `otherwisePath.operation` of `THROW`. Check the typed returns and ranges in [section 5](#5-boolean-return-types-and-postcondition-ranges-in-2213).

## Focused fixture commands

Save each fixture as `repro.gasd` in its own directory with this header and a blank line before the `FLOW`. Run from that directory. Substitute `checkout_parser` for `gasd_parser` to test the 2.2.14 checkout using the function above.

```gasd
VERSION 1.2
CONTEXT: "BUG-19 parser regression"
TARGET: "go-lang"
NAMESPACE: "audit"
```

```sh
out_dir=$(mktemp -d)
gasd_parser --ast-sem repro.gasd
gasd_parser --strict --ast-sem repro.gasd
gasd_parser --ast-sem --ast-combine --json --ast-output "$out_dir/default.ast.json" \
    repro.gasd 2>"$out_dir/default.report.json"
gasd_parser --strict --ast-sem --ast-combine --json --ast-output "$out_dir/strict.ast.json" \
    repro.gasd 2>"$out_dir/strict.report.json"
```

## 1. Value-returning flows can complete without a result

```gasd
FLOW check() -> Result<Boolean>:
    1. ACHIEVE "Produce a Boolean"
        POSTCONDITION: result == true
```

Both versions exit `0` in ordinary validation and default and strict semantic export. The AST is marked `PASSED`, declares `output.baseType: "Result"` with a Boolean argument, and contains only an `ACHIEVE` in `pipeline`. The step postcondition constrains the step's result. The flow itself reaches the end without returning a value.

For a GASD 1.2 flow with a value-bearing output, diagnose any reachable normal path that reaches the end without a compatible return. Point to the flow and identify the falling-through path where possible. A `THROW` terminates an exceptional path. A `Void` flow can complete at its end. [GASD type semantics](../GASDSpecs/GASD-1.2/GASD_Specification.md#51-strict-type-semantics) · [Return-path completeness design](../Design/flow_semantic_analysis_design.gasd#L35)

`FlowAnalyzer.check_consistency` computes whether a step list terminates, then discards the result for the top-level pipeline. `validate_return_type` checks only a `RETURN` that already exists. Use the termination result to check whether normal completion can reach the end. Account for exhaustive branches, the continuing path of an `ENSURE`, and recovery paths that resume execution. [Flow consistency](../Impl/semantic/FlowAnalyzer.py#L136) · [Return type checking](../Impl/semantic/FlowAnalyzer.py#L106) · [Existing branch and recovery traversal](../Impl/semantic/SemanticPipeline.py#L518)

Regression cases should include the following.

- The fixture above and the same body with a plain `Boolean` output. Both currently pass and should fail.
- A `Boolean` flow with a `flag: Boolean` parameter, `1. IF flag:`, and `2. RETURN true` only inside the branch. The false path falls through. Appending a top-level `3. RETURN false` is a positive control. An `ELSE` branch that returns also passes on 2.2.14 and should remain valid.
- A `Boolean` flow with a `flag: Boolean` parameter and only `1. ENSURE flag OTHERWISE RETURN false`. Only the failure path returns. Appending a top-level `2. RETURN true` is a positive control.
- Positive controls for the fixture with `2. RETURN true` appended, the body with a `Void` output, and a value-returning flow whose only path ends in `THROW`.

## 2. Numbered dependencies can resolve to two prerequisites

```gasd
FLOW check() -> Boolean:
    1. ACHIEVE "First candidate"
        POSTCONDITION: result == true
    1. ACHIEVE "Second candidate"
        POSTCONDITION: result == true
    2. ACHIEVE "Consumer" DEPENDS_ON STEP 1
        POSTCONDITION: result == true
    3. RETURN true
```

Both versions accept the fixture in ordinary validation and default and strict semantic export. The `PASSED` AST contains two producers with `stepNumber: 1` and `stepId: "1."`. The consumer carries `dependsOn: ["1"]`. Its numeric reference therefore has two candidates in the same flow.

Require each numbered dependency to identify exactly one step in its flow. Report the ambiguity at `STEP 1` (line 11, columns `[37, 43)`) or its containing clause and identify the duplicate declarations on lines 7 and 9. Renumber the second candidate to `2`, the consumer to `3`, and the return to `4` while leaving `DEPENDS_ON STEP 1` intact to obtain a valid control. Changing the reference to `STEP 9` should continue to raise `LINT-008`. A cycle between uniquely numbered steps should continue to raise `LINT-009`. [GASD §7.2](../GASDSpecs/GASD-1.2/GASD_Specification.md#72-explicit-step-dependencies--depends_on-gasd-12-addition)

`LintEngine._lint_flow` writes step numbers to a single-index map, so a later occurrence overwrites an earlier one before existence and cycle checks. It also shares the map with other forms of step identifiers. Retain all candidates for an authored numeric reference and resolve it before constructing dependency edges. The AST visitor currently lowers each clause entry to a string, so preserve its token range for the diagnostic. Numbered `result_of(step 1)` already rejects multiple matches and provides a reference point for the uniqueness check. [Dependency lint](../Impl/semantic/LintEngine.py#L198) · [Dependency extraction](../Impl/ast/ASTGenerator.py#L502) · [Numbered result resolution](../Impl/semantic/SemanticPipeline.py#L422)

## 3. Malformed multiline guards need an accurate diagnostic range

The corpus guard at `us_scaff_001_val_ac001_07_08.gasd:36:14` starts a quoted description, embeds seven unescaped quoted flow names, and ends at the closing quote on line 44. Both modes on 2.2.13 store the sequence in an `ENSURE.targetExpression` of kind and type `String`, with empty `conditionNodes`. Both modes on 2.2.14 correctly fail with `UnresolvedPredicateReference` and withhold the AST. Its diagnostic starts at line 36, column 14 and ends at line 36, column 479. The operand actually ends at line 44, exclusive column 62. [Corpus guard](../../Scaff-Gen-Smithy/Validation/Design/us_scaff_001_val_ac001_07_08.gasd#L36)

This smaller fixture gives the same failure. On 2.2.14 the reported span is line 7, columns `[14, 78)`. The authored operand ends at line 10, exclusive column 6. GASD source maps use one-based line numbers and zero-based columns with an exclusive end.

```gasd
FLOW check(input: Boolean) -> Boolean:
    1. ENSURE "Decision affects [
        "first",
        "second"
    ]"
        OTHERWISE THROW "invalid input"
    2. RETURN true
```

Keep rejecting the incomplete guard expression, and highlight an offending token or end the range at the final authored token on the correct line. A valid single quoted description such as `ENSURE "The decision affects \"first\" and \"second\""` remains accepted. For the corpus control, copy `Validation` to a fresh directory, replace lines 36–44 in the copy with one valid quoted description containing the same seven names, keep the `OTHERWISE` clause, and rerun both checkout exports against that copy.

The grammar admits multiple expression fragments after `ENSURE`. When reparsing them as a single expression fails, `ASTGenerator.visitControl_flow` builds an `Unsupported` operand with a start location only. The resolver derives the missing end column from the reconstructed text length on the starting line. Capture a range from authored tokens on the failure path, including the actual endpoint of any multiline token. [Guard grammar](../Impl/grammar/GASDParser.g4#L267) · [Guard fallback](../Impl/ast/ASTGenerator.py#L904) · [Resolver range fallback](../Impl/semantic/StepExpressionResolver.py#L34)

## 4. Unbound and non-Boolean guards in 2.2.13

```gasd
FLOW check(input: Boolean) -> Boolean:
    1. ENSURE input == true
        OTHERWISE THROW "invalid input"
    2. RETURN true
```

2.2.13 accepts the control and all three mutations in ordinary validation and default and strict export. For each one, the exported `targetExpression.kind` and `type.baseType` are `String`, and `conditionNodes` is empty. On 2.2.14 the mutations exit `1` and withhold the AST.

| Mutation | 2.2.14 diagnostic with the common header |
| --- | --- |
| Replace `input == true` with `missing == true` | `UnresolvedPredicateReference` at line 7, columns `[14, 21)` for `missing` |
| Change the parameter to `input: String` | `GuardTypeMismatch` at line 7, columns `[14, 27)` for `String == Boolean` |
| Change the parameter to `input: String` and use `ENSURE input` | `GuardTypeMismatch` at line 7, columns `[14, 19)` for the non-Boolean condition |

The valid control exports a Boolean `Comparison` with operator `==`, a resolved Boolean reference to `input`, and a Boolean literal with JSON value `true`. Its span is line 7, columns `[14, 27)`. Assert that `conditionNodes` carries the typed comparison and that `otherwisePath` still contains the `THROW`. [Guard semantic resolution](../Impl/semantic/SemanticPipeline.py#L545) · [Existing BUG-17 guard coverage](../Impl/tests/acceptance/test_bug17_flow_validation.py#L90)

## 5. Boolean return types and postcondition ranges in 2.2.13

```gasd
FLOW check() -> Result<Boolean>:
    1. ACHIEVE "Produce a Boolean"
        POSTCONDITION: result == true
    2. RETURN true
```

- All 415 corpus `RETURN true` steps export `targetExpression.kind: "String"`, `type.baseType: "String"`, and `value: "true"` on 2.2.13. On 2.2.14 the repaired corpus exports all 415 as `kind: "Boolean"`, `type.baseType: "Boolean"`, and JSON `value: true`. The enclosing flow still declares `Result<Boolean>`. Replacing the return with `RETURN 42` or `RETURN "true"` yields `ReturnTypeMismatch` on both versions. [Corpus return](../../Scaff-Gen-Smithy/Validation/Acceptance/us_scaff_002_val_acceptance.gasd#L30) · [Typed return assignment](../Impl/semantic/SemanticPipeline.py#L725)
- All 774 corpus `result == true` postcondition ranges end two columns early on 2.2.13. For the fixture above, the condition at line 8 spans columns `[23, 35)`, which selects `result == tr`, while the `true` token spans `[33, 37)`. The same offset occurs on line 27 of the corpus example. The old range uses compacted predicate text. The repaired corpus on 2.2.14 exports the full `[23, 37)` range, including the right operand. Regression coverage should assert the source slice with varying whitespace. [Corpus postcondition](../../Scaff-Gen-Smithy/Validation/Design/us_scaff_001_val_ac001_01.gasd#L27) · [Token-based range](../Impl/ast/StepExpressions.py#L38)

Run these checks for each successful combined export by changing `ast` to the corresponding output path.

```sh
ast="$audit_dir/gasd_parser-strict.ast.json"
jq '[.namespaces[].flows[].pipeline[] | select(.operation == "RETURN")
    | .targetExpression | {kind, type: .type.baseType, value}]
    | group_by(.) | map(.[0] + {count: length})' "$ast"
jq '[.namespaces[].flows[].pipeline[] | select(.operation == "ACHIEVE") | .conditionNodes[]
    | .right.sourceMap.endCol - .sourceMap.endCol]
    | group_by(.) | map({missing_columns: .[0], count: length})' "$ast"
```

## 6. GASD 1.2 conformance requires `--strict`

`gasd_parser --help` lists `--strict` as the option to reject compatibility extensions in GASD 1.2 semantic validation. By default, the CLI accepts extensions such as `EXECUTE` and quoted step postconditions. Remove `--strict` from the CLI and apply the GASD 1.2 conformance checks by default in ordinary validation and validated AST export. [CLI option and semantic pipeline setup](../Impl/cli.py) · [Current compatibility behavior](../README.md#validate-step-postconditions)

## Fix acceptance

- Apply all BUG-19 fixes by default through the existing CLI commands. The fix adds zero command-line options.
- In ordinary validation and validated AST export, reject the fallthrough and ambiguous-dependency fixtures. Exit `1`, emit a source-located error, and leave the fresh AST destination absent. A combined export with a valid input and one of these invalid fixtures must also withhold the AST.
- Correct the range for the small malformed guard and the corpus guard. Keep the corrected corpus and the focused positive controls passing with typed guards, Boolean return payloads, and complete postcondition spans.
- Remove `--strict` from the CLI and its help. Confirm that ordinary validation and validated AST export reject GASD 1.2 compatibility extensions by default and still accept valid GASD 1.2 constructs such as quoted `CONTRACT CASE` outcomes. Update the CLI documentation to describe the default behavior.
- Extend the CLI regression coverage to assert the diagnostic code and location, exit code, file publication, and semantic JSON fields. Run the corpus checks against the packaged CLI as well as the checkout. [Existing CLI regression coverage](../Impl/tests/acceptance/test_bug17_flow_validation.py)

Stock POX 1.2.10 (build `2026-12-01T23:43:28Z`) accepts the fallthrough export and reports 100% coverage with no `RETURN` obligation. It also produces a POT for the ambiguous dependency. Separately, POX rejects the explicit `RETURN true` from `Result<Boolean>` even with the correctly typed 2.2.14 AST. That downstream failure can be reproduced after the parser's return export is correct. [POX corpus audit](../../Proof-Obligation-Extractor/Bug-Report/BUG-15-POX-validation-extraction-and-coverage.md)
