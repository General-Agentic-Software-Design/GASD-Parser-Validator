# GASD Parser & Validator 2.2.19

[BUG-22](../../Bug-Report/BUG-22-GASD-parser-downstream-proof-and-validation-drift.md) corrects a source reconciliation error for direct Boolean guards. An expression such as `ENSURE result_of(step 1)` points to its producer. The verifier now counts only numbered steps as producers and still rejects an altered reference.

The Design and Validation sources use typed record fields, resolved calls, explicit optional-value checks and consistent GASD 1.2 alias expectations. Both directories pass the existing default commands. From the project root, generate the tracked ASTs with the installed package.

```sh
python3 -m pip install Build/Installation/dist/gasd_parser-2.2.19-py3-none-any.whl
gasd_parser --version
cd _tmp
gasd_parser --ast-sem --ast-combine ../Design --ast-output ast.json
gasd_parser --ast-sem --ast-combine ../Validation --ast-output val_ast.json
```

The project tests compare saved source hashes with the current entries and imports. The proof integration tests use POX 1.2.14 and Lean 4.35.0 to extract and verify a separate POT and Lean file for each directory. They report missing tools separately. The parser has no new flags or proof-tool dependencies.

POX 1.2.14 adds support for structured record operations. Older POX versions may reject these exports. A verified pair confirms extraction coverage and consistency with the AST. Generated Lean proof obligations still require proof work.

## Verification

The full suite passed twice with 1,126 tests per run. The clean installation passed the CLI and module version checks, seven combinations of export options, exact-byte digest and occurrence checks, and GEP-7 contract verification. The default commands above and explicit GASD 1.2 runs produced matching semantic content and source inventories.

| Input | Sources verified | Errors | Warnings | Constructs covered | Obligations extracted | Pair verification |
|---|---:|---:|---:|---:|---:|---|
| Design | 58 | 0 | 0 | 3,101 / 3,101 | 3,494 | Passed |
| Validation | 135 entries + 11 imports | 0 | 0 | 4,611 / 4,611 | 5,157 | Passed |

The [wheel](../Installation/dist/gasd_parser-2.2.19-py3-none-any.whl), [source distribution](../Installation/dist/gasd_parser-2.2.19.tar.gz) and [proof archive](../Installation/dist/gasd_parser-2.2.19-proofs.zip) are in the installation directory. The archive contains the exact ASTs saved under `_tmp`, each matching POT and Lean file, and a manifest with SHA-512 digests. To recheck the extracted files, run these commands from the archive root.

```sh
pox --verify-pair Design/ast.json Design/pot.json Design/lean_pos.lean
pox --verify-pair Validation/val_ast.json Validation/pot.json Validation/lean_pos.lean
```

Source paths are relative to the parser repository’s `_tmp` directory. Run `python3 -m pytest -q Impl/tests/acceptance/test_design_directory_validation.py -k tracked_ast` from the repository root to compare the saved ASTs with the current files and imports.
