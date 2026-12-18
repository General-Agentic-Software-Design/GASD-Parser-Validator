# BUG-22 Design and Validation pass semantic export but fail proof extraction

**Fixed in [2.2.19](../Build/ver-2.2/RELEASE_NOTES_2.2.19.md)** · Reproduced December 15, 2026

The existing Design and Validation export commands now produce ASTs that POX 1.2.14 can extract and verify. The parser still promotes warnings to errors for validated exports. The [release checks](#release-checks) cover the installed wheel and both saved ASTs.

## Original failure

Parser repository `f1e0bfa` · `gasd_parser 2.2.18` · `pox 1.2.13` (`5226dcf`)

Both GASD 1.2 directories export with zero warnings and a `PASSED` marker. POX exits 1 for both ASTs with `UNVERIFIABLE_OBLIGATION` and publishes neither a proof obligation tree (POT) nor a Lean file. This blocks downstream verification even when the parser tests pass.

## Which changes affected consumers

Each row uses fresh exports of the indicated revision and the same POX version. Validation includes 135 entry files and 11 Design imports.

| Revision | Parser | Parser warnings, Design / Validation | POX errors, Design / Validation |
|---|---|---:|---:|
| `e4397f0` before [BUG-21](BUG-21-GASD-parser-proof-readiness-errors.md) | 2.2.17 | 28 / 363 | 48 / 359 |
| `e15bac6` after the source corrections | 2.2.18 | 0 / 0 | 40 / 37 |
| `f1e0bfa` after the 1.2 migration | 2.2.18 | 0 / 0 | 40 / 37 |

The last two revisions produce identical POX diagnostic reports. The migration changed ten Design and 24 Validation files without changing parser runtime code. The downstream failure predates that migration. Two earlier edits changed the kinds of obligations POX receives.

- [Path handling](../Design/relative_source_map_paths_design.gasd) replaced quoted guards with type tests on `Any`. POX previously reported five issues in this file. It now reports 15, including six unsupported `IS` guards and nine argument or return type failures. Validation imports this flow.
- [Annotation verification](../Validation/SemanticRegistry/registry_validation.gasd) now declares three optional fields. The 22 comparisons against string literals previously had untyped operands. POX now reports incompatible `Optional<String>` and `String` operands.

## Diagnostic inventory at `f1e0bfa`

The 40 Design errors and 37 Validation errors overlap at the 15 path diagnostics. There are **62 distinct diagnostics in nine files**. Counts describe this revision and should not become hardcoded limits.

| Source | Count | POX finding |
|---|---:|---|
| [relative_source_map_paths_design.gasd](../Design/relative_source_map_paths_design.gasd) | 15 | Type tests and use of `Any` in calls and returns |
| [ast_provenance_design.gasd](../Design/ast_provenance_design.gasd) | 10 | Eight field assignments, one access to `semantic_validate` on `Any` and one `UPDATE` |
| [error_reporting_design.gasd](../Design/error_reporting_design.gasd) | 7 | Six field assignments and a `PERSIST` lacking a value and repository |
| [cli_default_info_output_design.gasd](../Design/cli_default_info_output_design.gasd) | 2 | Field assignments for version and build information |
| [cli_design.gasd](../Design/cli_design.gasd) | 2 | Undeclared `CREATE` targets at lines 85 and 100 |
| [component_design.gasd](../Design/component_design.gasd) | 1 | Undeclared `CREATE` target for version selection |
| [gasd_file_version_design.gasd](../Design/gasd_file_version_design.gasd) | 1 | Access to `gasd_file_version` on an optional marker |
| [version_directive_design.gasd](../Design/version_directive_design.gasd) | 2 | No resolved invocation observation contract for `validation_version` at lines 83 and 112 |
| [registry_validation.gasd](../Validation/SemanticRegistry/registry_validation.gasd) | 22 | Optional fields compared with strings, lines 25–152 |

## Reproduce the original failure

Use revision `f1e0bfa`, parser 2.2.18 and POX 1.2.13. Run from the parser repository root. Each run creates its own directory so a previous result cannot mask a failed publication. The parser should report 58 and 146 passes respectively. On the affected revision both extractions fail before pair verification.

```sh
for suite in Design Validation; do
  scratch=$(mktemp -d "$PWD/.bug22.XXXXXXXX")
  (
    cd "$scratch" || exit 1
    gasd_parser --ast-sem --gasd-ver 1.2 --ast-combine "../$suite" --ast-output input.json &&
    pox --pot-output proof.json input.json &&
    pox --verify-pair input.json proof.json lean_pos.lean
  )
done
```

For a minimal reproduction, save the following as `input.gasd` in a fresh directory and replace `"../$suite"` with `input.gasd` in the three commands above.

```gasd
VERSION 1.2
CONTEXT: "Regression"
TARGET: "Python3"
NAMESPACE: "audit"
TYPE AnnotationVerification:
    structural: Optional<String>
FLOW check():
    1. ACHIEVE "Inspect annotation":
        POSTCONDITION:
            result IS AnnotationVerification
            result.structural == "AST_PATTERN_MATCH"
```

POX rejects line 11. Changing only this fixture's field to `String` allows extraction and pair verification to pass. Real registry entries may lack a verification mode. Preserve that distinction in the fix.

## Other downstream impacts at `f1e0bfa`

**Stale ASTs.** The tracked `_tmp/ast.json` and `_tmp/val_ast.json` still say `PASSED`. Comparing `provenance.sources[].sha512` with the current source bytes relative to `_tmp` finds 10 mismatches out of 58 for Design and 29 out of 146 for Validation (24 entries and five imports). Both semantic content digests differ from fresh exports. Regenerating the ASTs alone reproduces the same POX errors.

**Regression coverage.** [RT-V2-204 in Validation](../Validation/Regression/regression_validation.gasd) expects a generated `PO-` identifier under GASD 1.2. [The design](../Design/obligation_identification_design.gasd) reserves automatic identifiers for older inputs. [The lint engine](../Impl/semantic/LintEngine.py) reports `LINT-011` for a missing alias. A GASD 1.2 field declared as `value: String @min_length(1)` exits 1 with that error. Adding `AS VALUE_MIN` exits 0. The [Python regression cases](../Impl/tests/regression/test_v2_regression.py) still use RT-V2-202 through RT-V2-205 for [older compatibility expectations](../Requirements/ver-2.x/ver-2.0/User_story.md). The RT-V2-204 case checks the exit code without asserting an identifier.

## Acceptance criteria

1. Resolve each diagnostic family at the responsible layer. Use typed GASD for ambiguous operations. Where valid GASD loses information, check the exported AST and coordinate any necessary POX support. Preserve recursive path handling, optional values, registry checks, version selection and failure behavior. Keep BUG-21 warning promotion intact.
2. Extend the [directory export tests](../Impl/tests/acceptance/test_design_directory_validation.py) with a POX integration check for both full directories. Use the [existing POX controls](../Impl/tests/acceptance/test_step_annotation_aliases.py) as a starting point. With POX and Lean available, require zero parser warnings, successful extraction, nonempty POT and Lean outputs, and successful `--verify-pair` against each exact input AST. Report missing prerequisites separately.
3. Add focused coverage for optional values both present and absent, typed `IS` branches, record assignments and resolved calls. Include a failing control to ensure invalid obligations cannot publish a successful pair.
4. Refresh the tracked ASTs from the corrected inputs and verify every source digest including imports. Rebuild downstream pairs from the matching ASTs. Detect a changed source even if an older artifact still carries `PASSED`.
5. Reconcile the version regression IDs across requirements, Design, Validation and Python tests. Test the 1.2 missing-alias error and preservation of an authored alias directly. Keep older inputs in isolated compatibility tests with distinct expectations. Run project validation under GASD 1.2 and rerun the full parser test suite.

## Release checks

The [build plan](../Build/ver-2.2/build_plan.gasd) ran in order. Each row records the checks completed before advancing.

| Phase | Verified result |
|---|---|
| 1. Design | All 58 GASD 1.2 files passed. POX verified the Design pair after updates to recursive path handling, typed records, optional markers, version selection and resolved calls. |
| 2. Validation | All seven folders and six named scenarios passed. The combined export covered 135 entries and 11 Design imports. POX verified the Validation pair. |
| 3. Testing | All 1,106 original tests passed unchanged before adding tests. Thirteen new cases exposed missing checks or incorrect behavior on the baseline. GASD 1.2 regression tests now check both `LINT-011` and preservation of `AS VALUE_MIN`. Legacy cases have separate identifiers. |
| 4. Implementation | The new tests passed. [Source reconciliation](../Impl/semantic/CPCInventory.py) counts only numbered steps as producers. [Proof handoff](../Impl/proof_handoff.py) rejects stale or incomplete exports and preserves existing output on failed extraction. |
| 5. Quality | All 1,126 tests and 49 bundled examples passed. Default and explicit 1.2 exports agreed on semantic content and source inventory. Both proof pairs passed verification. Swapping the inputs failed verification. |
| 6. Packaging | The full suite passed again under 2.2.19. The wheel installed in a clean environment. The installed CLI passed the export, fingerprint, reconciliation and GEP-7 checks. Both tracked ASTs match the verified release pairs. |

[Release artifacts and verification counts](../Build/ver-2.2/RELEASE_NOTES_2.2.19.md#verification) include both ASTs, proof obligation trees and Lean files. POX 1.2.14 supports the structured record operations used here. The parser itself requires no POX installation or additional options.
