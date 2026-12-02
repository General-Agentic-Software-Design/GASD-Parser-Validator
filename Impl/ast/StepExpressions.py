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

    def walk(self):
        yield self
        for operand in self.operands:
            yield from operand.walk()
        if self.receiver is not None:
            yield from self.receiver.walk()


def read_postcondition(condition, locate, read_type, read_reference):
    expression = condition.expr()
    type_test = parse_type_test(expression)
    if type_test:
        subject, asserted = type_test
        lhs = read_expression(subject, locate, read_reference)
        return StepExpression(
            "Is", f"{lhs.text} IS {asserted.getText()}", **locate(condition),
            operator="IS", operands=(lhs,), asserted_type=read_type(asserted),
        )
    return read_expression(expression, locate, read_reference, location=locate(condition))


def read_expression(ctx, locate, read_reference, *, location=None):
    location = location or locate(ctx)
    if isinstance(ctx, GASDParser.ParenExprContext):
        return read_expression(ctx.expr(), locate, read_reference, location=location)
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
    return StepExpression("Unsupported", ctx.getText(), **location)


def read_arguments(ctx, locate, read_reference):
    if ctx is None:
        return ()
    return tuple(
        read_expression(arg.expr(), locate, read_reference) if arg.expr() is not None
        else StepExpression("Unsupported", arg.getText(), **locate(arg))
        for arg in ctx.call_arg()
    )


def _read_value(ctx, locate, read_reference, location):
    text = ctx.getText()
    if ctx.LPAREN() is not None:
        reference = read_reference(ctx.parser, ctx.start.tokenIndex, ctx.stop.tokenIndex + 1)
        if reference is not None:
            return StepExpression("StepReference", text, **location, value=reference.stepNumber)
        callee = ctx.value(0)
        receiver = callee.value(0) if callee.DOT() is not None else None
        return StepExpression(
            "Call", text, **location, value=callee.getText(),
            operands=read_arguments(ctx.call_args(), locate, read_reference),
            receiver=_read_value(receiver, locate, read_reference, locate(receiver)) if receiver else None,
        )
    if ctx.DOT() is not None:
        member = (ctx.soft_id() or ctx.INTEGER()).getText()
        base = ctx.value(0)
        return StepExpression(
            "Member", text, **location, value=member,
            operands=(_read_value(base, locate, read_reference, locate(base)),),
        )
    primary = ctx.primary_expr()
    value = primary.base_value() if primary is not None else None
    if value is not None:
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
            if text in {"null", "void"}:
                return StepExpression(text.title(), text, **location)
            return StepExpression("Reference", text, **location, value=text)
    return StepExpression("Unsupported", text, **location)
