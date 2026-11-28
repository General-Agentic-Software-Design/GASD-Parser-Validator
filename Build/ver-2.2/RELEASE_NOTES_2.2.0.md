# GASD Parser & Validator 2.2.0

GASD 1.2 documents can declare `ENTRYPOINT: flow_name` after `CONTEXT` and `TARGET`. Ordinary semantic validation checks that each declaration names exactly one top-level flow in its own document and rejects repeated declarations. The flow follows the usual validation rules for its signature and body. [GEP-8](../../GASDSpecs/GEPS/GEP-8%3A%20GASD%201.2%20-%20Target-Independent%20Executable%20Entry%20Point.md)

Use `--executable` to validate all inputs and their transitive imports as one executable. The combined design may have zero or one declaration regardless of namespace. Conflicts report the file and line of every declaration.

```sh
gasd_parser --executable --ast-combine --json app.gasd helpers.gasd > executable.json 2> parse-report.json
gasd_parser --executable --ast-combine --json --ast-output executable.json app.gasd helpers.gasd 2> parse-report.json
```

The validated executable AST exposes the selected flow as a root `entrypoint` with `document_path` and `flow_name`. Each declaring file also carries its own resolution, and the verified source inventory includes the directive's location. Downstream generators consume this data to implement the target's launch convention. Both export destinations report the SHA-512 digest of the delivered bytes.

Install on Python 3.9 or later. [Wheel](../Installation/dist/gasd_parser-2.2.0-py3-none-any.whl) · [Source distribution](../Installation/dist/gasd_parser-2.2.0.tar.gz) · [Installation guide](../Installation/README.md)
