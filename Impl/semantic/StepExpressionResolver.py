"""Resolve the operands of formal step predicates and typed calls."""

from copy import copy

from .ContractValidator import literal_type_value
from .FlowAnalyzer import describe_step_result_type, step_result_types_match
from .SemanticNodes import ResolvedExpression, SourceRange, StepReferenceNode, TypeContract
from .SymbolTable import BuiltinTypeRegistry, SemanticError, SymbolKind


_LITERALS = {"Boolean", "Float", "Integer", "Null", "String", "Void"}
_NUMERIC = {"Decimal", "Float", "Int", "Int32", "Integer"}
_SIZED = {"Bytes", "List", "Map", "String"}
_ORDERED = {"Date", "DateTime"}
_STDOUT = TypeContract("Record")
_STDOUT.recordFields = {"line_count": TypeContract("Integer"), "last_line": TypeContract("String")}


def member_path(expression):
    path = []
    while expression.kind == "Member":
        path.append(expression.value)
        expression = expression.operands[0]
    return expression, tuple(reversed(path))


def location(expression):
    return SourceRange(expression.sourceFile, expression.line, expression.column,
                       expression.line, expression.column + len(expression.text))


def _payload(contract):
    if contract.baseType == "Optional" and contract.args:
        return contract.args[0]
    if contract.isOptional:
        payload = copy(contract)
        payload.isOptional = False
        return payload
    return None


def _literal_value(expression):
    return expression.value if expression.kind in _LITERALS else None


