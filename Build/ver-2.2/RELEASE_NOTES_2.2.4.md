# GASD Parser & Validator 2.2.4

Directory validation reports `INCOMPLETE` for files awaiting semantic checks when the shared pass stops early. File diagnostics remain attached to their sources. In JSON reports, incomplete files have `success` set to `false` and `validationStatus` set to `INCOMPLETE`. The report includes `incompleteCount` when any file has that status. The command exits with status `1` and withholds the semantic AST. [BUG-9](../../Bug-Report/BUG-9%3A%20Design%20Directory%20Validation%20Masks%20Lint%20Failures.md)

All 51 files under `Design/` pass semantic validation. The specs use valid trace identifiers, GASD 1.2 annotation aliases, and explicit outcomes for required `ACHIEVE` postconditions. The directory still reports the existing GASD 1.1 warnings at their original severity.

```sh
gasd_parser --ast-sem ./Design
gasd_parser --json --ast-output ast.json design.gasd 2> parse-report.json
```

Install on Python 3.9 or later. [Wheel](../Installation/dist/gasd_parser-2.2.4-py3-none-any.whl) · [Source distribution](../Installation/dist/gasd_parser-2.2.4.tar.gz) · [Installation guide](../Installation/README.md)
