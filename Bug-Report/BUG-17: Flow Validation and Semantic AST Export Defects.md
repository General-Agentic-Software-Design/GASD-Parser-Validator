# BUG-17 Flow validation and semantic AST export defects

**Status** Reproduced on December 5, 2026 with GASD Parser 2.2.13 (`2026-12-01T23:52:37Z`) and POX 1.2.10 (`2026-12-01T23:43:28Z`). All fixtures select GASD 1.2. The official language reference is the repository's GASD 1.2 specification. [GASD 1.2 specification](../GASDSpecs/GASD-1.2/GASD_Specification.md)

The parser publishes semantic ASTs marked `PASSED` for invalid calls, guards, and references to results from steps that may never run. Validated exports can represent checked return values as strings and produce different semantic fingerprints on repeated exports of identical sources. Strict mode also accepts a parameter annotation outside the official grammar and rejects valid calls after a null guard has eliminated the null case. These defects affect both direct parser users and consumers of its certified ASTs. [CPC AST export requirements](../Requirements/ver-2.x/ver-2.1/GASD_Parser_AST_Requirements.md)

The earlier BUG-16 SHA-512 example used an undeclared operation. The current design declares `ASTProvenance.sha512_hex(data: Bytes) -> String`, and the parser exports the comparison with a typed `Call`. Its rejection in POX 1.2.10 belongs to the POX report. An independent fixture in this report demonstrates a distinct parser defect in default validation of calls inside `RETURN`. [BUG-16](BUG-16%3A%20Semantic%20Validation%20Accepts%20Unresolved%20Postconditions%20and%20Loses%20Operand%20Types.md) · [Current declaration](../Design/ast_provenance_design.gasd#L51) · [POX audit](../../Proof-Obligation-Extractor/Bug-Report/POX%20findings%20from%20the%20GASD%20Design%20audit.md)

## Combined reproduction

Run the following from the parser repository root. Each `--ast-output` points to a fresh path. Run the commands independently because the strict invocation is expected to fail on this version.

```sh
audit_dir=$(mktemp -d)
gasd_parser --ast-sem --ast-combine --json --ast-output "$audit_dir/default.ast.json" Design/*.gasd 2> "$audit_dir/default.report.json"
gasd_parser --strict --ast-sem --ast-combine --json --ast-output "$audit_dir/strict.ast.json" Design/*.gasd 2> "$audit_dir/strict.report.json"
pox "$audit_dir/default.ast.json" --pot-output "$audit_dir/pot.json"
jq '{successCount, failureCount, status: .semantic_validate.status}' "$audit_dir"/*.report.json
```

| Invocation | Observed result |
| --- | --- |
| Default combined export | Exit `0`, 54 successful files, zero warnings, and a `PASSED` semantic AST. The supplied `_tmp/ast.json` and the fresh export cover the same 54 source files with identical source-byte digests. Logical path spellings depend on the working directory. |
| Strict combined export | Exit `1`, 32 successful files, 22 failed files, and 202 diagnostics. No combined semantic AST is written. The diagnostic counts and source locations are in the [compatibility appendix](#gasd-12-compatibility-admitted-by-default-validation). |
| POX on the default export | Exit `1` at `ast_provenance_design.gasd:155:23` with `UNVERIFIABLE_OBLIGATION` for the typed SHA-512 call. No POT or Lean file is written. Isolated fixtures below identify parser defects independently of this POX failure. |

## 1. Default validation accepts unresolved calls and incompatible call arguments

Ordinary validation exits `0` and the default semantic export has `semantic_validate.status: "PASSED"` for the unresolved return, incompatible argument, and missing strategy fixtures. Default export also accepts the missing argument variant. Strict mode exits `1` for each. POX returns `RETURN operand has no declared type` for the unresolved return and incompatible argument fixtures and generates a structural `APPLY` obligation for the missing strategy fixture. The parser should resolve operation names and check argument arity and types before certifying an executable call. [Call validation gate](../Impl/semantic/SemanticPipeline.py#L465) · [Call argument checks](../Impl/semantic/StepExpressionResolver.py#L111)

| Variant | Default semantic export | Existing strict diagnostic |
| --- | --- | --- |
| `RETURN missing()` | `targetExpression.kind` is `String` and `value` retains the call text. | `UnresolvedOperation` for `missing`. |
| `RETURN produce("wrong")` | `targetExpression.kind` is `Call`, the callee is `audit.produce`, the recorded result type is `Integer`, and the argument type is `String`. | `OperationArgumentMismatch` for argument 1, expected `Integer`. |
| `RETURN produce()` | The `Call` has zero arguments even though `audit.produce` takes one parameter. | `OperationArgumentMismatch` for the missing argument. |
| `APPLY STRATEGY missing(input)` | The `APPLY` target is text and the operation has no resolved callee. | `UnresolvedOperation` for `missing`. |

### Reproduction

Run each invalid variant independently using the [common commands](#common-reproduction-commands).

```gasd
FLOW produce(count: Integer) -> Integer:
    1. RETURN count

FLOW run(input: Integer) -> Integer:
    1. RETURN produce("wrong")
```

Replace the body of `run` with `1. RETURN missing()` for the unresolved return variant or `1. RETURN produce()` for the missing argument variant. For the strategy variant, use `1. APPLY STRATEGY missing(input)` followed by `2. RETURN input`.

For a positive control, change the argument to `produce(input)`. Both modes should accept it and export a typed call with `callee: "audit.produce"`, an `Integer` argument, and an `Integer` result. A missing argument should produce an arity diagnostic in both modes.

## 2. Explicit step returns bypass control-flow availability checks

Both parser modes publish a typed `StepReference` to step 2 in the following fixture. When `flag` is false, step 2 never runs. POX correctly rejects the exported reference with `RETURN step 2 is not an earlier step available on this return path`. Direct `RETURN result_of(...)` resolves against the numbered steps in the entire flow. Nested expressions already have a check against visible producers. Apply an equivalent availability check to direct returns and cover both taken and skipped branches. [Direct reference validation](../Impl/semantic/SemanticPipeline.py#L369) · [Nested reference validation](../Impl/semantic/StepExpressionResolver.py#L150)

```gasd
FLOW run(flag: Boolean) -> Integer:
    1. IF flag == true:
        2. ACHIEVE "Choose the count"
            POSTCONDITION: result IS Integer
    3. RETURN result_of(step 2)
```

The default `run.pipeline` contains the `IF` and then the unconditional `RETURN`. The latter exports `kind: "StepReference"`, `stepNumber: 2`, `type.baseType: "Integer"`, and `symbolId` equal to the nested producer's ID. A valid ID and type establish which step produced a value and leave path availability unchecked. Both modes should give a source-located error at the unconditional return and withhold the validated AST. A positive control should return step 2 inside the `IF` branch and return an `Integer` literal on the false path.

## 3. Flow guards bypass operand validation and export as strings

Both parser modes accept an undeclared name in `IF` and a numeric comparison on a `String` in `ENSURE`. The AST stores each guard as a `String` with an empty `conditionNodes` array. POX reports complete coverage for the invalid fixture. A separate valid `IF input > 1` with `input: Integer` also exports as a `String`. The parser should resolve and validate machine-readable guards and export their operator, typed operands, and location. The audited design contains machine-readable guards on `state.pending.length` and `result_of(step 6).delivered`. [Guard construction](../Impl/ast/ASTGenerator.py#L893) · [CPC AST preservation requirements](../Requirements/ver-2.x/ver-2.1/GASD_Parser_AST_Requirements.md#ast-req-002-verify-that-gasd-constraints-survive-parsing) · [Design example](../Design/ast_provenance_design.gasd#L159)

```gasd
FLOW run(input: String) -> Integer:
    1. IF undeclared == 1:
        RETURN 1
    2. ENSURE input > 1 OTHERWISE RETURN 2
    3. RETURN 3
```

| Source | Exported `targetExpression` | Expected validation |
| --- | --- | --- |
| `IF undeclared == 1` | `kind: "String"`, `type.baseType: "String"`, `value: "undeclared==1"`. | Reject the unbound name at the `IF` operand. |
| `ENSURE input > 1` with `input: String` | `kind: "String"`, `type.baseType: "String"`, `value: "input>1"`. | Reject the ordering comparison at the guard. |
| `IF input > 1` with `input: Integer` | The same string representation as the invalid `ENSURE` comparison. | Accept and preserve a Boolean comparison with an `Integer` reference, an `Integer` literal, and the resolved operator. |

Each guarded step above has an empty `conditionNodes` array in the export. The failure branch is a separate semantic step under `otherwisePath`. Regression coverage should check both the guard and its attachment to that branch, including the authored operand locations. [Official control-flow grammar](../GASDSpecs/GASD-1.2/GASD_Specification.md#L1090)

## 4. Strict call checking loses type information from null guards

On the audited design, `--strict` reports `OperationArgumentMismatch` after two guards that return on the null branch. At line 194, the argument to `ArtifactDelivery.write_file` is `request.file_path`, after line 193 returns when that field is null. At line 229, the argument to `ASTProvenance.report_fingerprints` is `content`, after line 228 returns when it is null. Default validation exports both calls. The strict checker should use the non-null payload type on the continuing path and still reject the argument if the guard is removed. [File delivery](../Design/ast_provenance_design.gasd#L191) · [Fingerprint delivery](../Design/ast_provenance_design.gasd#L226) · [Flow branch handling](../Impl/semantic/SemanticPipeline.py#L581)

The fixture below passes default validation. Strict mode reports the same optional argument mismatch both with and without the null guard.

```gasd
FLOW write_file(path: String) -> Integer:
    1. RETURN 1

FLOW run(path: Optional<String>) -> Integer:
    1. IF path == null:
        RETURN 0
    2. RETURN write_file(path)
```

The strict diagnostic is `OperationArgumentMismatch: Argument 1 to 'write_file' has type Optional<String>, expected String.` Removing the guard must continue to fail. Moving the call onto the path where `path == null` must also fail. The continuing path of the original fixture has `path != null` because the null branch already returned. That call should pass the same signature checks as a call receiving a plain `String`. The two combined-design diagnostics are at `ast_provenance_design.gasd:194` and `:229`.

## 5. Validated export mislabels ordinary return values as `String`

`RETURN 42` in an `Integer` flow, `RETURN count` with a declared `Integer` parameter, and `RETURN null` in an `Optional<T>` flow pass validation. Their exported `targetExpression.kind` and `targetExpression.type.baseType` are both `String`. The parser already computes the actual return types to check compatibility. The export should preserve the typed literal or reference that validation used. The audited design has an example of `RETURN null` and one of `RETURN state`, where `state` is `CapturedInputs`. [Return value validation](../Impl/semantic/SemanticPipeline.py#L617) · [Null return](../Design/ast_provenance_design.gasd#L196) · [Parameter return](../Design/ast_provenance_design.gasd#L158)

```gasd
FLOW literal_return() -> Integer:
    1. RETURN 42

FLOW reference_return(count: Integer) -> Integer:
    1. RETURN count

FLOW null_return() -> Optional<Integer>:
    1. RETURN null
```

```sh
jq -r '.namespaces.audit.flows | to_entries[] | .key as $flow | .value.pipeline[0].targetExpression | [$flow, .kind, .type.baseType, .value] | @tsv' default.ast.json
```

| Flow | Current kind and type | Required semantic export |
| --- | --- | --- |
| `literal_return` | `String` / `String` | An `Integer` literal with numeric value `42`. |
| `reference_return` | `String` / `String` | An `Integer` reference bound to the parameter `count`. |
| `null_return` | `String` / `String` | A null literal compatible with `Optional<Integer>`. |

Keep existing type rejection behavior. For example, returning `42` from a `String` flow should still fail with `ReturnTypeMismatch`. A string literal spelled `"null"` should retain its `String` type and remain distinguishable from the null literal.

## 6. Generated step IDs leak into semantic fingerprints through call arguments

Two exports of the same 54 source files produced different `semantic_ast_content_sha512` values with identical source digests. Comparing the canonical JSON isolated the differences to generated `symbolId` values inside call arguments. The projection treats any named node with `arguments` as an annotation and copies its arguments verbatim. Calls therefore bypass normalization of their argument IDs and diagnostic locations. The same fault reproduced on the strict-valid fixture below. The canonical fingerprint must be stable across independent exports of the same model. [Argument projection](../Impl/semantic/ASTProvenance.py#L81) · [Fingerprint requirements](../Requirements/ver-2.x/ver-2.1/AST-Provenance-Requirements.md#semantic-content-fingerprint-version-1) · [Affected design call](../Design/ast_provenance_design.gasd#L166)

```gasd
FLOW relay(value: Integer) -> Integer:
    1. RETURN value

FLOW run() -> Integer:
    1. ACHIEVE "Produce an integer"
        POSTCONDITION: result IS Integer
    2. RETURN relay(result_of(step 1))
```

```sh
gasd_parser --strict --json --ast-output a.json repro.gasd 2> a.report.json
gasd_parser --strict --json --ast-output b.json repro.gasd 2> b.report.json
jq -r '.semantic_validate | [.semantic_ast_content_sha512, .semantic_ast_bytes_sha512] | @tsv' a.json b.json
jq -r '.namespaces.audit.flows.run.pipeline[1].targetExpression.arguments[0].symbolId' a.json b.json
```

The two strict exports from one source produced content digests beginning `bba4b378d2d55766` and `fa43d232251d8815`. The generated IDs are allowed to differ between exports. The content digest must match when both references still identify the same producer. The byte digests should differ when the delivered artifact bytes differ. As a negative control, redirect the argument to a different visible `Integer` producer while keeping both producers present in each export. That semantic change should change the content digest. [Semantic fingerprint acceptance criteria](../Requirements/ver-2.x/ver-2.1/AST-Provenance-Requirements.md#semantic-content-fingerprint-version-1)

## 7. Strict validation accepts inline parameter annotations outside the official grammar

The official GASD 1.2 grammar defines `parameter ::= identifier ":" type_expr` and includes `Optional<T>` as a type expression. Both normal and `--strict` exports accept `name: String @optional AS OPT_NAME` on method and flow parameters. The exports preserve the annotations as certified source occurrences, with no strict-language diagnostic. The combined design contains six occurrences. A strict export should apply the official parameter grammar. If compatibility mode continues to accept this spelling, it should identify the extension at the handoff. [Official parameter grammar](../GASDSpecs/GASD-1.2/GASD_Specification.md#L1028) · [Official Optional type](../GASDSpecs/GASD-1.2/GASD_Specification.md#L1010) · [Method occurrence](../Design/symbol_resolution_design.gasd#L59) · [Other five occurrences](../Design/version_directive_design.gasd#L72)

```gasd
COMPONENT Worker:
    INTERFACE:
        lookup(path: String @optional AS OPT_METHOD_PATH) -> String

FLOW run(path: String @optional AS OPT_FLOW_PATH) -> Integer:
    1. RETURN 0
```

```sh
jq '.source_inventory[] | select(.kind == "annotation" and (.pointer | contains("/inputs/"))) | {owner, alias, pointer, line, column}' strict.ast.json
```

The method annotation pointer resolves under `/namespaces/audit/components/Worker/methods/lookup/inputs/0/annotations/0`. The flow occurrence resolves under `/namespaces/audit/flows/run/inputs/0/annotations/0`. POX reports `INCOMPLETE_EXTRACTION` because these preserved occurrences have no extracted obligations. Strict validation should reject the annotation at its source location. A positive control using `path: Optional<String>` should validate and export the optional type with no annotation occurrence. If compatibility mode retains parameter annotations, its consumers need an explicit compatibility contract. [POX coverage finding](../../Proof-Obligation-Extractor/Bug-Report/POX%20findings%20from%20the%20GASD%20Design%20audit.md#8-pox-cannot-cover-inline-parameter-annotations-admitted-by-the-parser)

## GASD 1.2 compatibility admitted by default validation

The combined strict run rejected 22 files with 202 diagnostics. Of these, 189 were `QuotedStepPostcondition`, 11 were `UnsupportedAction` for `EXECUTE`, and two were the null-guard findings above. The default parser intentionally allows the first two groups as compatibility extensions and tags them in the AST. Strict validation catches those 200 occurrences and misses the six inline parameter annotations. Quoted outcomes inside `CONTRACT CASE` are allowed by GASD 1.2. [Official ACHIEVE rules](../GASDSpecs/GASD-1.2/GASD_Specification.md#L492) · [Official action grammar](../GASDSpecs/GASD-1.2/GASD_Specification.md#L1064) · [Contract evidence rules](../GASDSpecs/GASD-1.2/GASD_Specification.md#L437) · [Documented parser behavior](../README.md#validate-step-postconditions)

| Design file | Quoted step postcondition lines | `EXECUTE` lines |
| --- | --- | --- |
| [achieve_postcondition_design.gasd](../Design/achieve_postcondition_design.gasd#L52) | 52, 54, 56, 58, 60 | — |
| [annotation_semantic_registry_design.gasd](../Design/annotation_semantic_registry_design.gasd#L75) | 75, 77, 79, 81, 83, 85, 87, 91, 93, 95, 97, 101, 103, 105, 107, 109, 111, 113, 115, 119, 121 | — |
| [assumption_system_design.gasd](../Design/assumption_system_design.gasd#L42) | 42, 44, 46, 48, 50, 53, 60, 62, 64, 66, 69, 76, 78, 80, 82, 85 | — |
| [ast_output_exclusive_file_design.gasd](../Design/ast_output_exclusive_file_design.gasd#L56) | 56, 58, 60, 65 | — |
| [ast_provenance_design.gasd](../Design/ast_provenance_design.gasd#L161) | 213 | 161, 167, 169, 173, 180, 182, 197, 209, 211, 215, 216 |
| [cli_default_info_output_design.gasd](../Design/cli_default_info_output_design.gasd#L41) | 41, 43, 45 | — |
| [cli_design.gasd](../Design/cli_design.gasd#L75) | 75, 114, 123, 126 | — |
| [component_design.gasd](../Design/component_design.gasd#L54) | 54, 58 | — |
| [contract_modeling_design.gasd](../Design/contract_modeling_design.gasd#L85) | 85, 87, 89, 91, 94, 99, 104, 109, 111, 113, 116, 121, 124 | — |
| [cpc_semantic_ast_design.gasd](../Design/cpc_semantic_ast_design.gasd#L36) | 36, 38, 46, 48, 52, 54 | — |
| [dependency_semantics_design.gasd](../Design/dependency_semantics_design.gasd#L57) | 57, 59, 61, 65, 70, 77, 79, 84 | — |
| [error_reporting_design.gasd](../Design/error_reporting_design.gasd#L101) | 101, 103, 105, 107, 109 | — |
| [executable_entrypoint_design.gasd](../Design/executable_entrypoint_design.gasd#L18) | 18, 20, 26, 28, 30, 36, 38, 40 | — |
| [gasd_file_version_design.gasd](../Design/gasd_file_version_design.gasd#L51) | 51, 53, 58, 60, 62, 64, 69, 71 | — |
| [invariant_model_design.gasd](../Design/invariant_model_design.gasd#L53) | 53, 55, 57, 59, 62, 69, 71, 76, 83, 86, 93, 95, 97, 99, 102 | — |
| [lint_engine_design.gasd](../Design/lint_engine_design.gasd#L84) | 84, 86, 88, 90, 92, 94, 96, 98, 100, 102, 104, 106, 108, 112 | — |
| [obligation_identification_design.gasd](../Design/obligation_identification_design.gasd#L56) | 56, 58, 60, 62, 65, 72, 74, 78, 83 | — |
| [relative_json_paths_design.gasd](../Design/relative_json_paths_design.gasd#L39) | 39 | — |
| [relative_source_map_paths_design.gasd](../Design/relative_source_map_paths_design.gasd#L50) | 50, 52, 54, 61, 64 | — |
| [semantic_validation_design.gasd](../Design/semantic_validation_design.gasd#L40) | 40, 42, 44, 46, 48, 50, 53, 55, 57, 59, 62, 71, 73, 75, 78, 80, 82, 85, 94, 96, 98, 100, 102, 104, 106, 109, 118, 120, 122, 140, 143, 146, 149, 153 | — |
| [semantic_validation_marker_design.gasd](../Design/semantic_validation_marker_design.gasd#L67) | 67, 69, 71, 73, 75 | — |
| [version_directive_design.gasd](../Design/version_directive_design.gasd#L101) | 101, 111 | — |

## Acceptance criteria

1. Run the invalid call, path-dependent return, and invalid guard fixtures through validation-only mode and semantic export, with and without `--strict`. Each invalid construct gets a source-located error. A failed export reports `FAILED` and leaves an existing output intact.
2. Run the valid branch, typed guard, null-refined argument, and ordinary return controls. Assert the AST preserves the validated type and semantic operands, branch identity, and source locations. A rejected optional argument remains rejected anywhere the null branch can reach the call.
3. Verify two independent exports of the fingerprint fixture. The content fingerprints agree across remapped producer IDs and differ when the argument points to another producer. The report still hashes the exact delivered bytes.
4. In strict mode, reject parameter-level `@optional` and accept the `Optional<T>` spelling. Retain existing strict diagnostics for quoted step postconditions and `EXECUTE`. A quoted `CONTRACT CASE` outcome remains valid under its independent-evidence rule.
5. Re-run the combined `Design/*.gasd` export against the corrected parser and inspect the source-located diagnostics. Test POX separately against the valid fixtures and the combined artifact when its source is eligible for the selected dialect and extraction rules. [POX audit](../../Proof-Obligation-Extractor/Bug-Report/POX%20findings%20from%20the%20GASD%20Design%20audit.md)

## Common reproduction commands

Prepend this header to each fixture and save it as `repro.gasd` in a fresh directory. Use distinct output paths on retries.

```gasd
VERSION 1.2
CONTEXT: "GASD parser and POX audit"
TARGET: "Python3"
NAMESPACE: "audit"
```

```sh
gasd_parser repro.gasd
gasd_parser --ast-sem --ast-combine --json --ast-output default.ast.json repro.gasd
gasd_parser --strict --ast-sem --ast-combine --json --ast-output strict.ast.json repro.gasd
pox default.ast.json --pot-output pot.json
```
