# GASD Parser & Validator

The official, canonical parser and validator for the **General Agentic Software Design (GASD)** specification language (Version **1.2**).

Version **2.2.19** preserves Boolean step references during semantic export and verifies the project’s Design and Validation exports with POX. Validated exports continue to treat every warning as an error. [Release notes](Build/ver-2.2/RELEASE_NOTES_2.2.19.md)

Project sources and [bundled examples](Specs/examples/gasd-1.2/) use GASD 1.2. The parser keeps older inputs covered by isolated compatibility tests. Run these checks from the project root.

```sh
gasd_parser --gasd-ver 1.2 Specs/examples/gasd-1.2
gasd_parser --gasd-ver 1.2 --ast-combine Specs/examples/gasd-1.2 --ast-output examples_ast.json
gasd_parser --ast-sem --ast-combine Design --ast-output ast.json
gasd_parser --ast-sem --ast-combine Validation --ast-output val_ast.json
```

## Project Structure

- **[Build/](Build/)**: Contains the [build plan](Build/ver-2.2/build_plan.gasd) and the standalone [installation package](Build/Installation/).
- **[Design/](Design/)**: GASD-level specifications for each parser component (100% compliant).
- **[Impl/](Impl/)**: Core implementation including grammar, AST generation, and semantic validation.
- **[Impl/tests/](Impl/tests/)**: Acceptance, regression, negative, and design tests.
- **[Requirements/](Requirements/)**: Traceable user stories and acceptance criteria (GEP-6 aligned).
- **[Specs/](Specs/)**: Collection of valid and invalid GASD samples used for testing and demo (Includes GASD 1.2 examples).

## The Hallucination Problem & Agent Self-Verification

A core challenge in Agentic Software Engineering is **hallucination**: LLMs forgetting constraints, inventing non-existent APIs, or drifting from the original human design over long contexts.

The `gasd_parser` checks authored specifications against the GASD grammar and semantic rules.

GASD Agents can use this parser for **self-verification loops**:

1. **Human Intent**: A human writes a high-level Design `.gasd` file.
2. **Machine Validation**: The Agent runs `gasd_parser design.gasd` to ensure the human's design is structurally sound.
3. **Agent Implementation**: The Agent breaks the design down into code or lower-level `.gasd` files.
4. **Self-Check**: Before presenting work to the human, the Agent runs `gasd_parser generated.gasd --json`.
5. **Auto-Correction**: If the parser finds semantic errors (e.g., *Duplicate Type*, *Unknown Dependency*), the Agent programmatically reads the JSON error report and corrects its own output before continuing.

By enforcing strict, language-level compliance through standard compiler design, the parser mathematically eliminates design drift and hallucinations within the architecture specifications.

## Getting Started

### Prerequisites

