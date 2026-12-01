# BUG-15 Semantic validation misses return and design errors

GASD Parser 2.2.11 (build `2026-11-30T02:59:55Z`) reports all 52 files under `Design/` as passed with zero warnings in ordinary validation and combined AST export. The exported AST has `semantic_validate.status` set to `PASSED`. POX 1.2.9 (build `2026-12-01T16:30:17Z`) exits `1` on the first unresolved `RETURN result` and withholds the POT. The design also contains return type mismatches and violations of the GASD 1.2 rules for directives, import contracts, and global invariants.

## Reproduction

From the repository root, run the following commands.

```sh
audit_dir=$(mktemp -d)
gasd_parser --ast-sem ./Design
gasd_parser --ast-sem --ast-combine --ast-output "$audit_dir/design.ast.json" ./Design
pox "$audit_dir/design.ast.json" --pot-output "$audit_dir/pot.json"
```

The parser exits `0` in both runs. POX reports the unresolved operand at the stdin branch of `capture_source`.

```text
[UNVERIFIABLE_OBLIGATION] RETURN operand has no declared type: result at Design/ast_provenance_design.gasd:149:8
```

To isolate that behavior, save this GASD 1.2 file as `implicit.gasd` in a scratch directory and run `gasd_parser --ast-output implicit.ast.json implicit.gasd` followed by `pox implicit.ast.json --pot-output pot.json` from that directory.

```gasd
VERSION 1.2
CONTEXT: "Reproduce implicit strategy returns"
TARGET: "Python3"
STRATEGY read_number:
    ALGORITHM: "Produce an integer"
    OUTPUT: Integer

FLOW lookup(key: String) -> Integer:
    1. IF key == "input":
        2. APPLY STRATEGY read_number()
            POSTCONDITION: result IS Integer
        RETURN result
    3. RETURN 0
```

