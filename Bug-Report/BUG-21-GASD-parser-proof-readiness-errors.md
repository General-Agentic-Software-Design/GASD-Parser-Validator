# BUG-21 Treat every warning as an error during validated semantic AST export

**Fixed in [2.2.18](../Build/ver-2.2/RELEASE_NOTES_2.2.18.md).** Reproduced on December 13, 2026 with `gasd_parser 2.2.17` (build `2026-12-12T18:28:30Z`).

**Requested behavior.** During validated semantic AST export, promote every `WARNING` to `ERROR` for every entry file and resolved import. This applies to all diagnostic categories, including lint warnings and the `ProseGuard` and `MissingObservationType` advisories introduced by [BUG-20](BUG-20-GASD-parser-prose-guard-diagnostics.md). Apply the rule even if another error already blocks the export.

Version 2.2.17 can publish a `PASSED` artifact despite a quoted flow guard or a missing observation type. The counts below are snapshots for replay. The rule applies to any input, independently of the file path, repository or number of warnings.

## Reproduce with the repository

Run from a fresh directory directly under the repository root so the outputs are separate from existing artifacts.

```sh
gasd_parser --ast-sem --ast-combine ../Design --ast-output ast.json
gasd_parser --ast-sem --ast-combine ../Validation --ast-output val_ast.json
```

Both commands exit 0 with version 2.2.17. The first two rows describe the sources at `e4397f0`. The last two show the effect of replacing prose guards and supplying types in Design.

| Input | Files validated | ProseGuard | MissingObservationType | Warnings |
| --- | ---: | ---: | ---: | ---: |
| Design at `e4397f0` | 58 | 23 | 5 | 28 |
| Validation at `e4397f0` | 146 | 297 | 66 | 363 |
| Design after source fixes | 58 | 0 | 0 | 0 |
| Validation after Design fixes | 146 | 294 | 64 | 358 |

Validation loads 135 entry files and 11 Design imports. Five of its original warnings came from [the imported path flow](../Design/relative_source_map_paths_design.gasd). The remaining 358 warnings span 54 Validation files.

