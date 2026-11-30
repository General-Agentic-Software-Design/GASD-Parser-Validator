# BUG-9 Design directory validation masks lint failures

`gasd_parser --ast-sem ./Design` reports 50 passes and one failure when a duplicate symbol aborts project-wide semantic validation. Once the symbol and decision conflicts are resolved, linting runs and reports 328 errors across 28 design files. The directory needs both lint cleanup and accurate reporting when semantic validation stops early.

## Steps to reproduce

From the repository root, run the commands below. The observed version was `gasd_parser` 2.2.3 (build `2026-11-29T19:01:00Z`). The original collision was reproduced on `0457b20` with the local 2.2.3 changes. The lint baseline below was captured after applying the design collision fixes.

```sh
gasd_parser --version
gasd_parser --ast-sem ./Design
```

## Actual behavior

The original run exited with status `1` and reported a duplicate global `ValidationMarker`. It counted the other 50 files as passed. The next run exposed a duplicate `AnnotationArg`. After the symbol and decision conflicts were resolved, the command still exited with status `1` and produced this summary.

```text
Files Validated: 51
Pass:            23
Failed:          28
Warnings:        70
```

| Diagnostic | Errors | Example |
| --- | ---: | --- |
| `LINT-003` | 214 | The linter rejects `#AC-V2-003-01` as a trace identifier. [achieve_postcondition_design.gasd](../Design/achieve_postcondition_design.gasd#L30) |
| `LINT-011` | 77 | A GASD 1.2 `@trace` annotation lacks its required `AS` identifier. [achieve_postcondition_design.gasd](../Design/achieve_postcondition_design.gasd#L66) |
| `LINT-001` | 37 | A GASD 1.2 `ACHIEVE` step lacks a postcondition. [assumption_system_design.gasd](../Design/assumption_system_design.gasd#L40) |

The 70 warnings are `LINT-001` diagnostics for GASD 1.1 `ACHIEVE` steps. The error counts below exclude those warnings.

### Affected files under `Design/`

| File | `LINT-003` | `LINT-011` | `LINT-001` |
| --- | ---: | ---: | ---: |
| `achieve_postcondition_design.gasd` | 8 | 4 | 0 |
| `annotation_handling_design.gasd` | 5 | 6 | 0 |
| `annotation_semantic_registry_design.gasd` | 7 | 0 | 0 |
| `architecture_deps_design.gasd` | 10 | 0 | 0 |
| `assumption_system_design.gasd` | 9 | 9 | 13 |
| `ast_provenance_design.gasd` | 9 | 0 | 0 |
| `backward_compatibility_design.gasd` | 6 | 6 | 0 |
| `builtin_types_design.gasd` | 10 | 0 | 0 |
| `cli_default_info_output_design.gasd` | 2 | 1 | 0 |
| `cli_design.gasd` | 8 | 1 | 0 |
| `component_design.gasd` | 7 | 0 | 0 |
| `context_directive_design.gasd` | 6 | 0 | 0 |
| `contract_modeling_design.gasd` | 10 | 0 | 0 |
| `cross_file_test_matrix.gasd` | 6 | 0 | 0 |
| `dependency_semantics_design.gasd` | 9 | 9 | 6 |
| `enforce_invariant_order_design.gasd` | 4 | 4 | 0 |
| `error_reporting_design.gasd` | 11 | 0 | 0 |
| `flow_semantic_analysis_design.gasd` | 10 | 0 | 0 |
| `human_in_loop_design.gasd` | 6 | 0 | 0 |
| `invariant_model_design.gasd` | 11 | 11 | 11 |
| `lint_engine_design.gasd` | 1 | 0 | 0 |
| `namespace_import_design.gasd` | 10 | 10 | 0 |
| `obligation_identification_design.gasd` | 9 | 9 | 7 |
| `parse_tree_design.gasd` | 7 | 7 | 0 |
| `resource_block_design.gasd` | 4 | 0 | 0 |
| `semantic_hashing_design.gasd` | 10 | 0 | 0 |
| `semantic_validation_design.gasd` | 8 | 0 | 0 |
| `version_directive_design.gasd` | 11 | 0 | 0 |
| **Total** | **214** | **77** | **37** |

## Root cause

The semantic pipeline collects symbols for all input files before invoking the linter. A duplicate symbol raises `SemanticError` during collection. The CLI records that exception on the file named by the diagnostic, then determines each file’s status from its own reporter. Files with an empty reporter are counted as passed even though the shared semantic pass stopped before linting them. [Symbol registration](../Impl/semantic/SymbolTable.py#L130) · [Lint pass](../Impl/semantic/SemanticPipeline.py#L828) · [CLI exception handling and reporting](../Impl/cli.py#L275)

## Proposed fix

- Resolve all trace-identifier diagnostics in the affected specs while preserving the requirement IDs they reference. Use valid trace syntax for each file’s declared version.
- Supply the required `AS` identifiers for GASD 1.2 annotations. Give each affected `ACHIEVE` step a postcondition that describes the result it must establish. [GASD 1.2 lint rules](../GASDSpecs/GASD-1.2/GASD_Specification.md#15-linting-engine-gasd-12-addition)
- Report incomplete semantic validation when a project-wide error aborts the pass. Count a file as passed only after the requested validation completes for it.

## Acceptance criteria

- `gasd_parser --ast-sem ./Design` exits `0` for the 51-file baseline with all 51 files passing. The run contains zero errors from the three diagnostics above.
- The design changes preserve requirement traceability and the declared GASD versions. Missing `ACHIEVE` postconditions retain their version-specific severity in the validator.
- A regression case with two files defining the same global symbol exits `1`, reports the collision at its source, and identifies the affected semantic validation as incomplete. Pass counts reflect the checks that completed.
