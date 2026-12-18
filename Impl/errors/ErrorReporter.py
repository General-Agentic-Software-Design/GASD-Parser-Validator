import json
from dataclasses import dataclass, replace
from typing import List, Optional
from antlr4.error.ErrorListener import ErrorListener
from ..validation.ValidationPipeline import SemanticError

@dataclass
class SyntaxErrorData:
    type: str = "SYNTAX"
    message: str = ""
    line: int = 0
    column: int = 0
    sourceFile: str = ""
    offendingToken: Optional[str] = None
    expectedTokens: Optional[List[str]] = None
    contextSnippet: Optional[str] = None

@dataclass
class IOErrorData:
    type: str = "IO"
    message: str = ""
    path: str = ""
    operation: str = "" # "READ" or "WRITE"

class ErrorReporter:
    """
    Central error reporter that collects syntax and semantic errors.
    """
    def __init__(self, source_file: str = "unknown"):
        self.source_file = source_file
        self.syntax_errors: List[SyntaxErrorData] = []
        self.semantic_errors: List[SemanticError] = []
        self.io_errors: List[IOErrorData] = []

    def add_syntax_error(self, error: SyntaxErrorData):
        self.syntax_errors.append(error)

    def add_semantic_error(self, error: SemanticError):
        self.semantic_errors.append(error)

    def add_io_error(self, error: IOErrorData):
        self.io_errors.append(error)

    def has_errors(self) -> bool:
        return self.get_error_count() > 0

    def get_error_count(self) -> int:
        return len(self.syntax_errors) + sum(e.severity in {"ERROR", "FATAL"} for e in self.semantic_errors) + len(self.io_errors)

    def get_warning_count(self) -> int:
        return sum(1 for e in self.semantic_errors if e.severity == "WARNING")

    def promote_warnings_to_errors(self) -> None:
        """Apply export severity to this report without changing the original diagnostics."""
        for index, diagnostic in enumerate(self.semantic_errors):
            if diagnostic.severity == "WARNING":
                self.semantic_errors[index] = replace(diagnostic, severity="ERROR")

    def get_info_count(self) -> int:
        return sum(1 for e in self.semantic_errors if e.severity == "INFO")

    def to_dict(self) -> dict:
        """Returns the report as a dictionary for further processing or serialization."""
        report = {
            "version": "1.0.0",
            "sourceFile": self.source_file,
            "success": not self.has_errors(),
            "errorCount": self.get_error_count(),
            "warningCount": self.get_warning_count(),
            "errors": []
        }

        for err in self.syntax_errors:
            report["errors"].append({
                "type": "SYNTAX",
                "severity": "ERROR",
                "message": err.message,
                "location": {
                    "line": err.line,
                    "column": err.column
                },
                "offendingToken": err.offendingToken
            })

        for err in self.semantic_errors:
            diagnostic = {
                "type": "SEMANTIC",
                "code": err.code,
                "severity": err.severity,
                "message": err.message,
                "location": {
                    "line": err.line,
                    "column": err.column,
                    "endLine": err.endLine,
                    "endColumn": err.endColumn
                },
                "context": err.context,
                "suggestions": err.suggestions
            }
            if err.category:
                diagnostic["category"] = err.category
            report["errors"].append(diagnostic)

        for err in self.io_errors:
            report["errors"].append({
                "type": "IO",
                "severity": "ERROR",
                "message": err.message,
                "path": err.path,
                "operation": err.operation
            })
        return report

    def to_json(self) -> str:
        """Machine-readable output format @trace #AC-PARSER-005-03"""
        return json.dumps(self.to_dict(), indent=2)

    def to_console(self) -> str:
        """Human-readable console output format @trace #AC-PARSER-005-01"""
        output = []
        for err in self.syntax_errors:
            output.append(f"error[SYNTAX]: {err.message}")
            output.append(f"  --> {self.source_file}:{err.line}:{err.column}")
            if err.offendingToken:
                output.append(f"  Token: '{err.offendingToken}'")
            output.append(" " * (err.column + 5) + "^")
            output.append("")

        for err in self.semantic_errors:
            if err.severity in {"ERROR", "FATAL"}:
                tag = "error"
            elif err.severity == "WARNING":
                tag = "warning"
            else:
                tag = "info"
            output.append(f"{tag}[{err.category or 'SEMANTIC'} {err.code}]: {err.message}")
            span = f"{self.source_file}:{err.line}:{err.column}"
            if err.endLine is not None and err.endColumn is not None and (err.endLine, err.endColumn) != (err.line, err.column):
                span += f"-{err.endLine}:{err.endColumn}"
            output.append(f"  --> {span}")
            if err.context:
                output.append(f"  Context: {err.context}")
            output.append("")

        for err in self.io_errors:
            output.append(f"error[IO]: {err.message}")
            output.append(f"  Path: {err.path}")
            output.append(f"  Operation: {err.operation}")
            output.append("")
            
        return "\n".join(output)

class GASDErrorListener(ErrorListener):
    """
    Custom ANTLR error listener that captures syntax errors
    and feeds them to the ErrorReporter.
    @trace #AT-PARSER-005-01
    """
    def __init__(self, reporter: ErrorReporter):
        super().__init__()
        self.reporter = reporter

    def syntaxError(self, recognizer, offendingSymbol, line, column, msg, e):
        token_text = offendingSymbol.text if offendingSymbol else None
        
        # Improvement for US-PARSER-012: Provide helpful guidance for misordered invariants @trace #AC-PARSER-012-03
        if token_text in ["GLOBAL", "LOCAL"] and "INVARIANT" in msg:
            msg += ". Hint: Must use 'INVARIANT <SCOPE>' pattern (e.g., INVARIANT GLOBAL:)."

        error = SyntaxErrorData(
            message=msg,
            line=line,
            column=column,
            sourceFile=self.reporter.source_file,
            offendingToken=token_text
        )
        self.reporter.add_syntax_error(error)