- 294 quoted `ENSURE` guards lack a Boolean expression. See [acceptance_validation.gasd, line 43](../Validation/Acceptance/acceptance_validation.gasd#L43).
- 63 `ACHIEVE` operands require a `String` but resolve to `Any`. See [rationale_field_acceptance.gasd, line 22](../Validation/Acceptance/rationale_field_acceptance.gasd#L22).
- One `ACHIEVE` operand requires an `Integer` but resolves to `Any`. See [negative_validation.gasd, line 40](../Validation/Negative/negative_validation.gasd#L40).

## Proof-Obligation-Extractor Design and Validation

From the same directory, use the sibling checkout when available. The December 13 capture used Proof-Obligation-Extractor revision `5226dcf`. Repeat both commands with `--json` to compare structured reports.

```sh
gasd_parser --ast-sem --ast-combine ../../Proof-Obligation-Extractor/Design/\* --ast-output ast.json
gasd_parser --ast-sem --ast-combine ../../Proof-Obligation-Extractor/Validation/\* --ast-output val_ast.json
```

Both exports already exit 1 on 2.2.17. Verify diagnostic counts, source ranges and producer locations because the exit code alone cannot detect this change.

| Input | Files checked | Existing errors | Warnings to promote | Expected errors | Expected failed files | Expected warnings |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Design | 49 | 2 | 14 | 16 | 7 | 0 |
| Validation | 168 | 1 | 23 | 24 | 11 | 0 |

**Design.** Preserve `UnavailableStepDependency` and `InvalidStepResultType`. Promote all 14 `MissingObservationType` warnings, covering 12 `ENSURE` comparisons on dynamic Boolean members of numbered results and two `ACHIEVE` comparisons requiring a String.

**Validation.** Human and JSON reports agree on the following 23 warnings across 10 files. Preserve the existing `UnavailableStepDependency` at `Validation/Regression/EPIC-003/handoff_validation.gasd:48` as the 24th error.

| Source in the sibling checkout | Diagnostic to promote | Count |
| --- | --- | ---: |
| Imported `Design/EPIC-001/component_design.gasd`, lines 299, 300 and 358 | `MissingObservationType` on Boolean `ENSURE` operands | 3 |
| `Validation/Negative/EPIC-003/handoff_validation.gasd:36` and `validation_flow_coverage_validation.gasd:19` | `ProseGuard` on quoted `ENSURE` guards | 2 |
| `EPIC-007/us-027.gasd` in Acceptance, Negative and Regression | `MissingObservationType` on Integer `ACHIEVE` operands | 4 |
| `EPIC-008` in Acceptance, Design, Negative and Regression | `MissingObservationType` on dynamic `RETURN` operands | 14 |

The three imported warnings also occur in the Design run. Count them once per command.

## Isolated regression

Save as `bug21.gasd` and run `gasd_parser --ast-sem --ast-combine bug21.gasd --ast-output sample.json`. Repeat with `--json` to check the structured report.

```gasd
VERSION 1.2
CONTEXT: "Proof readiness"
TARGET: "Python3"

FLOW check(data: Any) -> Boolean:
    1. IF "The data is present":
        LOG "present"
    2. ENSURE "The data is usable" OTHERWISE THROW "unusable"
    3. ACHIEVE "Check the exit code":
        POSTCONDITION: result.exit_code == 0
    4. IF data.valid == true:
        RETURN true
    5. RETURN data.valid
```

Version 2.2.17 emits five warnings and writes the artifact. Expect two `ProseGuard` errors on lines 6 and 8 and three `MissingObservationType` errors on lines 10, 11 and 13.

## Acceptance criteria

1. Report each former warning once as `ERROR` in human and JSON reports. Preserve its code, category, message, source range, expected type and producer location when available. Continue collecting independent diagnostics across files. For the same inputs, the new error count must equal the previous errors plus all previous warnings, with zero warnings. Count each affected file as failed once.
2. For any such error, exit 1, report failed validation, withhold the AST from stdout and disk, preserve an existing destination byte for byte and omit the publication digest. Apply the same rule to validated exports through `--ast-combine`, `--ast-output` and `--json`.
3. Replay Design and Validation in both repositories, including the escaped wildcard commands. The corrected parser Design remains a passing control. Its Validation export must report all 358 errors across 54 files on the captured inputs. Compare diagnostics by file, code and range in both output formats. Use isolated fixtures so tests remain independent of future source changes and sibling checkouts.
4. Preserve ordinary validation, syntax-only behavior and `INFO` severity. Verify that a warning outside proof readiness, such as GASD 1.1 `LINT-001`, stays a warning in ordinary validation and becomes an error on validated export. Typed Boolean guards, concrete observations, presence checks and explicit type tests remain valid.
5. Update the [BUG-20 design](../Design/flow_validation_bug20_design.gasd), [acceptance expectations](../Validation/Acceptance/flow_validation_bug20_acceptance.gasd), [CLI tests](../Impl/tests/acceptance/test_bug20_flow_validation.py) and [documentation](../README.md) with the severity change.

## Release verification

The [CLI](../Impl/cli.py) applies [warning promotion](../Impl/errors/ErrorReporter.py) after collecting local and cross-file diagnostics and before counting failed files. All 1,101 tests passed in the quality gate and again during packaging.

The installed 2.2.18 wheel produced the following results in both human and JSON reports on December 13, 2026.

| Combined export | Files checked | Failed files | Errors | Warnings | Exit code |
| --- | ---: | ---: | ---: | ---: | ---: |
| Parser Design | 58 | 0 | 0 | 0 | 0 |
| Parser Validation | 146 | 54 | 358 | 0 | 1 |
| Proof-Obligation-Extractor Design | 49 | 7 | 16 | 0 | 1 |
| Proof-Obligation-Extractor Validation | 168 | 11 | 24 | 0 | 1 |

The failed exports preserved the previous output bytes and omitted publication digests. The diagnostics matched the 2.2.17 capture after changing warning severity to error. The passing Design export included a verified source inventory and an exact-byte SHA-512 digest.

## Validation source corrections

The table above records the inputs before the Validation cleanup. The 54 affected files now use Boolean guards and concrete observation types. The combined export includes 135 GASD 1.2 Validation files and 11 Design imports. All 146 pass with zero errors and zero warnings. The [directory export tests](../Impl/tests/acceptance/test_design_directory_validation.py) cover both Design and Validation. Isolated fixtures still check that a warning blocks publication.
