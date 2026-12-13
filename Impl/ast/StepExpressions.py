"""Preserve the syntax of operands used by semantic step validation."""

from ast import literal_eval
from dataclasses import dataclass
from typing import Optional, Tuple

from ..parser.ParseTreeAPI import parse_type_test
from ..parser.generated.grammar.GASDParser import GASDParser
from .ASTNodes import TypeExpression


COMPARISONS = frozenset({"==", "!=", "<", "<=", ">", ">="})


@dataclass(frozen=True)
class StepExpression:
    kind: str
    text: str
    line: int
    column: int
    sourceFile: str
    value: object = None
    operator: Optional[str] = None
    operands: Tuple["StepExpression", ...] = ()
    asserted_type: Optional[TypeExpression] = None
    receiver: Optional["StepExpression"] = None
    end_line: Optional[int] = None
    end_column: Optional[int] = None

    def walk(self):
        yield self
        for operand in self.operands:
            yield from operand.walk()
        if self.receiver is not None:
            yield from self.receiver.walk()


def expression_span(ctx, locate, *, stop=None):
    token = stop or ctx.stop
    lines = token.text.split("\n")
    end_column = len(lines[-1]) if len(lines) > 1 else token.column + len(lines[0])
    return {**locate(ctx), "end_line": token.line + len(lines) - 1, "end_column": end_column}


def read_postcondition(condition, locate, read_type, read_reference):
    return read_predicate(condition.expr(), locate, read_type, read_reference, location=expression_span(condition, locate))


def read_predicate(expression, locate, read_type, read_reference, *, location=None):
    location = location or expression_span(expression, locate)
    type_test = parse_type_test(expression)
    if type_test:
        subject, asserted = type_test
        lhs = read_expression(subject, locate, read_reference)
        return StepExpression(
            "Is", f"{lhs.text} IS {asserted.getText()}", **location,
            operator="IS", operands=(lhs,), asserted_type=read_type(asserted),
        )
    return read_expression(expression, locate, read_reference, location=location, read_type=read_type)


def read_expression(ctx, locate, read_reference, *, location=None, read_type=None):
    location = location or expression_span(ctx, locate)
    if isinstance(ctx, GASDParser.ParenExprContext):
        return read_expression(ctx.expr(), locate, read_reference, location=location, read_type=read_type)
    if isinstance(ctx, GASDParser.ValueExprContext):
        return _read_value(ctx.value(), locate, read_reference, location)
    if isinstance(ctx, (GASDParser.ArithmeticExprContext, GASDParser.ComparisonExprContext)):
        operator = ctx.getChild(1).getText()
        kind = "Comparison" if operator in COMPARISONS else "Arithmetic"
        if operator in COMPARISONS or operator in {"+", "-", "*", "/", "^"}:
            return StepExpression(kind, ctx.getText(), **location, operator=operator, operands=(
                read_expression(ctx.left, locate, read_reference),
                read_expression(ctx.right, locate, read_reference),
            ))
    if isinstance(ctx, GASDParser.LogicalExprContext):
        def read_operand(operand):
            if read_type is None:
                return read_expression(operand, locate, read_reference)
            return read_predicate(operand, locate, read_type, read_reference)

        return StepExpression("Logical", ctx.getText(), **location, operator=ctx.getChild(1).getText(), operands=(
            read_operand(ctx.left), read_operand(ctx.right),
        ))
    if isinstance(ctx, GASDParser.NotExprContext):
        operand = (read_predicate(ctx.expr(), locate, read_type, read_reference) if read_type is not None
                   else read_expression(ctx.expr(), locate, read_reference))
        return StepExpression("Logical", ctx.getText(), **location, operator="NOT", operands=(operand,))
    return StepExpression("Unsupported", ctx.getText(), **location)


def read_arguments(ctx, locate, read_reference):
    if ctx is None:
        return ()
    return tuple(
        read_expression(arg.expr(), locate, read_reference) if arg.expr() is not None
        else StepExpression("Unsupported", arg.getText(), **expression_span(arg, locate))
        for arg in ctx.call_arg()
    )


def _read_value(ctx, locate, read_reference, location):
    text = ctx.getText()
    if ctx.LPAREN() is not None:
        reference = read_reference(ctx.parser, ctx.start.tokenIndex, ctx.stop.tokenIndex + 1)
        if reference is not None:
            return StepExpression("StepReference", text, **location, value=reference.stepNumber)
        callee = ctx.value(0)
        arguments = read_arguments(ctx.call_args(), locate, read_reference)
        if callee.start.type == GASDParser.TRANSFORM_KW and len(arguments) == 2:
            operand, annotation = arguments
            if annotation.kind == "Annotation":
                return StepExpression("Transform", text, **location, value=annotation.value, operands=(operand,))
        receiver = callee.value(0) if callee.DOT() is not None else None
        return StepExpression(
            "Call", text, **location, value=callee.getText(),
            operands=arguments,
            receiver=_read_value(receiver, locate, read_reference, expression_span(receiver, locate)) if receiver else None,
        )
    if ctx.DOT() is not None:
        member = (ctx.soft_id() or ctx.INTEGER()).getText()
        base = ctx.value(0)
        return StepExpression(
            "Member", text, **location, value=member,
            operands=(_read_value(base, locate, read_reference, expression_span(base, locate)),),
        )
    primary = ctx.primary_expr()
    if primary is not None and primary.annotation() is not None:
        return StepExpression("Annotation", text, **location, value=text)
    value = primary.base_value() if primary is not None else None
    if value is not None:
        if value.list_literal() is not None:
            collection = value.list_literal()
            if not (collection.named_arg() or collection.ASTERISK()):
                return StepExpression("List", text, **location, operands=tuple(
                    _read_value(item, locate, read_reference, expression_span(item, locate))
                    for item in collection.value()
                ))
        if value.map_literal() is not None:
            entries = value.map_literal().map_entry()
            keys = []
            for entry in entries:
                if entry.STRING_LITERAL() is not None:
                    keys.append(literal_eval(entry.STRING_LITERAL().getText()))
                else:
                    keys.append(entry.soft_id().getText() if entry.soft_id() is not None else None)
            return StepExpression("Map", text, **location, value=tuple(keys), operands=tuple(
                read_expression(entry.expr(), locate, read_reference) for entry in entries
            ))
        if value.STRING_LITERAL() is not None:
            try:
                literal = literal_eval(text)
            except (SyntaxError, ValueError):
                literal = text[1:-1]
            return StepExpression("String", text, **location, value=literal)
        if value.INTEGER() is not None:
            return StepExpression("Integer", text, **location, value=int(text))
        if value.FLOAT_LITERAL() is not None:
            return StepExpression("Float", text, **location, value=float(text))
        if value.BOOLEAN_LITERAL() is not None:
            return StepExpression("Boolean", text, **location, value=text.lower() == "true")
        if value.soft_id() is not None:
            if text.lower() in {"null", "void"}:
                return StepExpression(text.title(), text, **location)
            return StepExpression("Reference", text, **location, value=text)
    return StepExpression("Unsupported", text, **location)
