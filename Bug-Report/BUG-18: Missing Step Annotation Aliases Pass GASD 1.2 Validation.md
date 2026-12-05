# BUG-18 Missing step aliases and quoted postconditions block Validation proof extraction

**Status** Reproduced on December 5, 2026 with GASD Parser 2.2.13 (`2026-12-01T23:52:37Z`) and POX 1.2.10 (`2026-12-01T23:43:28Z`). The `Validation/` corpus now supplies the missing step aliases. The parser still accepts the unaliased minimal reproducer. POX reaches proof extraction on the corrected corpus and stops on a quoted postcondition in an imported design.

## Combined reproduction

Run from the repository root with the checked-out parser. The commands use a fresh output directory and can run independently after the first export.

```sh
output=$(mktemp -d)
python3 -m Impl.cli --ast-sem --ast-combine --ast-output "$output/validation-ast.json" Validation/
pox "$output/validation-ast.json" --pot-output "$output/pot.json"
python3 -m Impl.cli --strict --ast-sem --ast-combine --ast-output "$output/strict.ast.json" Validation/
```

| Check | Observed result |
| --- | --- |
| POX before assigning the step aliases | Exit `2` with `AST_ENVELOPE_INVALID` at `Validation/Acceptance/cli_default_info_output_acceptance.gasd:20:97`. The original export contained 41 unaliased step traces across eight GASD 1.2 files. |
| Default parser after assigning the aliases | Exit `0` with 134 passes and zero warnings. The export covers 123 files under `Validation/` and 11 imports. |
| POX after assigning the aliases | Exit `1` with `UNVERIFIABLE_OBLIGATION` at `Design/relative_source_map_paths_design.gasd:50:27`. It reports `Unsupported postcondition shape: "Relative path calculated via realpath"` and produces neither a POT nor Lean output. |
| Strict parser after assigning the aliases | Exit `1` with 510 quoted postcondition errors in `Validation/` and 14 in the imported design files. It withholds the AST. |

## Finding 1. Missing step annotation aliases pass GASD 1.2 validation