The parser exits `0` and stores the operand as `kind: "String"`, `type.baseType: "String"`, and `value: "result"`, without a reference to its producer. POX exits `1` at `implicit.gasd:12:8`. Changing only the operand to `result_of(step 2)` produces a typed `StepReference`. POX then exits `0` and extracts 10 obligations. [Semantic resolution](../Impl/semantic/SemanticPipeline.py#L385)

## Return findings in Design

The combined AST contains 54 `RETURN` actions. Six bare `result` operands have no producer link, including returns from nested branches and from steps whose postconditions describe outcomes in prose.

| Flow | Declared output | Source |
| --- | --- | --- |
| `capture_source` | `SourceCapture` | [ast_provenance_design.gasd:149](../Design/ast_provenance_design.gasd#L149) |
| `prepare_report_content` | `Optional<ContentFingerprints>` | [ast_provenance_design.gasd:199](../Design/ast_provenance_design.gasd#L199) |
| `capture_checked_inputs` | `CheckedInputs` | [cpc_semantic_ast_design.gasd:39](../Design/cpc_semantic_ast_design.gasd#L39) |
| `capture_entrypoints` | `List<EntrypointOccurrence>` | [executable_entrypoint_design.gasd:21](../Design/executable_entrypoint_design.gasd#L21) |
| `resolve_document_entrypoint` | `Optional<ResolvedEntrypoint>` | [executable_entrypoint_design.gasd:30](../Design/executable_entrypoint_design.gasd#L30) |
| `validate_executable` | `Optional<ResolvedEntrypoint>` | [executable_entrypoint_design.gasd:39](../Design/executable_entrypoint_design.gasd#L39) |

The flow `execute_cli_validation` declares `Integer` and returns `exit_code` without an authored parameter, assignment, or typed binding for that name. The grammar also accepts an operandless `RETURN` in `system_execution_flow`, while Appendix A defines `RETURN expr`. A standalone `Integer` flow with operandless `RETURN` also passes. [Unbound name](../Design/cli_design.gasd#L119) · [Operandless action](../Design/component_design.gasd#L71) · [GASD 1.2 Appendix A](../GASDSpecs/GASD-1.2/GASD_Specification.md#L1071)

The parser also accepts 21 quoted string literals as returns from flows that declare lists or records. These actions use quoted descriptions such as `RETURN "List of errors"` in an expression position. A standalone `FLOW errors() -> List<String>` with that return passes the parser. POX reports `CONTRACT_VIOLATION` because the operand is `String` and the return type is `List`. A direct `RETURN value` from a `String` parameter in an `Integer` flow also passes parser validation. [Strict type semantics in §5.1](../GASDSpecs/GASD-1.2/GASD_Specification.md#L264) · [Flow actions in §7](../GASDSpecs/GASD-1.2/GASD_Specification.md#L445)

| Design file | Incompatible `RETURN` locations |
| --- | --- |
| `assumption_system_design.gasd` | [51](../Design/assumption_system_design.gasd#L51), [64](../Design/assumption_system_design.gasd#L64), [77](../Design/assumption_system_design.gasd#L77) |
| `contract_modeling_design.gasd` | [92](../Design/contract_modeling_design.gasd#L92), [99](../Design/contract_modeling_design.gasd#L99), [108](../Design/contract_modeling_design.gasd#L108), [113](../Design/contract_modeling_design.gasd#L113) |
| `dependency_semantics_design.gasd` | [68](../Design/dependency_semantics_design.gasd#L68), [79](../Design/dependency_semantics_design.gasd#L79) |
| `invariant_model_design.gasd` | [60](../Design/invariant_model_design.gasd#L60), [71](../Design/invariant_model_design.gasd#L71), [78](../Design/invariant_model_design.gasd#L78), [91](../Design/invariant_model_design.gasd#L91) |
| `lint_engine_design.gasd` | [110](../Design/lint_engine_design.gasd#L110) |
| `obligation_identification_design.gasd` | [63](../Design/obligation_identification_design.gasd#L63), [78](../Design/obligation_identification_design.gasd#L78) |
| `semantic_validation_design.gasd` | [61](../Design/semantic_validation_design.gasd#L61), [81](../Design/semantic_validation_design.gasd#L81), [145](../Design/semantic_validation_design.gasd#L145) |
| `version_directive_design.gasd` | [99](../Design/version_directive_design.gasd#L99), [106](../Design/version_directive_design.gasd#L106) |

## Other accepted violations in Design

| Finding | Accepted source and expected check |
| --- | --- |
| Misordered header directives | Two files place `NAMESPACE` ahead of `CONTEXT` and `TARGET`. §3 requires the file to begin with `CONTEXT` and `TARGET` after `VERSION`. Report the first misplaced directive. [relative_json_paths_design.gasd:2](../Design/relative_json_paths_design.gasd#L2) · [relative_source_map_paths_design.gasd:11](../Design/relative_source_map_paths_design.gasd#L11) · [§3](../GASDSpecs/GASD-1.2/GASD_Specification.md#L111) |
| Import without a corresponding contract | The import of `semantic_validation_marker_design.gasd` has no contract targeting an interface in that provider. The contract inside the provider targets its own `Model` import. A minimal importer with two distinct provider aliases and a contract for only the first also passes. `LINT-002` should identify the uncovered import. [Import](../Design/gasd_file_version_design.gasd#L14) · [Contract for `Model`](../Design/semantic_validation_marker_design.gasd#L16) · [§6.1](../GASDSpecs/GASD-1.2/GASD_Specification.md#L379) · [LINT-002](../GASDSpecs/GASD-1.2/GASD_Specification.md#L960) |
| Global invariant lacks an enforcement comment | The absolute-path invariant has no GASD comment identifying its enforcement points. Report the omission at the invariant as required by §9.1. [relative_json_paths_design.gasd:7](../Design/relative_json_paths_design.gasd#L7) · [§9.1](../GASDSpecs/GASD-1.2/GASD_Specification.md#L609) |
| Non-exhaustive `MATCH` | `structural_relativization` matches dictionary, list, and absolute-path string cases for `obj: Any` and has no `DEFAULT`. A Boolean reaches no case. A standalone `String` match with a single literal case and no default also passes. Check coverage or require a fallback. [relative_source_map_paths_design.gasd:60](../Design/relative_source_map_paths_design.gasd#L60) · [§11](../GASDSpecs/GASD-1.2/GASD_Specification.md#L703) · [Parser flow analysis requirement](../Design/flow_semantic_analysis_design.gasd#L55) |
| Missing required field in `CREATE` | `CREATE SyntaxError` omits the declared `sourceFile: String` field. A standalone typed construction with the same omission passes, including when returned as `result_of(step 1)`. Check required fields on known record constructors. [Field declaration](../Design/error_reporting_design.gasd#L41) · [Construction](../Design/error_reporting_design.gasd#L152) · [§7 flow keywords](../GASDSpecs/GASD-1.2/GASD_Specification.md#L478) · [Parser binding requirement](../Design/type_contract_binding_design.gasd#L76) |

## Parser behavior and acceptance criteria

- Resolve authored return operands in their execution scope. Link an implicit `result` to its available producer, use declared type evidence, and check compatibility with the flow output. Diagnose unresolved or ambiguous names and missing operands at their source. Apply return type checks to literals, parameters, and bound names as well as numbered step references. The current resolver skips operands without a parsed `stepReference`. An explicit numbered step returning `String` to an `Integer` flow already raises `ReturnTypeMismatch`. [Semantic steps](../Impl/semantic/SemanticPipeline.py#L246) · [Step-reference resolution](../Impl/semantic/SemanticPipeline.py#L397) · [Existing type check](../Impl/semantic/FlowAnalyzer.py#L95)
- Validate header order and check each import against its corresponding contract. The current required-sections pass checks presence and exempts explicit 1.2 files from the `CONTEXT` and `TARGET` presence checks. `LINT-002` tests whether the combined system has any contracts. [Header validation](../Impl/validation/passes/RequiredSectionsPass.py#L17) · [Import lint](../Impl/semantic/LintEngine.py#L53)
- Enforce the global invariant comment requirement, verify `MATCH` coverage before using it for reachability, and check field completeness for statically identified record constructions. In the current analyzer, a `MATCH` without an `isExhaustive` flag defaults to exhaustive. A minimal single-case `String` match whose only case returns incorrectly marks the following `RETURN` unreachable even though unmatched strings can reach it. [Reachability check](../Impl/semantic/FlowAnalyzer.py#L138)
- Exercise ordinary validation and combined export with the same negative fixtures. Emit source-located diagnostics, exit `1`, and withhold a validated AST for invalid inputs. Include positive cases for a typed return within its producer's branch, compatible literals and parameters, a matching contract for each import, and a complete typed record.

## Resolution in 2.2.12

Ordinary validation and validated AST export now check these cases and retain the producer link for a typed implicit return. The source inventory preserves the position of an unnumbered producer. The corrected design directory validates with zero warnings, and POX extracts all 10 obligations from the minimal reproduction. [Release notes](../Build/ver-2.2/RELEASE_NOTES_2.2.12.md) · [Executable regression tests](../Impl/tests/regression/test_semantic_validation_bug15.py)