class StepExpressionResolver:
    def __init__(self, pipeline, flow, numbered, result_type, visible_steps):
        self.pipeline = pipeline
        self.flow = flow
        self.numbered = numbered
        self.result_type = result_type
        self.visible_steps = visible_steps

    def asserted_type(self, syntax):
        # A bare generic type test checks the container kind.
        if syntax.baseType in BuiltinTypeRegistry.GENERIC_ARG_COUNTS and not syntax.genericArgs:
            return TypeContract(syntax.baseType)
        return self.pipeline._res_type_expr(
            syntax, syntax.sourceFile, assertion_location=location_from_type(syntax),
        )

    def _declared_type(self, contract):
        symbol = self.pipeline.symbol_table.resolve(contract.qualifiedName)
        return symbol.nodeLink if symbol is not None and symbol.kind == SymbolKind.Type else None

    def _matches(self, actual, expected, value=None):
        if step_result_types_match(actual, expected, allow_any=True):
            return True
        if expected.literalValue is not None:
            literal = literal_type_value(expected.literalValue)
            return value is not None and type(literal) is type(value) and literal == value
        declaration = self._declared_type(expected)
        values = expected.enumValues or (declaration.enumValues if declaration else ())
        if values and value is not None:
            return any(type(value) is type(item) and value == item
                       for item in map(literal_type_value, values))
        if actual.baseType in {"Int", "Int32", "Integer"} and expected.baseType in {"Int", "Int32", "Integer"}:
            return True
        payload = _payload(expected)
        return payload is not None and (actual.baseType == "Null" or self._matches(actual, payload, value))

    def _field(self, contract, name, syntax, checked):
        value_type = _payload(contract) or contract
        kind = value_type.baseType
        if kind == "Any":
            return value_type
        declaration = self._declared_type(value_type)
        if declaration is not None and name in declaration.fields:
            return declaration.fields[name].typeRef
        if name in getattr(value_type, "recordFields", {}):
            return value_type.recordFields[name]
        if (kind in _SIZED and name == "length") or (kind in {"List", "Map"} and name == "count"):
            return TypeContract("Integer")
        if kind == "List" and (name == "first" or name.isdigit()):
            return value_type.args[0] if value_type.args else TypeContract("Any")
        if kind == "Result":
            if name == "is_success":
                return TypeContract("Boolean")
            if name in {"value", "result"} and value_type.args:
                return value_type.args[0]
            if name == "error":
                return TypeContract("Any")
        if checked:
            raise SemanticError(
                f"POSTCONDITION member {name!r} is not declared on {describe_step_result_type(value_type)}.",
                location(syntax), code="UnresolvedPostconditionOperand",
            )
        return TypeContract("Any")

    def _call(self, syntax, bindings, step, checked):
        name = syntax.value
        root = name.split(".", 1)[0]
        signature = self.pipeline._resolve_callable(name, self.flow)
        receiver = None
        if signature is None and syntax.receiver is not None and (root in bindings or root == "result"
                                                                   or "(" in root):
            receiver = self.resolve(syntax.receiver, bindings, step, checked=checked)
            kind = receiver.type.baseType
            method = name.rsplit(".", 1)[-1]
            if kind == "List" and receiver.type.args and method in {"contains", "contains_all"}:
                parameter = receiver.type.args[0] if method == "contains" else receiver.type
                signature = f"List.{method}", [parameter], TypeContract("Boolean")
        if signature is None:
            if checked:
                raise SemanticError(f"Unresolved operation {name!r}.", location(syntax), code="UnresolvedOperation")
            callee, parameters, result = None, (), TypeContract("Any")
        else:
            callee, parameters, result = signature
        arguments = [self.resolve(argument, bindings, step, checked=checked) for argument in syntax.operands]
        if checked:
            if len(arguments) != len(parameters):
                raise SemanticError(
                    f"Operation {name!r} expects {len(parameters)} argument(s), received {len(arguments)}.",
                    location(syntax), code="OperationArgumentMismatch",
                )
            for index, (actual, expected) in enumerate(zip(arguments, parameters), 1):
                if not self._matches(actual.type, expected, _literal_value(actual)):
                    raise SemanticError(
                        f"Argument {index} to {name!r} has type {describe_step_result_type(actual.type)}, "
                        f"expected {describe_step_result_type(expected)}.",
                        location(syntax.operands[index - 1]), code="OperationArgumentMismatch",
                    )
        details = {"name": name, "arguments": [argument.to_dict() for argument in arguments]}
        if callee is not None:
            details["callee"] = callee
        if receiver is not None:
            details["receiver"] = receiver.to_dict()
        return result, syntax.text, details

    def _steps(self, syntax, step, checked):
        matches = self.numbered.get(syntax.value, ())
        if len(matches) == 1 and matches[0] is not step:
            producer = matches[0]
            if producer in self.visible_steps[step]:
                result = self.result_type(producer)
                if result is not None:
                    reference = StepReferenceNode(result, syntax.value, producer.id, [])
                    reference.details = {"sourceMap": location(syntax).to_dict()}
                    return reference
        if checked:
            raise SemanticError(
                f"POSTCONDITION result_of(step {syntax.value}) requires a unique preceding value-producing step.",
                location(syntax), code="UnresolvedPostconditionOperand",
            )
        return ResolvedExpression("Unsupported", TypeContract("Any"), syntax.text)

    def _operator(self, syntax, operands, checked):
        left, right = operands
        lhs, rhs = left.type, right.type
        names = {lhs.baseType, rhs.baseType}
        dynamic = "Any" in names
        numeric = names <= _NUMERIC
        operator = syntax.operator
        if syntax.kind == "Arithmetic":
            valid = (dynamic and names <= (_NUMERIC | {"Any"})) or numeric
            if dynamic:
                result = "Any"
            elif "Decimal" in names:
                result = "Decimal"
            elif "Float" in names or operator == "/":
                result = "Float"
            else:
                result = "Integer"
        else:
            result = "Boolean"
            if operator in {"==", "!="}:
                valid = (self._matches(lhs, rhs, _literal_value(left)) or self._matches(rhs, lhs, _literal_value(right))
                         or (operator == "!=" and numeric))
            else:
                valid = dynamic or numeric or (len(names) == 1 and names <= _ORDERED)
        if checked and not valid:
            raise SemanticError(
                f"POSTCONDITION compares {syntax.operands[0].text} ({describe_step_result_type(lhs)}) "
                f"with {syntax.operands[1].text} ({describe_step_result_type(rhs)}) using {operator}.",
                location(syntax), code="PostconditionTypeMismatch",
            )
        return TypeContract(result)

    def resolve(self, syntax, bindings, step, *, checked=True):
        kind = syntax.kind
        value = syntax.value
        details = {}
        if kind == "Reference":
            result = bindings.get(value)
            if result is None and value == "result":
                result = self.result_type(step)
            if result is None and value == "stdout":
                result = _STDOUT
            if result is None and checked:
                raise SemanticError(f"Unresolved POSTCONDITION name {value!r}.", location(syntax),
                                    code="UnresolvedPostconditionOperand")
            result = result or TypeContract("Any")
        elif kind == "StepReference":
            return self._steps(syntax, step, checked)
        elif kind == "Member":
            subject = self.resolve(syntax.operands[0], bindings, step, checked=checked)
            result = self._field(subject.type, value, syntax, checked)
            details["receiver"] = subject.to_dict()
        elif kind == "Call":
            result, value, details = self._call(syntax, bindings, step, checked)
        elif kind in {"Comparison", "Arithmetic", "Is"}:
            operands = [self.resolve(operand, bindings, step, checked=checked) for operand in syntax.operands]
            details.update(operator=syntax.operator, left=operands[0].to_dict())
            if kind == "Is":
                asserted = self.asserted_type(syntax.asserted_type)
                actual = operands[0].type
                same_kind = actual.qualifiedName == asserted.qualifiedName and not asserted.args
                if (checked and not same_kind and not self._matches(actual, asserted, _literal_value(operands[0]))
                        and not self._matches(asserted, actual)):
                    raise SemanticError(
                        f"POSTCONDITION {syntax.text} tests {describe_step_result_type(actual)} "
                        f"against incompatible type {describe_step_result_type(asserted)}.",
                        location(syntax), code="PostconditionTypeMismatch",
                    )
                result = TypeContract("Boolean")
                details["assertedType"] = asserted.to_dict()
            else:
                result = self._operator(syntax, operands, checked)
                details["right"] = operands[1].to_dict()
        elif kind in _LITERALS:
            result = TypeContract(kind)
        else:
            if checked:
                raise SemanticError(f"Unsupported POSTCONDITION operand {syntax.text!r}.", location(syntax),
                                    code="UnresolvedPostconditionOperand")
            value, result = syntax.text, TypeContract("Any")
        details["sourceMap"] = location(syntax).to_dict()
        return ResolvedExpression(kind, result, value, details=details)


def location_from_type(syntax):
    return SourceRange(syntax.sourceFile, syntax.line, syntax.column, syntax.line, syntax.column)
