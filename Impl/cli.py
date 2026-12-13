import argparse
import errno
import glob
import json
import os
import stat
import sys
import datetime
import tempfile

from .ast.ASTGenerator import ASTGenerator
from .ast.ASTExporter import ASTExporter
from .parser.ParseTreeAPI import ParseTreeAPI, SourceCapture
from .parser.CPCSources import CPCSources
from .validation.ValidationPipeline import SemanticError as ValidationSemanticError, ValidationPipeline
from .errors.ErrorReporter import ErrorReporter, IOErrorData
from .semantic.ASTProvenance import (
    BYTE_HASH_KEY,
    CONTENT_HASH_KEY,
    CONTENT_VERSION_KEY,
    report_fingerprints,
)
from .semantic.CPCInventory import CPCInventory, CPCReconciliationError
from .semantic.EntrypointResolver import EntrypointValidationError, resolve_entrypoints
from .semantic.SemanticASTExporter import SemanticASTExporter
from .semantic.VersionResolver import VersionResolver
try:
    from . import __version__, __build_time__
except ImportError:
    __version__ = "2.2.0"
    __build_time__ = "DEVELOPMENT-BUILD"


def _write_ast_file(destination, payload):
    destination = os.path.realpath(destination)
    try:
        mode = os.stat(destination).st_mode
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISREG(mode):
            raise OSError(errno.EINVAL, "AST destination must be a regular file", destination)
    directory = os.path.dirname(destination)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
            temporary = stream.name
            stream.write(payload)
        os.replace(temporary, destination)
        temporary = None
    finally:
        if temporary is not None:
            os.unlink(temporary)


def _report_entrypoint_errors(reporters, failure):
    for diagnostic in failure.diagnostics:
        location = diagnostic.location
        reporters[location.file].add_semantic_error(ValidationSemanticError(
            code=diagnostic.code, severity=diagnostic.level.value, message=diagnostic.message,
            line=location.startLine, column=location.startCol, sourceFile=location.file,
        ))