- Python >= 3.9
- [ANTLR4 Runtime](https://www.antlr.org/download.html) (Python 3)

### Installation (Standalone CLI)

The easiest way to use the parser is to install it as a standalone tool:

```bash
python3 -m pip install Build/Installation/dist/gasd_parser-2.2.19-py3-none-any.whl
```

To uninstall the standalone CLI:

```bash
pip3 uninstall gasd_parser
```

See the [Installation README](Build/Installation/README.md) for more details.

## Usage

### Running without Installation (Developer Mode)

If you are developing the parser and want to run it directly from the source, **set up a virtual environment first**:

```bash
# 1. Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate       # macOS/Linux
# .venv\Scripts\activate        # Windows

# 2. Install the required dependencies
pip3 install -r requirements.txt

# 3. Run the parser from the project root
python3 -m Impl.cli path/to/spec.gasd

# 4. Run the full feature demo
python3 demo.py
```

### Validate a specification (Installed)

Once installed, use the `gasd_parser` command:

```bash
# Validate a specification
gasd_parser my_spec.gasd

# Write the Semantic AST from stdout to a file
gasd_parser my_spec.gasd --json > ast.json

# Write the verified AST directly to a file
gasd_parser --ast-output ast.json my_spec.gasd

# Capture the validation report as JSON
gasd_parser my_spec.gasd --json --ast-output ast.json 2> parse-report.json

# Combine the Semantic ASTs for multiple input files
gasd_parser --ast-combine spec1.gasd spec2.gasd > combined.json
```

`--json` selects a JSON validation report on stderr and sends the AST to stdout unless `--ast-output` selects a file. File export without `--json` prints a human-readable report on stderr. Validated exports have a top-level `SemanticSystem`. Separate invocations can have different generated node IDs and validation timestamps.

Use `--ast-output` to preserve an existing AST on failure. Shell redirection with `>` truncates the destination before the parser starts.

### Validate step postconditions

GASD 1.2 semantic validation resolves names, fields, and call signatures in step postconditions and in machine-readable `IF` and `ENSURE` guards. Validated ASTs include the operator and typed operands in `conditionNodes`. Calls in `RETURN` and `APPLY` are checked against their declarations. A resolved call includes its qualified callee, ordered arguments, and return type in `targetExpression`. A null guard refines an `Optional<T>` to `T` on paths where the value is present.

Ordinary validation and validated AST export enforce GASD 1.2 conformance by default. Both reject quoted step postconditions, `EXECUTE`, free-form actions, nonstandard `MATCH` syntax, and inline parameter annotations. Use a comparison or an `IS` type check in a step postcondition and declare optional parameters with `Optional<T>`. Quoted `CONTRACT CASE` outcomes are valid. The `--strict` option has been removed. Use `--no-validate` for syntax-only inspection.

### Validate step-result return types

Every reachable normal path through a GASD 1.2 flow with a value-bearing output must return a compatible value. `THROW` ends an exceptional path, and a `Void` flow can reach its end. A numbered `DEPENDS_ON STEP n` reference must identify exactly one authored step in the same flow. Validation errors block publication of the combined AST.

Ordinary semantic validation checks that `RETURN result_of(step N)` refers to an earlier producer available on that execution path and that its type agrees with the flow's declared output. GASD 1.2 requires type evidence for concrete parts of that output. A declared call, `CREATE` declaration, or `POSTCONDITION: result IS T` can supply the type. A missing or incompatible type blocks a validated AST export.

An `ENSURE` guard has no result. Returning its result produces `StepHasNoResult` at the `RETURN` and blocks validated AST export, even when the flow declares `Any` or the guard has a type assertion.

In GASD 1.2, `RETURN result` resolves to the available producer on its execution path unless a local name or parameter named `result` is declared. The parser checks return values against the flow output and exports the typed expression, including literals, bound parameters, members, calls, and null. A missing operand or an unbound return name blocks validated AST export.

### Validate an executable

In a GASD 1.2 document, add `ENTRYPOINT: greet` after `CONTEXT` and `TARGET` to select the top-level `FLOW greet` in that file. Combined semantic AST exports with `--ast-combine`, `--json`, or `--ast-output` allow at most one declaration across all inputs and transitive imports, regardless of namespace. [Hello World example](Specs/examples/gasd-1.2/hello_world_entrypoint.gasd)

```bash
gasd_parser --ast-output executable.json app.gasd helpers.gasd
```

With a declaration, the validated executable AST includes a root `entrypoint` with `document_path` and `flow_name`. The declaring record in `compilationUnit.fileNodes` has the same selection, and the source inventory records the directive's location. Downstream generators can use the declaring file's target and the resolved flow to emit startup code.

Conflicting declarations produce an `ENTRYPOINT-DUPLICATE` error at each location and block the export. An existing file selected by `--ast-output` is preserved.

Validation-only runs check `ENTRYPOINT` per document. Use `--no-validate` for syntax-only exports.

### AST provenance

Each validated semantic AST includes `provenance.sources`, a sorted list of the logical paths and SHA-512 digests of the exact source bytes used. The JSON report's `semantic_validate` object contains `semantic_ast_bytes_sha512` for the complete exported artifact, `semantic_ast_content_sha512` for the canonical semantic model, and `semantic_ast_content_version` for the applicable [content fingerprint rules](Requirements/ver-2.x/ver-2.1/AST-Provenance-Requirements.md#semantic-content-fingerprint-version-1).

Validated exports carry those fingerprint fields in the AST's `semantic_validate` marker for both stdout and file output. Verify the embedded byte digest by replacing its value with 128 ASCII zeros before hashing the AST bytes. Verify the report's byte digest by hashing the delivered bytes as-is. [AST provenance requirements](Requirements/ver-2.x/ver-2.1/AST-Provenance-Requirements.md#provenance-parity-across-ast-output-destinations)

### CPC AST export

Every validated semantic export resolves the entry sources and their imports and verifies the AST against occurrences captured before semantic conversion. A failed reconciliation reports the affected source occurrence and blocks publication. Use the standard `--json --ast-output` command above to capture both files. The report's root `semantic_ast_sha512` is the lowercase SHA-512 digest of the exact delivered AST bytes, including all whitespace. With `--ast-output` alone, the human-readable report includes the same digest under `semantic_ast_sha512`. `--no-validate` produces a syntax-only export without the verified inventory or digest. [CPC AST requirements](Requirements/ver-2.x/ver-2.1/GASD_Parser_AST_Requirements.md)

With validation enabled, any of `--json`, `--ast-output` or `--ast-combine` requests a semantic export. The parser reports every warning as an error, including legacy lint warnings. Both report formats preserve diagnostic codes and source ranges. An error causes exit code 1, an empty AST stdout stream and no publication digest. The JSON report shows `FAILED`. Informational diagnostics retain `INFO` severity.

For a `ProseGuard` error, replace the quoted `IF` or `ENSURE` guard with a Boolean expression. For `MissingObservationType`, give the observed value a concrete type. For example, `POSTCONDITION: result IS Receipt` can establish a declared record's field types. A check for `result != null` establishes presence alone. Quoted `CONTRACT CASE` outcomes remain valid.

The AST identifies inventory revision 1 in `source_inventory_version`. Each `source_inventory` record has a `kind`, logical source `path`, one-based `line`, zero-based Unicode-character `column`, qualified `owner`, stable `identity`, and RFC 6901 JSON `pointer` to the semantic construct. The location identifies the first authored token. Annotation records also have an `alias` containing the source `AS` value or `null`. The identity encodes a compact JSON array of kind, path, line, column, and owner, with the alias appended for annotations.

### Verifying an observed call

Pass a contract from the AST export to `gasd_parser.semantic.ContractVerifier`. Call `select_eligible_cases(contract, arguments)` with the raw arguments before argument validation or invocation, then call `verify_outcome(cases, arguments, observation)`. For recorded calls, `verify_call(contract, arguments, observation)` performs both checks.

Create a `CallObservation` with completion mode `normal`, `success`, `failure`, or `exception`. Use `success` and `failure` for the two `Result<T>` variants and `VOID` for the unit value. Quoted evidence is keyed by case name and zero-based postcondition index. The report status is `verified`, `unverified`, `violation`, or `verification_error`.

## Development

### Setup Environment

```bash
python3 -m venv .venv
source .venv/bin/activate
pip3 install -r requirements.txt
```

### Running Tests

The project maintains 100% traceability to user stories. Run the test suite:

```bash
python3 -m pytest Impl/tests -v
```

### Build Plan Traceability

The project follows a six-phase [build plan](Build/ver-2.2/build_plan.gasd).

1. **Design** maps requirements to GASD design files.
2. **Validation** defines the scenarios for acceptance, regression, and rejection.
3. **Testing** turns the scenarios into executable tests.
4. **Implementation** delivers the parser and validator changes.
5. **Quality gate** runs the full test suite and bundled examples.
6. **Packaging** builds and verifies the wheel and source distribution.

## License

MIT