GASD 1.2 requires every annotation to declare an `AS` identifier. The parser accepts an unaliased `@trace` on a flow step and exports a source-checked semantic AST marked `PASSED`. [GASD 1.2 annotation identifier rules](../GASDSpecs/GASD-1.2/GASD_Specification.md#146-obligation-identifiers--as-gasd-12-addition) · [First affected acceptance check](../Validation/Acceptance/cli_default_info_output_acceptance.gasd#L20)

### Minimal reproduction and alias control

Save this source as `trace.gasd` in a fresh directory.

```gasd
VERSION 1.2
CONTEXT: "Reproduce parser and POX alias mismatch"
TARGET: "Python3"
NAMESPACE: "audit"

FLOW repro():
    1. LOG "Observe the tagged step" @trace #AT-ALIAS-001
```

```sh
gasd_parser trace.gasd
gasd_parser --ast-sem --ast-combine --json --ast-output trace.ast.json trace.gasd 2> trace.report.json
pox trace.ast.json --pot-output trace.pot.json
gasd_parser --strict --ast-sem --ast-combine --ast-output trace.strict.ast.json trace.gasd
```

| Check | Observed result |
| --- | --- |
| Validation-only command | Exit `0` |
| Validated AST export | Exit `0`, `failureCount` is `0`, and `semantic_validate.status` is `PASSED` |
| Validated AST export with `--strict` | Exit `0`, with the same unaliased step accepted |
| Source inventory | Annotation at `trace.gasd:7:37`, owner `audit.repro.step[1]`, alias `null` |
| Annotation at `/namespaces/audit/flows/repro/pipeline/0/annotations/0` | Scope `STEP`, trace argument `#AT-ALIAS-001`, and alias `null` |
| POX | Exit `2`, `AST_ENVELOPE_INVALID`, no POT. The diagnostic says `pointer annotation does not match its AS alias` at `trace.gasd:7:37`. |

Append `AS TRACE_ALIAS` to the annotated step and repeat with fresh output paths. The parser then records `TRACE_ALIAS` on both the inventory entry and its target. POX exits `0` and emits seven obligations with coverage for all six constructs. Changing only `VERSION 1.2` to `VERSION 1.1` also passes parser validation, while POX independently rejects that file with `VERSION_MISMATCH`.

### Root cause

The lint pass calls `lint_node` for the flow declaration. Its step loop checks dependencies and missing `ACHIEVE` postconditions without applying the annotation alias check to steps or their recovery branches. Source reconciliation confirms the step annotation was preserved and records the two consistent `null` aliases. POX requires a nonempty alias and reports missing and conflicting aliases with the same message. [Parser flow lint](../Impl/semantic/LintEngine.py#L184) · [Parser inventory coverage](../Impl/semantic/CPCInventory.py#L282) · [POX alias check](../../Proof-Obligation-Extractor/Impl/pox/core/pot_construction/cpc_native_input.go#L268)

Adding aliases to the corpus restores the identifiers needed by the POX input check and preserves the existing trace targets.

### Expected behavior and regression coverage

- Apply `LINT-011` to a missing step annotation alias in GASD 1.2, including steps in nested and recovery branches. Locate the error at the annotation token in ordinary validation and export.
- Return exit `1`, mark the export `FAILED`, and preserve an existing AST destination for the invalid source. Verify that the alias-bearing control still exports and extracts successfully.
- Preserve the GASD 1.1 parser behavior for an absent alias. Cover the unaliased 1.1 control and a 1.2 control with two independently aliased annotations on one step.
- When POX receives an older or externally produced artifact with two absent aliases, report the missing required identifier. Keep the alias-mismatch diagnostic for two supplied identifiers that differ.

## Finding 2. Quoted step evidence blocks proof extraction

The parser accepts quoted `ACHIEVE` postconditions as a compatibility extension. The migrated legacy validation plans use that extension for expectations stated in natural language. POX requires a proposition it can translate and stops at the first quoted postcondition. In the combined export, that occurrence comes from a transitive import. Proof readiness depends on the postconditions in both the validation plans and their imports. [Imported postcondition](../Design/relative_source_map_paths_design.gasd#L50) · [Parser compatibility behavior](../README.md#validate-step-postconditions) · [GASD 1.2 ACHIEVE postconditions](../GASDSpecs/GASD-1.2/GASD_Specification.md#71-achieve-postconditions-gasd-12-addition)

### Minimal reproduction and typed control

Save this as `quoted.gasd` and run the commands below in the same directory.

```gasd
VERSION 1.2
CONTEXT: "Isolate proof extraction for a step postcondition"
TARGET: "Python3"
NAMESPACE: "audit"

FLOW repro(value: Integer):
    1. ACHIEVE "Check that the input is nonnegative":
        POSTCONDITION: "The input is nonnegative"
```

```sh
sed 's/POSTCONDITION: "The input is nonnegative"/POSTCONDITION: value >= 0/' quoted.gasd > typed.gasd
for spec in quoted typed; do
    gasd_parser --ast-sem --ast-combine --ast-output "$spec.ast.json" "$spec.gasd"
    pox "$spec.ast.json" --pot-output "$spec.pot.json"
done
```

| Source | Parser 2.2.13 | POX 1.2.10 |
| --- | --- | --- |
| Quoted postcondition | Exit `0`, validated AST marks `quoted-step-postcondition` | Exit `1`, `UNVERIFIABLE_OBLIGATION` at `quoted.gasd:8:23` |
| Typed `value >= 0` | Exit `0`, validated AST includes typed comparison operands | Exit `0`, six obligations and full construct coverage |

### Expected behavior and regression coverage

- Keep a source-located failure for a quoted step outcome with no formal proposition. Identify the parser compatibility extension in the diagnostic so maintainers can distinguish it from an unsupported typed operator.
- For proof-ready validation, translate quoted outcomes in both the entry sources and their transitive imports into typed predicates backed by real outputs, or use the separately specified contract-case evidence mechanism where it applies. Preserve the original assertion, including failure and exit-code checks.
- Exercise both fixtures and a combined run where the quoted step comes from an import. Confirm that rejection identifies the imported occurrence and leaves existing proof artifacts intact. Confirm that the typed control continues to produce a POT and Lean output.