def main():
    # === Phase 1: Setup and Versioning ===
    parser = argparse.ArgumentParser(prog="gasd_parser", description="GASD-Parser: Validation for Agentic Software Design.")
    parser.add_argument("path", nargs='*', help="GASD file, directory, or quoted glob. Directories are searched recursively.")
    parser.add_argument("--json", action="store_true", help="Write AST JSON to stdout unless --ast-output is set, and report as JSON on stderr.")
    parser.add_argument("--ast-sem", action="store_true", default=True,
                        help="Validate semantics and enforce GASD 1.2 conformance by default.")
    parser.add_argument("--ast-combine", action="store_true", help="Combine multiple files into a single SemanticSystem.")
    parser.add_argument("--ast-output", help="Write AST JSON exclusively to this file.")
    parser.add_argument("--gasd-ver", help="Force specific GASD version (1.1 or 1.2).")
    parser.add_argument("--no-validate", action="store_true", help="Parse syntax only and produce a syntactic AST if requested.")
    parser.add_argument("-v", "--version", action="version", version="gasd_parser " + __version__ + " (built: "+__build_time__+")")
    
    # Check for removed options (Tombstone)
    if "--ast" in sys.argv:
        print("Error: Unknown argument '--ast'. Feature removed in GASD 2.0 (unknown argument). Use '--ast-sem' for semantic AST validation.", file=sys.stderr)
        sys.exit(1)

    args = parser.parse_args()
    has_ast_output = args.ast_output is not None
    export_requested = args.json or has_ast_output or args.ast_combine
    semantic_validation_requested = args.ast_sem and not args.no_validate
    semantic_export_requested = semantic_validation_requested and export_requested

    if not args.path and sys.stdin.isatty():
        stream = sys.stderr if args.json or has_ast_output else sys.stdout
        print(f"GASD-Parser Version: {__version__} (Build: {__build_time__})\n", file=stream)
        parser.print_help(file=stream)
        return

    target_files = []
    use_stdin = False
    for p in args.path:
        if p == "-":
            use_stdin = True
            continue
        if os.path.isfile(p):
            target_files.append(os.path.abspath(p))
            continue

        if os.path.isdir(p):
            matches = [p]
        else:
            matches = glob.glob(p) if glob.has_magic(p) else []
        for match in matches:
            if os.path.isdir(match):
                for root, _, files in os.walk(match):
                    for name in files:
                        if name.endswith(".gasd"):
                            target_files.append(os.path.abspath(os.path.join(root, name)))
            elif match.endswith(".gasd") and os.path.isfile(match):
                target_files.append(os.path.abspath(match))
        if matches:
            continue

        if semantic_export_requested:
            target_files.append(os.path.abspath(p))
        else:
            print(f"Error: Path not found {p}", file=sys.stderr)
            sys.exit(1)

    if not args.path and not sys.stdin.isatty():
        use_stdin = True

    if not target_files and not use_stdin:
        print("Error: No .gasd files found to validate.", file=sys.stderr)
        sys.exit(1)

    # === Phase 2: Syntactic Validation and Local Analysis ===
    parser_api = ParseTreeAPI(gasd_version=args.gasd_ver)
    semantic_sources = CPCSources() if semantic_validation_requested else None
    source_paths = {}
    source_digests = {}
    exporter = SemanticASTExporter(source_paths)
    cwd = os.getcwd()
    reporters = {}
    parsed_asts = {}
    valid_asts = []
    collected_asts = []
    processed_files = set()
    entry_paths = {}
    for path in sorted(target_files):
        key = os.path.realpath(path) if semantic_validation_requested else path
        entry_paths.setdefault(key, path)
    queue = sorted(entry_paths)
    if use_stdin:
        queue.append("stdin")

    while queue:
        file_path = queue.pop(0)
        if file_path in processed_files: continue
        processed_files.add(file_path)

        report_path = file_path if semantic_export_requested else entry_paths.get(file_path, file_path)
        try:
            if semantic_export_requested:
                logical_path = exporter._do_relativize(file_path, cwd)
                if not logical_path or os.path.isabs(logical_path):
                    raise ValueError("Could not establish a logical source path")
                source_paths[file_path] = logical_path

            if file_path == "stdin":
                encoding = sys.stdin.encoding or "utf-8"
                errors = sys.stdin.errors or "strict"
                buffer = getattr(sys.stdin, "buffer", None)
                data = buffer.read() if buffer is not None else sys.stdin.read().encode(encoding, errors)
                capture = SourceCapture(data)
                tree, reporter = parser_api.parse_capture(capture, report_path, encoding=encoding, errors=errors)
            else:
                capture = parser_api.read_capture(file_path)
                tree, reporter = parser_api.parse_capture(capture, report_path)
        except Exception as e:
            if semantic_export_requested and file_path not in source_paths:
                try:
                    source_paths[file_path] = os.path.relpath(file_path, cwd).replace("\\", "/")
                except ValueError:
                    source_paths[file_path] = os.path.basename(file_path)
            reporter = ErrorReporter(report_path)
            reporter.add_io_error(IOErrorData(message=str(e), path=report_path, operation="READ"))

        reporters[file_path] = reporter

        if reporter.get_error_count() > 0:
            continue

        # AST Generation
        generator = ASTGenerator(source_file=file_path, cpc=semantic_validation_requested)
        ast = generator.visit(tree)
        if semantic_validation_requested:
            parsed_asts[file_path] = ast

        # Semantic Validation (syntactic/local)
        if not args.no_validate:
            pipeline = ValidationPipeline()
            do_full_sem = args.ast_sem
            skip = ["ReferenceResolutionPass"] if do_full_sem else []
            semantic_errors = pipeline.validate(ast, skip_passes=skip)
            for err in semantic_errors:
                reporter.add_semantic_error(err)

        if not reporter.has_errors() and semantic_export_requested:
            previous = source_digests.setdefault(logical_path, capture.sha512)
            if previous != capture.sha512:
                reporter.add_io_error(IOErrorData(
                    message="Conflicting captured bytes for the same logical source path",
                    path=file_path, operation="READ",
                ))

        if semantic_sources is not None and (semantic_export_requested or not reporter.has_errors()):
            queue.extend(path for path in semantic_sources.discover(ast) if path not in processed_files)

        if not reporter.has_errors():
            valid_asts.append((file_path, ast))
            if args.ast_sem:
                 collected_asts.append(ast)
            
            # Recursive Discovery of Imports
            if semantic_sources is not None:
                continue
            for d in ast.directives:
                if d.directiveType == "IMPORT" and d.values:
                    val_clean = d.values[0].strip('"\'\' ')
                    if val_clean.endswith(".gasd"):
                        abs_import = os.path.abspath(os.path.join(os.path.dirname(file_path), val_clean))
                        if abs_import not in processed_files and os.path.exists(abs_import):
                            queue.append(abs_import)
    
    target_files = sorted(processed_files)
    if semantic_sources is not None:
        semantic_sources.resolve(valid_asts, reporters, require_captured=semantic_export_requested)

    entrypoint_failure = False
    if semantic_validation_requested and len(parsed_asts) != len(valid_asts):
        # Local validation can exclude a parsed file (for example, one with an
        # ambiguous FLOW name). Its authored declarations still count.
        try:
            resolve_entrypoints(parsed_asts, executable=semantic_export_requested)
        except EntrypointValidationError as exc:
            _report_entrypoint_errors(reporters, exc)
            entrypoint_failure = True

    # === Phase 4: Semantic AST Generation (Cross-File) ===
    semantic_system = None
    sem_pipeline = None
    inventory = None
    if semantic_validation_requested and valid_asts and not entrypoint_failure:
        from .semantic.SemanticPipeline import SemanticPipeline
        from .semantic.SymbolTable import SemanticError

        asts = [ast for _, ast in valid_asts]
        inventory_error = None
        # Capture expected occurrences before semantic conversion mutates the model.
        if semantic_export_requested and not any(reporter.has_errors() for reporter in reporters.values()):
            try:
                inventory = CPCInventory(asts, source_paths, source_digests, executable=True, global_version=args.gasd_ver)
            except CPCReconciliationError as exc:
                inventory_error = exc

        sem_pipeline = SemanticPipeline(validate_built_in_types=True, cpc=True, strict_language=True)
        try:
            semantic_system = sem_pipeline.run(asts, global_version=args.gasd_ver, executable=semantic_export_requested)
            sem_rep = sem_pipeline.get_reporter()
            for sem_err in sorted(sem_rep.errors, key=lambda err: (
                err.location.file, err.location.startLine, err.location.startCol, err.code, err.message,
            )):
                file_key = sem_err.location.file if sem_err.location and sem_err.location.file else "unknown"
                target_rep = reporters.get(file_key)
                if not target_rep and len(reporters) == 1:
                    target_rep = list(reporters.values())[0]
                elif not target_rep:
                    for rep in reporters.values():
                        target_rep = rep
                        break
                if target_rep:
                    target_rep.add_semantic_error(ValidationSemanticError(
                        code=sem_err.code, severity=sem_err.level.value, message=sem_err.message,
                        line=sem_err.location.startLine, column=sem_err.location.startCol,
                        endLine=sem_err.location.endLine, endColumn=sem_err.location.endCol,
                        sourceFile=file_key, category=sem_err.category,
                        context=" | ".join(sem_err.context_path) or None,
                    ))
        except EntrypointValidationError as exc:
            _report_entrypoint_errors(reporters, exc)
        except SemanticError as exc:
            location = exc.location
            key = location.file if location and location.file in reporters else next(iter(reporters))
            reporters[key].add_semantic_error(ValidationSemanticError(
                code=exc.code, severity="ERROR", message=str(exc),
                line=location.startLine if location else 1,
                column=location.startCol if location else 1,
                endLine=location.endLine if location else None,
                endColumn=location.endCol if location else None,
                sourceFile=key,
            ))

        if inventory_error and not any(reporter.has_errors() for reporter in reporters.values()):
            occurrence = inventory_error.occurrence
            key = next(path for path in target_files if source_paths.get(path) == occurrence.path)
            reporters[key].add_semantic_error(ValidationSemanticError(
                code="CPC-RECONCILIATION", severity="ERROR", message=str(inventory_error),
                line=occurrence.line, column=occurrence.column, sourceFile=key,
            ))

    # === Phase 5: Result Reporting ===
    semantic_incomplete = semantic_validation_requested and semantic_system is None
    failure_count = 0
    incomplete_count = 0
    success_count = 0
    warning_total = 0
    all_reports = []

    for file_path in target_files:
        reporter = reporters[file_path]
        # Wait for local and cross-file checks so warnings cannot exclude a source from analysis.
        if semantic_export_requested:
            reporter.promote_warnings_to_errors()
        abs_file_path = os.path.abspath(file_path)
        file_ver = sem_pipeline.file_versions.get(abs_file_path, sem_pipeline.file_versions.get(file_path, args.gasd_ver)) if sem_pipeline else args.gasd_ver
        
        has_errors = reporter.has_errors()
        warning_count = reporter.get_warning_count()
        has_diagnostics = has_errors or warning_count or reporter.get_info_count()
        is_failure = has_errors or (file_ver == "1.2" and warning_count > 0)
        is_incomplete = semantic_incomplete and not is_failure
        
        if is_failure:
            failure_count += 1
        elif is_incomplete:
            incomplete_count += 1
        else:
            success_count += 1
        
        warning_total += warning_count

        if args.json:
            file_report = reporter.to_dict()
            if is_failure:
                file_report["success"] = False
            if is_incomplete:
                file_report.update(success=False, validationStatus="INCOMPLETE")
            all_reports.append(file_report)
        elif is_incomplete or has_diagnostics:
            if is_failure:
                print(f"ERROR: {reporter.source_file} failed validation", file=sys.stderr)
            elif is_incomplete:
                print(f"INCOMPLETE: {reporter.source_file} semantic validation did not complete", file=sys.stderr)
            elif warning_count:
                print(f"OK Passed (with warnings): {reporter.source_file}", file=sys.stderr)
            else:
                print(f"OK Passed: {reporter.source_file}", file=sys.stderr)
            if has_diagnostics:
                print(reporter.to_console(), file=sys.stderr)
        elif not has_ast_output:
            print(f"OK Passed: {reporter.source_file}", file=sys.stderr)

    # === Phase 4.5: Validation Marker Construction ===
    marker = None
    if args.ast_sem:
        # Successful semantic exports carry a marker for every supported GASD version.
        is_v12 = (args.gasd_ver == "1.2")
        if not args.gasd_ver:
             if sem_pipeline and any(v == "1.2" for v in sem_pipeline.file_versions.values()):
                 is_v12 = True
             else:
                 is_v12 = False
        
        if is_v12 or semantic_export_requested:
            status = "PASSED"
            if args.no_validate:
                status = "NOT_PERFORMED"
            elif failure_count or incomplete_count:
                status = "FAILED"
            
            gasd_file_version = VersionResolver.resolve_metadata_version(
                [ast for _, ast in valid_asts],
                cli_version=args.gasd_ver
            )
            
            marker = {
                "status": status,
                "parser_version": __version__,
                "build_time": __build_time__,
                "validation_time": datetime.datetime.utcnow().isoformat() + "Z",
                "gasd_file_version": gasd_file_version
            }

    # === AST Export ===
    output_error = None
    export_fingerprints = None
    if export_requested and not (failure_count or incomplete_count):
        ast_json = None
        content_fields = None
        try:
            if semantic_system is not None:
                ast_json = exporter.to_json(semantic_system, marker=marker, sources=source_digests, inventory=inventory)
                artifact = json.loads(ast_json)
                inventory.check_serialized(artifact, ast_json, marker)
                ast_marker = artifact["semantic_validate"]
                content_fields = {
                    CONTENT_HASH_KEY: ast_marker[CONTENT_HASH_KEY],
                    CONTENT_VERSION_KEY: ast_marker[CONTENT_VERSION_KEY],
                }
            elif collected_asts and args.no_validate:
                ast = collected_asts if args.ast_combine or len(collected_asts) > 1 else collected_asts[0]
                ast_json = ASTExporter().to_json(ast)

            if ast_json is not None:
                ast_bytes = ast_json.encode("utf-8")
                if has_ast_output:
                    if semantic_export_requested:
                        _write_ast_file(args.ast_output, ast_bytes)
                    else:
                        with open(args.ast_output, "wb") as out_f:
                            out_f.write(ast_bytes)
                    if not args.json:
                        print(f"Exported combined AST to {args.ast_output}", file=sys.stderr)
                else:
                    stdout_buffer = getattr(sys.stdout, "buffer", None)
                    if stdout_buffer is None:
                        sys.stdout.write(ast_json)
                        sys.stdout.flush()
                    else:
                        stdout_buffer.write(ast_bytes)
                        stdout_buffer.flush()
                if content_fields is not None:
                    export_fingerprints = report_fingerprints(ast_bytes, content_fields)
        except CPCReconciliationError as exc:
            occurrence = exc.occurrence
            key = next(path for path in target_files if source_paths.get(path) == occurrence.path)
            reporter = reporters[key]
            reporter.add_semantic_error(ValidationSemanticError(
                code="CPC-RECONCILIATION", severity="ERROR", message=str(exc),
                line=occurrence.line, column=occurrence.column, sourceFile=key,
            ))
            if args.json:
                all_reports[target_files.index(key)] = reporter.to_dict()
            else:
                print(reporter.to_console(), file=sys.stderr)
            failure_count += 1
            success_count -= 1
            marker["status"] = "FAILED"
        except (OSError, ValueError) as exc:
            output_error = getattr(exc, "strerror", None) or str(exc) or type(exc).__name__
            if semantic_export_requested:
                marker["status"] = "FAILED"

    if args.json:
        report = {
            "success": not (failure_count or incomplete_count or output_error),
            "successCount": success_count,
            "failureCount": failure_count,
            "reports": all_reports,
        }
        if incomplete_count:
            report["incompleteCount"] = incomplete_count
        if export_fingerprints is not None:
            report["semantic_validate"] = {**(marker or {}), **export_fingerprints}
            report["semantic_ast_sha512"] = export_fingerprints[BYTE_HASH_KEY]
        elif marker:
            report["semantic_validate"] = marker
        if output_error:
            report["outputError"] = {
                "path": args.ast_output or None,
                "message": f"Could not write AST: {output_error}",
            }
        report = exporter.relativize_dict(report, cwd)
        print(json.dumps(report, indent=2), file=sys.stderr)
    else:
        if export_fingerprints is not None:
            print(f"semantic_ast_sha512: {export_fingerprints[BYTE_HASH_KEY]}", file=sys.stderr)
        if output_error:
            print(f"Error: Could not write AST to {args.ast_output!r}: {output_error}", file=sys.stderr)
        print("\n--- Summary ---", file=sys.stderr)
        file_count_label = "Files Processed" if incomplete_count else "Files Validated"
        print(f"{file_count_label}: {len(target_files)}", file=sys.stderr)
        print(f"Pass:            {success_count}", file=sys.stderr)
        print(f"Failed:          {failure_count}", file=sys.stderr)
        if incomplete_count:
            print(f"Incomplete:      {incomplete_count}", file=sys.stderr)
        print(f"Warnings:        {warning_total}", file=sys.stderr)

    sys.exit(1 if failure_count or incomplete_count or output_error else 0)

if __name__ == "__main__":
    main()
