# BUG-20 GASD Parser misses proof-readiness blockers and stops at the first declaration error

GASD Parser 2.2.16 exports quoted `IF` and `ENSURE` guards as strings. A validated AST can therefore report `PASSED` even though a prose guard prevents POX from extracting a proof obligation for the branch. Ordinary GASD validation accepts prose guards, and a bundled GASD 1.2 example uses one. Default validated AST export should report proof-readiness warnings for these guards. The corpus audit also exposed missing result-type evidence and a declaration validation path that stops after its first error. [Parser guard handling](../Impl/semantic/SemanticPipeline.py#L548) · [Bundled example](../Specs/examples/gasd-1.2/game_state_rollback_sync.gasd#L42)

Reproduced December 5, 2026 on macOS ARM64 with `gasd_parser` 2.2.16 (build `2026-12-05T20:16:43Z`, checkout revision `8ebe8ad`) and POX 1.2.12 (build `2026-12-05T20:14:29Z`). In the parser checkout's `_tmp/val_ast.json`, the first POX failure is the `IF "obj is a dictionary"` guard in `structural_relativization`. The same flow also contains prose guards for lists and absolute paths. [Affected design](../Design/relative_source_map_paths_design.gasd#L57)

## Reproduce

Save this fixture as `repro.gasd` in a fresh directory.

```gasd
VERSION 1.2
CONTEXT: "Guard diagnostic reproduction"
TARGET: "Go"
NAMESPACE: "audit"

FLOW check(items: Integer) -> Boolean:
    1. IF "Items are present":
        RETURN true
    2. RETURN false
```

```sh
gasd_parser repro.gasd --json --ast-output ast.json 2>parse-report.json
pox ast.json --pot-output pot.json
```

## Observed behavior

The parser exits `0` and writes an AST with `semantic_validate.status` set to `PASSED`. The `IF` step has a `String` `targetExpression`, empty `conditionNodes`, and a `RETURN` in its branch. POX exits `1` and withholds the POT and Lean files.

```text
[UNVERIFIABLE_OBLIGATION] IF requires a typed Boolean guard and branch observation at repro.gasd:7:4
```

Changing the guard to `items > 0` produces a Boolean comparison and succeeds in both tools. Changing it to `items` raises `GuardTypeMismatch` during parser validation. The quoted literal takes a dedicated path that preserves its source span and skips Boolean checking. [Parser guard handling](../Impl/semantic/SemanticPipeline.py#L548) · [Boolean validation](../Impl/semantic/StepExpressionResolver.py#L296) · [POX guard requirements](../../Proof-Obligation-Extractor/README.md#exit-codes)

## Expected default behavior

Apply these checks through the existing commands with zero new CLI options.

- During default validated AST export, warn at every quoted `IF` and `ENSURE` literal that proof extraction needs a machine-readable Boolean guard. The warnings should appear in both the human-readable and JSON validation reports. Preserve valid prose in the exported GASD AST and retain `PASSED` for successful GASD validation.
- Warn at predicates and returns where the AST has insufficient type evidence for a concrete observation. Preserve valid dynamic GASD expressions. Reject a bare `Any` operand used as an executable Boolean guard unless the current path establishes its Boolean type.
- Report independent unresolved declarations together during default semantic validation and withhold the AST on validation errors. Use the source location of each failure.
- Exercise the existing default commands in regression tests with prose guards, typed Boolean guards, a bare `Any` guard, missing result-type evidence, and multiple independent declaration errors.

Proof-readiness warnings need an advisory classification in the CLI. The current failure calculation treats every GASD 1.2 `WARNING` as fatal. Adding the new diagnostics to that count alone would prevent output for valid prose. Feed the fatal classification with language-conformance findings and present proof-readiness warnings in both report formats. A warning-only replay should exit `0` with an accurate count and a `PASSED` semantic AST. A semantic error should exit `1`, withhold a new artifact, preserve any existing destination byte for byte, and omit the digest for a newly delivered AST. [GASD 1.2 warning rule](../Impl/cli.py#L318) · [JSON diagnostic representation](../Impl/errors/ErrorReporter.py#L58) · [Publication and report digests](../Impl/cli.py#L401)

| Input condition | Default parser result | AST and report evidence |
| --- | --- | --- |
| Quoted `IF` or `ENSURE` with valid actions | Proof-readiness warning at each literal, exit `0` | Preserve the string operand and both branch actions or the `OTHERWISE` path. The step occurrence remains addressable. |
| Typed Boolean `IF` or `ENSURE` | No guard diagnostic, exit `0` | The guard occurrence points to a Boolean operand tree with the authored span. |
| Bare `Integer` or unrefined `Any` used as a Boolean guard | Error at the guard operand, exit `1` | No new validated AST or publication digest. |
| Boolean comparison that consumes an unresolved dynamic member | Proof-readiness warning at that member, exit `0` if the rest of the input is valid | Preserve the `Any` member type and its link to the producer or input. Include the missing observation type in the diagnostic. |
| Typed guard or return that POX cannot lower | Preserve the typed AST on a successful GASD export | POX reports the unsupported operation at extraction. A known `Integer` projection such as `List<Any>.length` has concrete evidence even when the element type is dynamic. |

## Audit of the parser checkout ASTs

This audit used `_tmp/ast.json` and `_tmp/val_ast.json` from the GASD-Parser-Validator checkout. All 188 unique sources matched their recorded SHA-512 digests. Fresh runs with the same Design or Validation inputs regenerated the original semantic content fingerprints and reported zero errors and warnings. Validation has 131 entry files and imports 11 Design files.

| Input | Source files | Parser status | Quoted `IF` | Quoted `ENSURE` | Typed guards in inventory |
| --- | ---: | --- | ---: | ---: | ---: |
| `_tmp/ast.json` | 57 | `PASSED` | 11 | 12 | 13 |
| `_tmp/val_ast.json` | 142 | `PASSED` | 3 | 294 | 0 |

The three `IF` guards in `relative_source_map_paths_design.gasd` occur in both exports. The total is 317 distinct quoted guards in 65 source files. The source inventory keeps their enclosing steps and omits guard-specific entries for the prose literals. The complete line list is below. [Guard inventory capture](../Impl/semantic/CPCInventory.py#L312)

### Captured AST identity and replay

The following prefixes identify the audited files across both checkouts. Byte SHA-512 identifies the supplied artifact, while the content fingerprint identifies its normalized semantic content. A fresh export can change generated IDs and validation metadata. Verify the fresh artifact's byte digest against its own report and compare its content fingerprint to the supplied export. [AST fingerprint definitions](../README.md#ast-provenance)

| Checkout and input | Entry files | Provenance sources | Inventory pointers | Supplied SHA-512 prefix | Content SHA-512 prefix |
| --- | ---: | ---: | ---: | --- | --- |
| GASD Parser, `_tmp/ast.json` | 57 | 57 | 3,111 | `446f788ce463c3b3` | `bfb77c5a618522e1` |
| GASD Parser, `_tmp/val_ast.json` | 131 | 142 | 4,028 | `3ae83ad204048147` | `c46b789e580bad2e` |
| POX, `_tmp/ast.json` | 45 | 45 | 3,051 | `85b8be2468cf022d` | `c812f1d696faf5b7` |
| POX, `_tmp/val_ast.json` | 163 | 164 | 10,318 | `0a9e348e43006051` | `a4826ab1d33859fc` |

Run from the root of either checkout to replay its two exports. The replay uses the original logical paths, checks the supplied digests and inventory pointers, and writes fresh output to temporary directories. The `Validation` replay lists the entry sources so the parser discovers the recorded Design imports itself. The released baseline passes both scopes with zero warnings. A fix that exports richer typed operands can change the content fingerprint. For a fixed build, compare repeated exports of the same input and assert the corrected AST behavior against the regressions below.

```sh
python3 - <<'PY'
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

cwd = Path('_tmp').resolve()
failures = []
for name, scope in (('ast.json', 'Design'), ('val_ast.json', 'Validation')):
    try:
        data = (cwd / name).read_bytes()
        supplied = json.loads(data)
        marker = supplied['semantic_validate']
        embedded = marker['semantic_ast_bytes_sha512'].encode()
        assert data.count(embedded) == 1, 'embedded digest occurrence'
        zeroed = data.replace(embedded, b'0' * 128, 1)
        assert hashlib.sha512(zeroed).hexdigest() == embedded.decode(), 'embedded digest'
        for record in supplied['provenance']['sources']:
            source = (cwd / record['path']).read_bytes()
            assert hashlib.sha512(source).hexdigest() == record['sha512'], record['path']
        for record in supplied['source_inventory']:
            node = supplied
            for token in record['pointer'][1:].split('/'):
                key = token.replace('~1', '/').replace('~0', '~')
                node = node[int(key)] if isinstance(node, list) else node[key]
            assert isinstance(node, dict), record['pointer']
        entries = [row['path'] for row in supplied['provenance']['sources']
                   if row['path'].startswith(f'../{scope}/')]
        with tempfile.TemporaryDirectory(prefix='bug20-replay-') as out_dir:
            dest = Path(out_dir) / name
            run = subprocess.run(
                ['gasd_parser', '--ast-combine', '--json', '--ast-output', str(dest), *entries],
                cwd=cwd, capture_output=True, text=True,
            )
            report = json.loads(run.stderr)
            assert run.returncode == 0 and not run.stdout, report
            output = dest.read_bytes()
            assert hashlib.sha512(output).hexdigest() == report['semantic_ast_sha512']
            fresh = json.loads(output)['semantic_validate']
            assert fresh['status'] == 'PASSED'
            assert fresh['semantic_ast_content_sha512'] == marker['semantic_ast_content_sha512']
            warnings = sum(row['warningCount'] for row in report['reports'])
            print(name, report['successCount'], 'sources passed,', warnings, 'warnings')
    except (AssertionError, OSError, ValueError, LookupError) as error:
        failures.append((name, str(error)))
for name, error in failures:
    print(name, error)
raise SystemExit(bool(failures))
PY
```

### Additional validation gaps found by checking accepted flows

The follow-up audit checked the full set of flow operations in the same two ASTs and replayed focused variants using the released default parser and POX commands. The variants below exercise validation gaps in constructs present in the corpus. [POX coverage findings](../../Proof-Obligation-Extractor/Bug-Report/BUG-16-POX-handoff-after-GASD-validation-fixes.md#additional-coverage-failures-in-accepted-claims)

| Gap | Evidence in the two ASTs | Focused reproduction and expected default validation |
| --- | --- | --- |
| `MATCH` selector and patterns escape type validation | Both exports carry `MATCH path` as a `String` literal-shaped node with value `path`, although the source expression is a reference to a `String` parameter. The two case ranges at lines 48 and 49 have equal start and end columns. [Source](../Design/relative_source_map_paths_design.gasd#L46) | In a Boolean match with `DEFAULT`, use an undeclared selector or replace the `true` pattern with `"not boolean"`. Each variant passes parser validation. Resolve and preserve the typed selector, check pattern compatibility even with `DEFAULT`, and record each case's authored span. |
| `CREATE` checks field presence and leaves assignments unresolved | The Design AST contains 16 `PROPERTY` nodes under five `CREATE` blocks. The operands are strings, including the linked step-result assignment for `SourceEntry.path` and the call supplying `SemanticArtifactResult.fingerprints`. [Source entry construction](../Design/ast_provenance_design.gasd#L181) · [Artifact construction](../Design/ast_provenance_design.gasd#L230) | In `CREATE Item` with `count: Integer`, changing `count = 1` to `count = "invalid"` or `count = missing_count` passes. Adding an undeclared `extra` field or constructing an undefined type also passes. Resolve the constructed type, validate assignment targets and values, and export typed field assignments with source ranges. |
| `UPDATE` retains the assignment as text | The only `UPDATE` in the Design AST stores `result_of(step1).imports=result_of(step2)` as a string, with no resolved receiver or RHS step reference. [Corpus update](../Design/ast_provenance_design.gasd#L272) | For an `Item` with `count: Integer`, `UPDATE value.count = "invalid"` and `UPDATE value.bad = 17` pass. Resolve the receiver and RHS, reject invalid fields and value types, and preserve the typed mutation in the AST. |
| `PERSIST` leaves the persisted value and destination unresolved | The Design AST stores `SyntaxError via ErrorReporter` as one string. [Corpus persistence step](../Design/error_reporting_design.gasd#L150) | Given a declared `Item` and `Store`, replacing either operand in `PERSIST Item via Store` with an undeclared name passes. Resolve the value and destination by default and report unresolved references at the operands. |
| Numbered result references survive a nonterminating `ON_ERROR` path | The four `ON_ERROR` handlers in `capture_source_queue` return from their paths. They are terminating controls for the same flow-state machinery. [Corpus handlers](../Design/ast_provenance_design.gasd#L171) | In the recovery fixture below, `RETURN result_of(step 1).label` passes even though the logging handler can reach it without a result from step 1. The equivalent bare `RETURN result.label` correctly raises `UnresolvedReturnOperand`. Check numbered-result availability on every continuing predecessor of the consumer. |

`_res_match` builds a string operand and the exhaustiveness check accepts `DEFAULT` before validating a selector. The field-property visitor joins the assigned name and value into text, and `_validate_create` uses that text to check that required names occur. The flow-state join adds a completed step to the visible set after combining normal and recovery states, even when the recovery state has no result from that step. [MATCH export](../Impl/semantic/SemanticPipeline.py#L216) · [Exhaustiveness](../Impl/semantic/SemanticPipeline.py#L818) · [Property export](../Impl/ast/ASTGenerator.py#L1079) · [CREATE validation](../Impl/semantic/SemanticPipeline.py#L796) · [Recovery join](../Impl/semantic/SemanticPipeline.py#L612)

Use the report's GASD 1.2 header and replace the flow with the following recovery reproduction. The default parser and POX currently both succeed. Changing `ON_ERROR` to `RETURN "missing"` makes the numbered reference safe because only the successful step path can reach it. Returning the input `label` also succeeds with the logging handler because the input is available on either path.

```gasd
TYPE Item:
    label: String

FLOW check(label: String) -> String:
    1. ACHIEVE "Read value"
        POSTCONDITION: result IS Item
        POSTCONDITION: result.label == label
        ON_ERROR: LOG "missing"
    2. RETURN result_of(step 1).label
```

### Dynamic expressions lack proof-readiness diagnostics

Fifty-nine `ACHIEVE` comparisons in the Validation export project fields from an `Any` result. Two `ACHIEVE` steps in the rationale acceptance file lack a unique result record. Fields with a declared or uniquely inferred result record pass the same extraction path. GASD 1.2 §7.1 permits field predicates, so a readiness warning should identify the missing observation type and let the source author supply concrete evidence where needed. The POX report lists all affected lines. [GASD 1.2 §7.1](../GASDSpecs/GASD-1.2/GASD_Specification.md#71-achieve-postconditions-gasd-12-addition) · [Result type inference](../Impl/semantic/SemanticPipeline.py#L485) · [POX findings](../../Proof-Obligation-Extractor/Bug-Report/BUG-16-POX-handoff-after-GASD-validation-fixes.md#unresolved-observation-evidence)

The Design exports also certify dynamic member guards at `ast_provenance_design.gasd` lines 179 and 205 and `Any`-valued return expressions at `relative_source_map_paths_design.gasd` lines 66 and 67. These are valid dynamic GASD expressions. The prose guard on line 65 provides no machine-readable refinement of `obj` to `String` for the call on line 66. [Dynamic guards](../Design/ast_provenance_design.gasd#L176) · [Dynamic returns](../Design/relative_source_map_paths_design.gasd#L57)

A focused variation of the report fixture exposes a related validation error. Replace `items: Integer` with `items: Any` and the guard with `IF items:`. The parser still exits `0`, records the step as having a formal guard and supplies an `Any` operand in `conditionNodes`. POX exits `2` with `AST_ENVELOPE_INVALID` because its guard pointer requires a Boolean target. Declaring `items: Boolean` makes both tools succeed. `require_boolean` currently uses assignment compatibility with `allow_any=True`. [Boolean check](../Impl/semantic/StepExpressionResolver.py#L296) · [Compatibility check](../Impl/semantic/StepExpressionResolver.py#L75) · [POX inventory kind](../../Proof-Obligation-Extractor/Impl/pox/core/pot_construction/cpc_native_input.go#L125)

### Standalone declaration diagnostics stop at the first error

Running the parser on each of the 188 sources separately produced 161 validated ASTs. Twenty-seven Design files rely on definitions in the wider project and report a missing type, decision target, or component dependency when isolated. Those definitions resolve in the original combined input. The standalone runs expose a reporting flaw. Each failure reports a single semantic error, and three unresolved decision or component references point to `1:1` instead of the affected declaration. [Exception handling in the CLI](../Impl/cli.py#L286) · [Missing type handling](../Impl/semantic/SemanticPipeline.py#L123) · [Missing decision and component references](../Impl/semantic/SemanticPipeline.py#L1090)

For an independent reproduction, keep the fixture header and replace the `FLOW` with the following declarations. Default validation reports only `MissingFirst` at `7:11`. It should report both missing types in the same run and publish no validated AST.

```gasd
TYPE First:
    value: MissingFirst

TYPE Second:
    value: MissingSecond
```

### Batch regression for later files, flows, and diagnostics

Save these two files in the directory with `repro.gasd` from the first reproduction. The filenames put the unresolved declarations first in the validator's source order.

`01_declarations.gasd`

```gasd
VERSION 1.2
CONTEXT: "Independent declaration diagnostics"
TARGET: "Go"
NAMESPACE: "audit.declarations"

TYPE First:
    value: MissingFirst

TYPE Second:
    value: MissingSecond
```

`02_flows.gasd`

```gasd
VERSION 1.2
CONTEXT: "Independent flow diagnostics"
TARGET: "Go"
NAMESPACE: "audit.flows"

TYPE Item:
    count: Integer

FLOW bad_guards(count: Integer, payload: Any) -> Boolean:
    1. IF count:
        RETURN true
    2. IF payload:
        RETURN true
    3. RETURN false

FLOW bad_match(flag: Boolean) -> Boolean:
    1. MATCH missing_selector:
        true -> RETURN true
        DEFAULT -> RETURN false

FLOW bad_create() -> Item:
    1. CREATE Item:
        count = "invalid"
        extra = 17
    2. RETURN result_of(step 1)

FLOW prose_only() -> Boolean:
    1. ENSURE "Evidence is present" OTHERWISE THROW "missing"
    2. RETURN true
```

```sh
set -eu
gasd_parser repro.gasd --json --ast-output keep.ast.json 2>control.report.json
cp keep.ast.json keep.before.json
mixed_rc=0
gasd_parser 01_declarations.gasd 02_flows.gasd --ast-combine --json \
    --ast-output keep.ast.json >mixed.stdout 2>mixed.report.json || mixed_rc=$?
printf 'Parser exit %s\n' "$mixed_rc"
test "$mixed_rc" -eq 1
cmp keep.before.json keep.ast.json
test ! -s mixed.stdout
jq '{status: .semantic_validate.status, successCount, failureCount, incompleteCount,
     semantic_ast_sha512, reports: [.reports[] |
         {sourceFile, validationStatus, errorCount, warningCount, errors}]}' mixed.report.json
```

On 2.2.16, the mixed run exits `1`, reports only `MissingFirst` at `01_declarations.gasd:7:11`, and sets `failureCount: 1` and `incompleteCount: 1`. The second file gets `validationStatus: "INCOMPLETE"` and zero diagnostics. Running the second file alone reports one `GuardTypeMismatch` for `count` at `10:10`. The existing destination survives both the JSON and human-readable failure paths, and a fresh output destination stays absent. The failed JSON report omits `semantic_ast_sha512`.

The fixed default run should report the following independent findings together. Lines are one-based, and columns are zero-based with an exclusive end. Additional diagnostics for a genuinely dependent failure should point back to the initiating error.

| Source | Span | Diagnostic |
| --- | --- | --- |
| `01_declarations.gasd` | Line 7, columns `[11, 23)` | Error for unknown type `MissingFirst`. |
| `01_declarations.gasd` | Line 10, columns `[11, 24)` | Error for unknown type `MissingSecond`. |
| `02_flows.gasd` | Line 10, columns `[10, 15)` | `GuardTypeMismatch` for the `Integer` guard `count`. |
| `02_flows.gasd` | Line 12, columns `[10, 17)` | Error for the unrefined `Any` guard `payload`. |
| `02_flows.gasd` | Line 17, columns `[13, 29)` | Error for unbound `MATCH` selector `missing_selector`, even with `DEFAULT`. |
| `02_flows.gasd` | Line 23, columns `[16, 25)` | Error for assigning a String literal to the `Integer` field `count`. |
| `02_flows.gasd` | Line 24, columns `[8, 13)` | Error for undeclared field `extra`. |
| `02_flows.gasd` | Line 28, columns `[14, 35)` | Proof-readiness warning for the quoted `ENSURE` literal. |

Repeat with the input arguments reversed, with a fresh `--ast-output` path, and with `--json` alone. Expect the same diagnostic set, `failureCount: 2`, a `FAILED` marker, and no new AST bytes or publication digest. The human-readable report should include the same source findings. Export a separate warning-only control by adding `ENSURE "Evidence is present" OTHERWISE THROW "missing"` between the `IF` block and final return in `repro.gasd`, with the steps renumbered. Expect two advisories, at lines 7 and 9, and a successful AST carrying the original branch actions. The typed Boolean control should still export without advisories. [CLI diagnostic accounting](../Impl/cli.py#L305) · [CLI publication](../Impl/cli.py#L389)

## Standalone source diagnostics

These are the diagnostics emitted by the released parser when each Design source is given on its own. The combined Design and Validation exports have the project context described above.

| Isolated source | Reported location | Diagnostic |
| --- | --- | --- |
| [Design/achieve_postcondition_design.gasd](../Design/achieve_postcondition_design.gasd#L49) | 49:42 | UnknownType reference: 'GASDFile' |
| [Design/annotation_handling_design.gasd](../Design/annotation_handling_design.gasd#L38) | 38:28 | UnknownType reference: 'AnnotationRule' |
| [Design/architecture_deps_design.gasd](../Design/architecture_deps_design.gasd#L34) | 34:12 | UnknownType reference: 'SymbolLink' |
| [Design/assumption_system_design.gasd](../Design/assumption_system_design.gasd#L39) | 39:39 | UnknownType reference: 'GASDFile' |
| [Design/backward_compatibility_design.gasd](../Design/backward_compatibility_design.gasd#L1) | 1:1 | DecisionTargetError: Unknown symbol 'SemanticPipeline' in DECISION Semantic Integration Pattern |
| [Design/builtin_types_design.gasd](../Design/builtin_types_design.gasd#L41) | 41:40 | UnknownType reference: 'SymbolTable' |
| [Design/component_design.gasd](../Design/component_design.gasd#L1) | 1:1 | DecisionTargetError: Unknown symbol 'GASDCLI' in DECISION Flag Consolidation |
| [Design/context_directive_design.gasd](../Design/context_directive_design.gasd#L31) | 31:33 | UnknownType reference: 'Directive' |
| [Design/cross_file_test_matrix.gasd](../Design/cross_file_test_matrix.gasd#L37) | 37:37 | UnknownType reference: 'JSON' |
| [Design/decision_resolution_design.gasd](../Design/decision_resolution_design.gasd#L34) | 34:24 | UnknownType reference: 'SymbolLink' |
| [Design/dependency_semantics_design.gasd](../Design/dependency_semantics_design.gasd#L49) | 49:25 | UnknownType reference: 'FlowRule' |
| [Design/error_reporting_design.gasd](../Design/error_reporting_design.gasd#L1) | 1:1 | UnknownComponent: Unknown component dependency: 'ParseTreeAPI' |
| [Design/flow_semantic_analysis_design.gasd](../Design/flow_semantic_analysis_design.gasd#L46) | 46:14 | UnknownType reference: 'SemanticFlowStep' |
| [Design/global_invariants_design.gasd](../Design/global_invariants_design.gasd#L22) | 22:16 | UnknownType reference: 'ResolvedExpression' |
| [Design/human_in_loop_design.gasd](../Design/human_in_loop_design.gasd#L24) | 24:12 | UnknownType reference: 'SymbolLink' |
| [Design/invariant_model_design.gasd](../Design/invariant_model_design.gasd#L50) | 50:37 | UnknownType reference: 'GASDFile' |
| [Design/lint_engine_design.gasd](../Design/lint_engine_design.gasd#L78) | 78:25 | UnknownType reference: 'GASDFile' |
| [Design/namespace_import_design.gasd](../Design/namespace_import_design.gasd#L39) | 39:33 | UnknownType reference: 'SymbolEntry' |
| [Design/obligation_identification_design.gasd](../Design/obligation_identification_design.gasd#L48) | 48:32 | UnknownType reference: 'GASDFile' |
| [Design/parse_tree_design.gasd](../Design/parse_tree_design.gasd#L85) | 85:33 | UnknownType reference: 'GasdFileContext' |
| [Design/resource_block_design.gasd](../Design/resource_block_design.gasd#L32) | 32:22 | UnknownType reference: 'ResourceNode' |
| [Design/semantic_error_reporting_design.gasd](../Design/semantic_error_reporting_design.gasd#L24) | 24:14 | UnknownType reference: 'SourceRange' |
| [Design/semantic_hashing_design.gasd](../Design/semantic_hashing_design.gasd#L44) | 44:26 | UnknownType reference: 'SemanticNodeBase' |
| [Design/semantic_validation_design.gasd](../Design/semantic_validation_design.gasd#L142) | 142:22 | UnknownType reference: 'GASDFile' |
| [Design/strategy_resolution_design.gasd](../Design/strategy_resolution_design.gasd#L32) | 32:24 | UnknownType reference: 'ExpressionNode' |
| [Design/symbol_resolution_design.gasd](../Design/symbol_resolution_design.gasd#L39) | 39:14 | UnknownType reference: 'SemanticNodeBase' |
| [Design/type_contract_binding_design.gasd](../Design/type_contract_binding_design.gasd#L47) | 47:18 | UnknownType reference: 'ResolvedExpression' |

## Quoted guard locations

Each listed guard reached the default POX typed-guard check. The imported Design file appears once in this table.

| Source | `IF` lines | `ENSURE` lines |
| --- | --- | --- |
| [Design/cli_design.gasd](../Design/cli_design.gasd#L92) | 92, 106, 110, 122 | — |
| [Design/component_design.gasd](../Design/component_design.gasd#L63) | 63, 67 | — |
| [Design/contract_modeling_design.gasd](../Design/contract_modeling_design.gasd#L100) | — | 100 |
| [Design/cpc_semantic_ast_design.gasd](../Design/cpc_semantic_ast_design.gasd#L49) | — | 49 |
| [Design/dependency_semantics_design.gasd](../Design/dependency_semantics_design.gasd#L62) | — | 62, 66, 80 |
| [Design/gasd_file_version_design.gasd](../Design/gasd_file_version_design.gasd#L74) | — | 74 |
| [Design/invariant_model_design.gasd](../Design/invariant_model_design.gasd#L72) | — | 72 |
| [Design/obligation_identification_design.gasd](../Design/obligation_identification_design.gasd#L75) | — | 75, 79 |
| [Design/relative_source_map_paths_design.gasd](../Design/relative_source_map_paths_design.gasd#L59) | 59, 62, 65 | — |
| [Design/semantic_validation_design.gasd](../Design/semantic_validation_design.gasd#L63) | — | 63, 87, 112 |
| [Design/version_directive_design.gasd](../Design/version_directive_design.gasd#L106) | 106, 107 | — |
| [Validation/Acceptance/acceptance_validation.gasd](../Validation/Acceptance/acceptance_validation.gasd#L43) | — | 43 |
| [Validation/Acceptance/ast_output_exclusive_file_acceptance.gasd](../Validation/Acceptance/ast_output_exclusive_file_acceptance.gasd#L17) | — | 17, 24, 31, 40, 42, 49, 51, 58, 60 |
| [Validation/Acceptance/enforce_invariant_order_acceptance.gasd](../Validation/Acceptance/enforce_invariant_order_acceptance.gasd#L17) | — | 17, 24, 31, 38 |
| [Validation/Acceptance/gasd_file_version_acceptance.gasd](../Validation/Acceptance/gasd_file_version_acceptance.gasd#L31) | — | 31, 40 |
| [Validation/Acceptance/rationale_field_acceptance.gasd](../Validation/Acceptance/rationale_field_acceptance.gasd#L33) | — | 33 |
| [Validation/Acceptance/relative_source_map_paths_acceptance.gasd](../Validation/Acceptance/relative_source_map_paths_acceptance.gasd#L33) | — | 33, 40, 47, 54 |
| [Validation/Acceptance/semantic_validation_marker_acceptance.gasd](../Validation/Acceptance/semantic_validation_marker_acceptance.gasd#L29) | — | 29 |
| [Validation/CLI/cli_version_validation.gasd](../Validation/CLI/cli_version_validation.gasd#L22) | — | 22, 30, 38, 58 |
| [Validation/Design/annotation_handling_tests.gasd](../Validation/Design/annotation_handling_tests.gasd#L21) | — | 21, 28, 35, 42, 49, 60 |
| [Validation/Design/architecture_deps_tests.gasd](../Validation/Design/architecture_deps_tests.gasd#L21) | — | 21, 28, 35, 42, 49, 56, 63, 70, 81 |
| [Validation/Design/ast_output_exclusive_file_tests.gasd](../Validation/Design/ast_output_exclusive_file_tests.gasd#L26) | — | 26, 33, 40, 42, 44, 46, 48, 50, 57, 61 |
| [Validation/Design/ast_sem_cli_tests.gasd](../Validation/Design/ast_sem_cli_tests.gasd#L21) | — | 21, 28, 35, 42, 49, 56, 58, 65, 72, 79, 90 |
| [Validation/Design/ast_tests.gasd](../Validation/Design/ast_tests.gasd#L20) | — | 20, 27, 34, 44, 46, 48, 58, 60, 67 |
| [Validation/Design/backward_compatibility_tests.gasd](../Validation/Design/backward_compatibility_tests.gasd#L22) | — | 22, 29, 36, 43, 50, 61 |
| [Validation/Design/builtin_types_tests.gasd](../Validation/Design/builtin_types_tests.gasd#L23) | — | 23, 33, 43, 53, 63, 77, 87 |
| [Validation/Design/cli_tests.gasd](../Validation/Design/cli_tests.gasd#L21) | — | 21, 23, 34, 36, 47, 51, 61, 65 |
| [Validation/Design/context_directive_tests.gasd](../Validation/Design/context_directive_tests.gasd#L21) | — | 21, 28, 35, 42, 53 |
| [Validation/Design/cross_file_test_matrix_validation.gasd](../Validation/Design/cross_file_test_matrix_validation.gasd#L21) | — | 21, 28, 35, 46 |
| [Validation/Design/decision_resolution_tests.gasd](../Validation/Design/decision_resolution_tests.gasd#L21) | — | 21, 28, 35, 42, 49, 60 |
| [Validation/Design/design_validation.gasd](../Validation/Design/design_validation.gasd#L35) | — | 35, 42 |
| [Validation/Design/enforce_invariant_order_tests.gasd](../Validation/Design/enforce_invariant_order_tests.gasd#L19) | — | 19, 21, 28, 30 |
| [Validation/Design/error_reporting_tests.gasd](../Validation/Design/error_reporting_tests.gasd#L22) | — | 22, 24, 36, 48, 50, 60 |
| [Validation/Design/flow_semantic_analysis_tests.gasd](../Validation/Design/flow_semantic_analysis_tests.gasd#L21) | — | 21, 28, 35, 42, 49, 56, 63, 70, 77, 84, 95, 102 |
| [Validation/Design/gasd_file_version_tests.gasd](../Validation/Design/gasd_file_version_tests.gasd#L72) | — | 72 |
| [Validation/Design/global_invariants_tests.gasd](../Validation/Design/global_invariants_tests.gasd#L23) | — | 23, 30, 37, 48 |
| [Validation/Design/grammar_tests.gasd](../Validation/Design/grammar_tests.gasd#L21) | — | 21, 28, 35, 42, 53, 60, 71, 73 |
| [Validation/Design/human_in_loop_tests.gasd](../Validation/Design/human_in_loop_tests.gasd#L21) | — | 21, 28, 35, 42, 53 |
| [Validation/Design/namespace_import_tests.gasd](../Validation/Design/namespace_import_tests.gasd#L21) | — | 21, 28, 30, 37, 44, 51, 58, 65, 76 |
| [Validation/Design/parse_tree_tests.gasd](../Validation/Design/parse_tree_tests.gasd#L20) | — | 20, 27, 29, 36, 46, 56, 60 |
| [Validation/Design/rationale_field_tests.gasd](../Validation/Design/rationale_field_tests.gasd#L22) | — | 22, 29, 36 |
| [Validation/Design/relative_source_map_paths_tests.gasd](../Validation/Design/relative_source_map_paths_tests.gasd#L32) | — | 32, 39, 46, 53, 62 |
| [Validation/Design/resource_block_tests.gasd](../Validation/Design/resource_block_tests.gasd#L21) | — | 21, 28, 35, 46 |
| [Validation/Design/semantic_ast_model_tests.gasd](../Validation/Design/semantic_ast_model_tests.gasd#L22) | — | 22, 24, 31, 33, 40, 42, 49, 56, 63, 70, 77, 84, 91, 102, 104, 111, 113, 120, 131, 138 |
| [Validation/Design/semantic_hashing_tests.gasd](../Validation/Design/semantic_hashing_tests.gasd#L21) | — | 21, 28, 35, 42, 49, 56, 63, 74 |
| [Validation/Design/semantic_validation_marker_tests.gasd](../Validation/Design/semantic_validation_marker_tests.gasd#L25) | — | 25, 32, 39, 46, 48, 55 |
| [Validation/Design/semantic_validation_tests.gasd](../Validation/Design/semantic_validation_tests.gasd#L21) | — | 21, 23, 27, 38, 42, 53, 57, 68, 72, 74 |
| [Validation/Design/strategy_resolution_tests.gasd](../Validation/Design/strategy_resolution_tests.gasd#L21) | — | 21, 28, 35, 42, 49, 56, 67 |
| [Validation/Design/symbol_resolution_tests.gasd](../Validation/Design/symbol_resolution_tests.gasd#L21) | — | 21, 28, 35, 42, 49, 56, 63, 70, 77, 84, 91, 102, 109 |
| [Validation/Design/type_contract_binding_tests.gasd](../Validation/Design/type_contract_binding_tests.gasd#L22) | — | 22, 29, 36, 43, 50, 57, 64, 71, 82, 89, 96, 107, 114 |
| [Validation/Linting/linting_validation.gasd](../Validation/Linting/linting_validation.gasd#L107) | — | 107 |
| [Validation/Negative/ast_output_exclusive_file_negative.gasd](../Validation/Negative/ast_output_exclusive_file_negative.gasd#L17) | — | 17, 19, 26, 33, 35, 42, 49 |
| [Validation/Negative/enforce_invariant_order_negative.gasd](../Validation/Negative/enforce_invariant_order_negative.gasd#L16) | — | 16, 22, 28 |
| [Validation/Negative/gasd_file_version_negative.gasd](../Validation/Negative/gasd_file_version_negative.gasd#L41) | — | 41 |
| [Validation/Negative/negative_validation.gasd](../Validation/Negative/negative_validation.gasd#L54) | — | 54 |
| [Validation/Negative/rationale_field_negative.gasd](../Validation/Negative/rationale_field_negative.gasd#L28) | — | 28 |
| [Validation/Negative/relative_source_map_paths_negative.gasd](../Validation/Negative/relative_source_map_paths_negative.gasd#L31) | — | 31, 38, 45 |
| [Validation/Negative/semantic_validation_marker_negative.gasd](../Validation/Negative/semantic_validation_marker_negative.gasd#L29) | — | 29 |
| [Validation/Regression/ast_output_exclusive_file_regression.gasd](../Validation/Regression/ast_output_exclusive_file_regression.gasd#L17) | — | 17, 19, 26, 33 |
| [Validation/Regression/enforce_invariant_order_regression.gasd](../Validation/Regression/enforce_invariant_order_regression.gasd#L17) | — | 17, 19, 26 |
| [Validation/Regression/rationale_field_regression.gasd](../Validation/Regression/rationale_field_regression.gasd#L20) | — | 20, 27 |
| [Validation/Regression/regression_validation.gasd](../Validation/Regression/regression_validation.gasd#L17) | — | 17, 22, 27, 32, 37, 40 |
| [Validation/Regression/relative_source_map_paths_regression.gasd](../Validation/Regression/relative_source_map_paths_regression.gasd#L33) | — | 33, 40, 47 |
| [Validation/Regression/semantic_validation_marker_regression.gasd](../Validation/Regression/semantic_validation_marker_regression.gasd#L19) | — | 19, 25, 29 |
| [Validation/SemanticRegistry/registry_validation.gasd](../Validation/SemanticRegistry/registry_validation.gasd#L109) | — | 109 |

## Audit of the POX checkout ASTs

The inputs for this section were `_tmp/ast.json` and `_tmp/val_ast.json` in the Proof-Obligation-Extractor checkout. The first contains 45 source files and 67 flows. The second contains 164 source files and 728 flows, including an imported Design file. Fresh default exports accepted every file with zero warnings and reproduced the supplied semantic content fingerprints. Every provenance hash matched its current source file. The AST scan walked all flows, branches, and handlers and checked the 13,369 source inventory pointers, numbered producer links, guard types, return types, whole-result assertions, and expression ranges. The POX report records every extraction and claim-binding diagnostic with its location. [POX BUG-16](../../Proof-Obligation-Extractor/Bug-Report/BUG-16-POX-handoff-after-GASD-validation-fixes.md)

| Finding | `ast.json` | `val_ast.json` |
| --- | ---: | ---: |
| Quoted guard survives as a String without a Boolean predicate | 0 | 1 |
| Guard compares a producer member typed as `Any` | 12 | 3 |
| Scalar Boolean guard reads a producer still typed as `Any` after `result == true` | 0 | 212 |
| Producer supplies two distinct whole-result type assertions | 1 | 0 |
| MATCH subject and case patterns remain untyped text | 1 MATCH, 2 arms | 0 |
| Flow explicitly returns `Any` from a presence-only producer | 0 | 14 |

The three imported member guards already occur in the Design AST. The 14 returns are an authoring gap for the proof handoff. Their source explicitly declares `Any` and constrains only presence, so the audit found no concrete type the parser could recover. The typed compound Boolean guard reached POX as a `Logical` node with four typed comparisons. Its rejection belongs to POX. [Dynamic return example](../../Proof-Obligation-Extractor/Validation/Acceptance/EPIC-008/acceptance_validation.gasd#L65) · [Compound guard](../../Proof-Obligation-Extractor/Design/EPIC-006/component_design.gasd#L440)

The supplied validation AST has one quoted guard in `prose_guard`. The literal occupies line 19, columns `[14, 47)`. Its step keeps a typed exceptional path with `OTHERWISE THROW`. The baseline certifies it without a warning. After the fix, default parser export should emit the advisory at that literal and still publish the AST for the intended POX rejection check. [Negative fixture](../../Proof-Obligation-Extractor/Validation/Negative/EPIC-003/validation_flow_coverage_validation.gasd#L18)

## Step-result evidence is lost or selected by assertion order

- **Missing member evidence.** Twelve Design guards read fields from an `ACHIEVE` whose only postcondition is `result != null`. Both the linked StepReference and the member are `Any`, yet comparison with a Boolean is accepted. Warn about the unresolved observation type at the member and point to the producer. Preserve a declared record and Boolean member when the author supplies that evidence. [Representative producer and guard](../../Proof-Obligation-Extractor/Design/EPIC-003/component_design.gasd#L329) · [Member resolution](../Impl/semantic/StepExpressionResolver.py#L103)
- **Boolean equality evidence.** In 212 validation flows, the whole producer result is constrained by `result == true`. The JSON retains the Boolean literal but leaves the result operand and the later StepReference typed `Any`. A focused reproduction with an `ACHIEVE` using that postcondition, a guard `ENSURE result_of(step 1) == true OTHERWISE THROW "check failed"`, and a final `RETURN true` certifies and then fails POX. Adding `result IS Boolean` produces a verifiable pair. Resolve and export the Boolean type from this unambiguous equality by default. Check inferred evidence against authored evidence and keep the producer link. [Validation fixture](../../Proof-Obligation-Extractor/Validation/Acceptance/EPIC-001/extraction_patch_validation.gasd#L21) · [Producer analysis](../Impl/semantic/SemanticPipeline.py#L486)
- **Order-dependent assertions.** In `derive_mechanical_procedure`, step 2 asserts both `result IS Optional<RuleRegistryEntry>` and `result IS RuleRegistryEntry`. The parser accepts the source and types the later presence-guard reference as Optional. In a standalone fixture with a record `Entry` and the same two assertions, switching their order changes validation from `PASSED` to `GuardTypeMismatch` at the unchanged `result_of(step 1) != null` guard. The single Optional assertion control passes parser validation, POX extraction, and pair verification. Resolve whole-result evidence consistently and diagnose incompatible assertions at their source. If the assertions are allowed as a payload refinement, export that refinement explicitly and make validation order-independent. [Corpus assertions](../../Proof-Obligation-Extractor/Design/EPIC-003/component_design.gasd#L360) · [First-assertion selection](../Impl/semantic/SemanticPipeline.py#L499)

Use the first fixture's header with the flow below. The parser exits `0` and the guard contains a `StepReference` whose `symbolId` points to step 1. Its type is `Any`, as is the `result` operand in step 1's postcondition. The two `Boolean` literals and the Boolean type of the guard comparison survive. POX 1.2.12 exits `1` with `ENSURE guard: step 1 has no whole-result type assertion (result IS T)` at line 9, column 14.

```gasd
FLOW check() -> Boolean:
    1. ACHIEVE "Evaluate the check"
        POSTCONDITION: result == true
    2. ENSURE result_of(step 1) == true OTHERWISE THROW "check failed"
    3. RETURN true
```

For the parser regression, assert that the producer's `conditionNodes[0].left` and the guard's `targetExpression.left` both carry type `Boolean`, that the guard reference still identifies the same producer, and that `otherwisePath.operation` is `THROW`. Adding a consistent `result IS Boolean` is a positive control for the existing handoff. A field-only equality such as `result.ready == true` gives evidence about `ready` alone. Keep the producer's record type tied to its declared or independently inferred shape. In the assertion-order regression, keep the consumer unchanged and compare both declaration orders for the same outcome and source-located evidence. [Typed expression checks](../Impl/semantic/StepExpressionResolver.py#L172) · [Parser producer type selection](../Impl/semantic/SemanticPipeline.py#L485) · [POX producer lookup](../../Proof-Obligation-Extractor/Impl/pox/core/pot_construction/step_result_return.go#L56)

## MATCH subjects and case patterns bypass type checking

The design AST has a single `MATCH` at `Design/compliance_sample.gasd:38`. The exported subject is a `String` node whose value is the source text `data.tag`. Each arm has a textual pattern and a zero-width case range. The two typed return literals survive. The parser's exhaustiveness test returns early when a DEFAULT arm exists, and the semantic walk never resolves the MATCH subject or checks each pattern against it. [Corpus MATCH](../../Proof-Obligation-Extractor/Design/compliance_sample.gasd#L38) · [MATCH projection](../Impl/semantic/SemanticPipeline.py#L216) · [Exhaustiveness check](../Impl/semantic/SemanticPipeline.py#L817)

Use the same header as above and replace the flow with the following.

```gasd
FLOW check(value: String) -> Boolean:
    1. MATCH value:
        "VIP" -> RETURN true
        DEFAULT -> RETURN false
```

The control and both mutations pass default semantic export. Change the subject to `missing` to reproduce an unbound subject. Replace `"VIP"` with `42` to reproduce a pattern incompatible with String. For the valid control, require a typed subject reference, typed arm pattern with a source span, and an explicit default arm. Diagnostics for an invalid subject or pattern must point to the offending operand even if a DEFAULT exists. POX also verifies the two invalid exports and emits an unreachable default path for the valid control. [POX BUG-16](../../Proof-Obligation-Extractor/Bug-Report/BUG-16-POX-handoff-after-GASD-validation-fixes.md#match-publishes-a-vacuous-default-arm-claim)

## Silent validation failures in the standalone replay

All 208 unique source files from the Proof-Obligation-Extractor bundles also passed default parser export independently with zero warnings. Stock POX verified 136 of the resulting pairs. The following malformed variations of corpus constructs also exported with zero warnings and a `PASSED` marker. The CREATE and VALIDATE errors reproduce together in one default validated export. [POX replay](../../Proof-Obligation-Extractor/Bug-Report/BUG-16-POX-handoff-after-GASD-validation-fixes.md#independent-source-replay-and-silent-failures)

### CREATE and VALIDATE operands bypass semantic resolution

The four corpus `CREATE` sites export their field initializers as synthetic `PROPERTY` steps with String payloads such as `items: input`. The return that projects the field is typed. The parser checks which field names appear in a CREATE block and whether required fields are present. It accepts an unknown field, an unbound initializer value, a value of an incompatible type, and a repeated field initializer. The four distinct `VALIDATE` sites also export an unchecked String operand with a textual AS TYPE link. The parser accepts an unknown value name and an unknown AS TYPE target. A control that validates an `Integer` against a record with a required String field also passes. [CREATE validation](../Impl/semantic/SemanticPipeline.py#L795) · [VALIDATE refinement](../Impl/semantic/SemanticPipeline.py#L665) · [Corpus CREATE](../../Proof-Obligation-Extractor/Design/EPIC-003/native_flow_claims_design.gasd#L52) · [Corpus VALIDATE](../../Proof-Obligation-Extractor/Design/EPIC-002/unique_observation_design.gasd#L45)

With the same fixture header used above, replace the flow with the declarations below. One default export currently accepts the whole file, including the five lines containing the invalid operands. Stock POX publishes 15 obligations at 100% coverage and verifies the pair. The typed control uses only `items = input` for CREATE and `VALIDATE input AS TYPE.Answer` once.

```gasd
TYPE Answer:
    items: List<String>

FLOW check(input: List<String>) -> Optional<List<String>>:
    1. CREATE Answer:
        items = 42
        absent = input
        items = missing
    2. RETURN result_of(step 1).items

FLOW check_validation(input: Answer) -> Integer:
    1. VALIDATE missing AS TYPE.Answer
    2. VALIDATE input AS TYPE.Missing
    3. RETURN 0
```

Validate and export each initializer as a resolved field and typed value. Resolve the VALIDATE operand and AS TYPE target before updating path type evidence. Preserve valid dynamic checks when their target can be resolved. The mixed fixture must produce diagnostics for independent issues at lines 11–13 and 17–18 in the same default run with the five-line header. [GASD VALIDATE binding](../GASDSpecs/GASD-1.2/GASD_Specification.md#53-annotation-enforcement-via-validate-binding)

### AFFECTS references reach POX as unqualified text

The exact bundles contain 56 assumption entries across both ASTs, including their shared source. Their `affected` arrays carry authored strings. In a focused fixture with an annotation aliased `READY`, changing the assumption's target to `MISSING` still certifies and produces a verified pair with no affected obligation. Exporting a second file with a separate legal `READY` alias alongside the first preserves the same bare target string. POX links the original assumption to both files. Resolve local targets to explicit declaration identities or source occurrences. Preserve declared external references with their external identity and diagnose undefined local targets. [Assumption export](../Impl/semantic/SemanticPipeline.py#L1193) · [POX assumption audit](../../Proof-Obligation-Extractor/Bug-Report/BUG-16-POX-handoff-after-GASD-validation-fixes.md#assumption-edges-attach-to-partial-names-and-unrelated-files)

### Branch dependency scope differs at the handoff

The parser validates dependencies against a flattened list of flow steps. POX resolves them in the current and enclosing blocks. The exact POX bundles' 500 top-level dependencies all resolve in the diagnostic ledger. The following fixture, using the first reproduction's header, exposes the discrepancy at a branch boundary. [Parser dependency lint](../Impl/semantic/LintEngine.py#L215) · [POX dependency graph](../../Proof-Obligation-Extractor/Impl/pox/core/pot_construction/semantic_contract.go#L323) · [GASD dependency rule](../GASDSpecs/GASD-1.2/GASD_Specification.md#72-explicit-step-dependencies--depends_on-gasd-12-addition)

```gasd
FLOW check(flag: Boolean) -> Boolean:
    1. IF true:
        2. LOG "producer"
    3. RETURN true DEPENDS_ON STEP 2
```

Both the literal guard and the variation `IF flag:` pass the parser. Stock POX exits `2` for both with `AST_UNRESOLVED_REF` at `repro.gasd:9:4`. The positive control puts the dependent `3. RETURN true DEPENDS_ON STEP 2` inside `IF flag:` and adds `4. RETURN false` after the branch. That pair extracts successfully. The regression should distinguish a guaranteed predecessor, a predecessor available only on one path, and a dependency wholly within a branch. Carry the resolved identity and path evidence through the default handoff. For a dependency the consumer can reach without its required predecessor, report the failing `STEP 2` reference and identify the producer's branch.

## Acceptance criteria for the POX checkout findings

- Apply the fixes through the existing default commands. Add zero CLI options. Warn on every quoted flow guard and every proof-bearing operand that still lacks concrete observation evidence. Preserve valid GASD prose and explicit dynamic types.
- Resolve and export an unambiguous Boolean result type from the existing equality. Report incompatible whole-result evidence and invalid MATCH subjects or patterns as validation errors. Withhold the certified AST when validation has errors.
- Exercise typed CREATE initializers, resolved VALIDATE targets, scoped AFFECTS references, and branch-local step dependencies in the existing default regression commands.
- Report all independent failures in a mixed file and combined export, including those in later flows and branches. Include precise source ranges. Cover quoted IF and ENSURE, inferred and explicit Boolean producer evidence, declared and unresolved record members, both assertion orders, and valid, unbound, and mistyped MATCH fixtures.
- On successful exports, resolve the source inventory pointers against the delivered JSON and verify both the embedded byte digest and the external report digest. Keep proof-readiness warnings visible with exit `0` in JSON and human-readable output. In failure cases, check empty AST stdout, an absent fresh destination, and unchanged bytes at a pre-existing destination.
