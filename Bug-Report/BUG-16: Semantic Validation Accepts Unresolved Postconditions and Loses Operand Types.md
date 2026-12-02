# BUG-16 Semantic validation accepts unresolved postconditions and loses operand types

GASD Parser 2.2.12 (build `2026-12-01T22:14:12Z`) validates all 53 files under `Design/` with zero warnings and publishes a combined semantic AST marked `PASSED`. The AST includes a call to the undeclared `SHA512_HEX` operation in a step postcondition. It also collapses named `IS` checks into undelimited text and exports some resolved return calls as `String` operands. POX 1.2.9 stops at the SHA-512 predicate and withholds the POT. [SHA-512 predicate](../Design/ast_provenance_design.gasd#L153) · [CPC semantic preservation requirements](../Requirements/ver-2.x/ver-2.1/GASD_Parser_AST_Requirements.md#ast-req-002-verify-that-gasd-constraints-survive-parsing)

## Reproduction

From the parser repository root, run the following commands.

```sh
audit_dir=$(mktemp -d)
gasd_parser Design/*.gasd
gasd_parser --ast-sem --ast-combine --ast-output "$audit_dir/ast.json" Design/*.gasd
pox --pot-output "$audit_dir/pot.json" "$audit_dir/ast.json"
```

Both parser commands exit `0`. POX exits `1` with the following first diagnostic.

```text
[UNVERIFIABLE_OBLIGATION] Unsupported nonliteral comparison: result.sha512==SHA512_HEX(result.data) at Design/ast_provenance_design.gasd:153:23
```

Save the following as `return_call.gasd` to isolate the return export issue. Both parser invocations succeed on this file. The declared callee returns `Integer`, but the exported `verify` step's `targetExpression` has `kind: "String"`, `type.baseType: "String"`, and `value: "produce()"`. Changing `verify` to `-> String` produces `ReturnTypeMismatch` in the parser. The negative control confirms that validation already has the callee's type. [Return validation](../Impl/semantic/SemanticPipeline.py#L508) · [Operation type resolution](../Impl/semantic/SemanticPipeline.py#L560)

```gasd
VERSION 1.2
CONTEXT: "Return a typed flow call"
TARGET: "Python3"
NAMESPACE: "audit"

FLOW produce() -> Integer:
    1. RETURN 42

FLOW verify() -> Integer:
    1. RETURN produce()
```

```sh
gasd_parser return_call.gasd
gasd_parser --ast-sem --ast-combine --ast-output return_call.ast.json return_call.gasd
```

## Findings in Design

| Finding | Source and current behavior |
| --- | --- |
| Unresolved call in an `APPLY` postcondition | `result` is asserted as `SourceCapture`. `SHA512_HEX` appears in quoted strategy algorithms and lacks a callable declaration. The AST stores the right operand as text and validation passes. [Strategy algorithms](../Design/ast_provenance_design.gasd#L127) · [Comparison](../Design/ast_provenance_design.gasd#L153) |
| Unresolved name in `ACHIEVE` postconditions | Two steps compare `flags.ast` with `undefined`. The literal grammar includes `null` and `void`, and `undefined` has no declared binding at either site. Both predicates pass validation. [CLI design](../Design/cli_design.gasd#L67) · [Component design](../Design/component_design.gasd#L55) · [Literal grammar](../GASDSpecs/GASD-1.2/GASD_Specification.md#L1132) |
| Named `IS` checks lose their operator boundary | `global_version IS String` and `content IS String` become `global_versionISString` and `contentISString` in `conditionNodes` and `postconditions`. The same export issue reproduces with a declared `content: String` parameter. [Version check](../Design/cli_design.gasd#L71) · [Content check](../Design/cli_design.gasd#L92) · [Condition serialization](../Impl/ast/ASTGenerator.py#L673) |
| Return calls lose callee and type information | Seven return diagnostics in the combined extraction traversal point to calls exported as `String`, including a recursive call to `capture_source_queue` and `ArtifactDelivery.write_stdout(payload)`. [Recursive call](../Design/ast_provenance_design.gasd#L164) · [Delivery call](../Design/ast_provenance_design.gasd#L191) |
| Unsupported action and pattern syntax passes through as actions | The AST exports three `MATCH` type-pattern arms as `IS` operations, and exports `RECORD` as a flow operation. Appendix A specifies the `MATCH` patterns and action keywords. The parser also explicitly recognizes `EXECUTE`, an extension beyond that action list. [MATCH arms](../Design/relative_source_map_paths_design.gasd#L60) · [RECORD step](../Design/version_directive_design.gasd#L108) · [GASD actions](../GASDSpecs/GASD-1.2/GASD_Specification.md#L1064) · [Parser action grammar](../Impl/grammar/GASDParser.g4#L211) |

The existing predicate check accepts quoted step outcomes for compatibility. GASD 1.2 Appendix A defines `ACHIEVE` postconditions as comparisons or `IS` tests and explicitly permits quoted outcomes in `CONTRACT` cases. A strict language diagnostic should explain that distinction. A mode that preserves the step extension should identify it in the AST or in the compatibility report. [Current quote handling](../Impl/parser/ParseTreeAPI.py#L63) · [GASD postcondition grammar](../GASDSpecs/GASD-1.2/GASD_Specification.md#L1074) · [Contract evidence rules](../GASDSpecs/GASD-1.2/GASD_Specification.md#L437)

## Expected behavior

- Resolve names, fields, and call signatures in machine-readable step predicates. Check operand types and report unresolved names or incompatible operands at the predicate in ordinary validation and validated AST export. The current semantic equality check handles a narrow `Float`/`Integer` case on `ACHIEVE`. [Equality validation](../Impl/semantic/SemanticPipeline.py#L368)
- Preserve the operand, `IS` operator, and asserted type in the semantic AST. Preserve the resolved callee, arguments, and return type when exporting a typed call. Exercise the source inventory for both cases.
- Diagnose malformed `MATCH` arms and undeclared operations for strict GASD 1.2 input. Give accepted extensions explicit semantics and identify compatibility constraints for CPC consumers.
- Keep valid typed reference and arithmetic comparisons eligible for GASD validation. A CPC compatibility check can report proof forms unsupported by the selected POX rules before handoff. [GASD expression grammar](../GASDSpecs/GASD-1.2/GASD_Specification.md#L1081) · [Companion POX BUG-13](../../Proof-Obligation-Extractor/Bug-Report/BUG-13%20-%20POX%20rejects%20typed%20comparisons%20and%20typed%20CREATE%20returns.md)
