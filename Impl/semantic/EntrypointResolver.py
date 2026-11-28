"""Resolve authored startup selections before building namespace symbols."""

from typing import Mapping

from ..ast.ASTNodes import GASDFile
from .SemanticErrorReporter import ErrorLevel, StructuredSemanticError
from .SemanticNodes import ResolvedEntrypoint, SourceRange
from .SymbolTable import SemanticError
from .VersionResolver import VersionResolver


class EntrypointValidationError(SemanticError):
    def __init__(self, diagnostics):
        first = diagnostics[0]
        super().__init__(first.message, location=first.location)
        self.diagnostics = diagnostics


def resolve_entrypoints(documents: Mapping[str, GASDFile], *, executable: bool = False):
    """Resolve each declaration against the top-level flows of its source."""
    declarations = {
        path: [directive for directive in document.directives if directive.directiveType == "ENTRYPOINT"]
        for path, document in documents.items()
    }
    executable_conflict = executable and sum(map(len, declarations.values())) > 1
    diagnostics = []
    selections = {}
    for path, occurrences in declarations.items():
        if not occurrences:
            continue
        document = documents[path]
        if executable_conflict or len(occurrences) > 1:
            scope = "executable" if executable_conflict else "document"
            diagnostics.extend(
                _diagnostic(path, directive, "DUPLICATE",
                            f"Duplicate ENTRYPOINT {directive.values[0]!r} in the {scope}")
                for directive in occurrences
            )
            continue

        directive = occurrences[0]
        version = VersionResolver.resolve_declared_version(document)
        name = directive.values[0]
        if version is None or VersionResolver.validation_version(version) != "1.2":
            diagnostics.append(_diagnostic(path, directive, "VERSION", "ENTRYPOINT requires VERSION 1.2"))
            continue

        matches = sum(flow.name == name for flow in document.flows)
        if matches == 1:
            selections[path] = ResolvedEntrypoint(document_path=path, flow_name=name)
        elif matches:
            diagnostics.append(_diagnostic(
                path, directive, "AMBIGUOUS", f"ENTRYPOINT {name!r} matches multiple top-level FLOWs in this document"
            ))
        else:
            diagnostics.append(_diagnostic(
                path, directive, "UNRESOLVED", f"ENTRYPOINT {name!r} must name a top-level FLOW in this document"
            ))
    if diagnostics:
        raise EntrypointValidationError(diagnostics)
    return selections


def _diagnostic(path, directive, code, message):
    return StructuredSemanticError(
        f"ENTRYPOINT-{code}", message, ErrorLevel.ERROR,
        SourceRange(path, directive.line, directive.column, directive.endLine, directive.endColumn),
    )
