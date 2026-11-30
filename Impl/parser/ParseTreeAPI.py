from copy import copy
from dataclasses import dataclass, field
from hashlib import sha512
from io import BytesIO, TextIOWrapper
from pathlib import Path

from antlr4 import CommonTokenStream, InputStream, ParseTreeWalker, Token
from antlr4.ListTokenSource import ListTokenSource
from .GASDIndentationLexer import GASDIndentationLexer
from .generated.grammar.GASDParser import GASDParser
from .generated.grammar.GASDParserListener import GASDParserListener
from ..errors.ErrorReporter import ErrorReporter, GASDErrorListener
from ..semantic.VersionResolver import VersionResolver


@dataclass(frozen=True)
class SourceCapture:
    data: bytes
    sha512: str = field(init=False)

    def __post_init__(self):
        object.__setattr__(self, "sha512", sha512(self.data).hexdigest())


def parse_type_test(expr):
    """Parse a complete IS predicate using the grammar's type expression rule."""
    while isinstance(expr, GASDParser.ParenExprContext):
        expr = expr.expr()
    tokens = expr.parser.getTokenStream().tokens[expr.start.tokenIndex:expr.stop.tokenIndex + 1]
    if not any(token.type == GASDParser.IS_KW for token in tokens):
        return None
    parser = GASDParser(CommonTokenStream(ListTokenSource([copy(token) for token in tokens])))
    parser.removeErrorListeners()
    predicate = parser.contract_predicate()
    if (predicate.IS_KW() is not None and parser.getNumberOfSyntaxErrors() == 0
            and parser.getCurrentToken().type == Token.EOF):
        return predicate
    return None


class _AchievePostconditionChecks(GASDParserListener):
    COMPARISONS = frozenset({
        GASDParser.EQ_OP, GASDParser.NE_OP, GASDParser.LANGLE,
        GASDParser.RANGLE, GASDParser.LE_OP, GASDParser.GE_OP,
    })

    def __init__(self, parser):
        self.parser = parser

    def enterPostcondition_stmt(self, ctx):
        step = ctx.parentCtx.parentCtx
        action = step.action()
        if action is None or action.start.type != GASDParser.ACHIEVE_KW:
            return

        for condition in ctx.postcondition_expr():
            if not self._is_predicate(condition.expr()):
                self.parser.notifyErrorListeners(
                    "GASD 1.2 ACHIEVE POSTCONDITION requires a comparison or an IS type check",
                    condition.start,
                )

    def _is_predicate(self, expr):
        while isinstance(expr, GASDParser.ParenExprContext):
            expr = expr.expr()
        if expr.start is expr.stop and expr.start.type == GASDParser.STRING_LITERAL:
            return True  # Preserve quoted outcome descriptions.
        if isinstance(expr, GASDParser.ComparisonExprContext):
            comparison = expr.comparison_op()
            if comparison and comparison.start.type in self.COMPARISONS:
                return True

        return parse_type_test(expr) is not None


class ParseTreeAPI:
    """
    Public API for parsing GASD source code.
    Follows Design/parse_tree_design.gasd
    """
    
    def __init__(self, *, gasd_version=None):
        self.reporter = None
        self.gasd_version = gasd_version

    def parse(self, source: str, source_file: str = "<string>"):
        """
        Parses a GASD source string and returns (tree, reporter).
        """
        self.reporter = ErrorReporter(source_file=source_file)
        error_listener = GASDErrorListener(self.reporter)

        stream = InputStream(source)
        lexer = GASDIndentationLexer(stream)
        lexer.removeErrorListeners()
        lexer.addErrorListener(error_listener)
        tokens = CommonTokenStream(lexer)
        tokens.fill()
        
        parser = GASDParser(tokens)
        parser.removeErrorListeners()
        parser.addErrorListener(error_listener)
        
        tree = parser.gasd_file()
        if not self.reporter.has_errors():
            has_context = has_target = False
            declared_version = None
            for section in tree.section():
                has_context |= section.context_dir() is not None
                has_target |= section.target_dir() is not None
                version = section.version_dir()
                if version:
                    value = version.version_number() or version.STRING_LITERAL()
                    declared_version = value.getText().strip('"\' ')
                if section.entrypoint_stmt() and not (has_context and has_target):
                    parser.notifyErrorListeners(
                        "ENTRYPOINT must follow CONTEXT and TARGET", section.start
                    )
            if VersionResolver.validation_version(declared_version or self.gasd_version or "1.1") == "1.2":
                ParseTreeWalker.DEFAULT.walk(_AchievePostconditionChecks(parser), tree)

        return tree, self.reporter

    def read_capture(self, file_path: str) -> SourceCapture:
        return SourceCapture(Path(file_path).read_bytes())

    def parse_capture(self, capture: SourceCapture, source_file: str, *, encoding=None, errors=None):
        with TextIOWrapper(BytesIO(capture.data), encoding=encoding, errors=errors) as source:
            return self.parse(source.read(), source_file=source_file)

    def parseFile(self, file_path: str):
        """Parse a GASD file from a single binary capture."""
        return self.parse_capture(self.read_capture(file_path), file_path)[0]

    def getErrors(self):
        return self.reporter.syntax_errors + self.reporter.semantic_errors if self.reporter else []

    def isValid(self) -> bool:
        return not self.reporter.has_errors() if self.reporter else True
