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


def refinement_key(expression):
    root, path = member_path(expression)
    if root.kind in {"Reference", "StepReference"}:
        return (root.kind, root.value, *path)
    return None


def location(expression):
    end_line = expression.end_line if expression.end_line is not None else expression.line
    end_column = expression.end_column if expression.end_column is not None else expression.column + len(expression.text)
    return SourceRange(expression.sourceFile, expression.line, expression.column,
                       end_line, end_column)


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

    def declared_type(self, contract):
        symbol = self.pipeline.symbol_table.resolve(contract.qualifiedName)
        return symbol.nodeLink if symbol is not None and symbol.kind == SymbolKind.Type else None

    def _matches(self, actual, expected, value=None):
        if step_result_types_match(actual, expected, allow_any=True):
            return True
        if expected.literalValue is not None:
            literal = literal_type_value(expected.literalValue)
            return value is not None and type(literal) is type(value) and literal == value
        declaration = self.declared_type(expected)
        values = expected.enumValues or (declaration.enumValues if declaration else ())
        if values and value is not None:
            return any(type(value) is type(item) and value == item
                       for item in map(literal_type_value, values))
        if actual.baseType in {"Int", "Int32", "Integer"} and expected.baseType in {"Int", "Int32", "Integer"}:
            return True
        payload = _payload(expected)
        return payload is not None and (actual.baseType == "Null" or self._matches(actual, payload, value))

    def require_type(self, expression, expected, syntax, purpose, code):
        items = getattr(expression, "items", ())
        if items and expression.kind == expected.baseType and expected.args:
            if expression.kind == "List":
                for item, operand in zip(items, syntax.operands):
                    self.require_type(item, expected.args[0], operand, purpose, code)
            elif expression.kind == "Map" and len(expected.args) == 2:
                for key, item, operand in zip(syntax.value, items, syntax.operands):
                    item_type = expected if key is None else expected.args[1]
                    self.require_type(item, item_type, operand, purpose, code)
        if not self._matches(expression.type, expected, _literal_value(expression)):
            raise SemanticError(
                f"{purpose} has type {describe_step_result_type(expression.type)}, "
                f"expected {describe_step_result_type(expected)}.", location(syntax), code=code,
            )

    @staticmethod
    def _operand_error(purpose):
        return {"RETURN": "UnresolvedReturnOperand", "guard": "UnresolvedPredicateReference"}.get(
            purpose, "UnresolvedPostconditionOperand",
        )

    @staticmethod
    def _type_error(purpose):
        return {"RETURN": "ReturnTypeMismatch", "guard": "GuardTypeMismatch"}.get(
            purpose, "PostconditionTypeMismatch",
        )

    def field_type(self, contract, name, syntax, checked, purpose):
        value_type = _payload(contract) or contract
        kind = value_type.baseType
        if kind == "Any":
            return value_type
        declaration = self.declared_type(value_type)
        if declaration is not None and name in declaration.fields:
            return declaration.fields[name].typeRef
        if name in getattr(value_type, "recordFields", {}):
            return value_type.recordFields[name]
        if (kind in _SIZED and name == "length") or (kind in {"List", "Map"} and name == "count"):
            return TypeContract("Integer")
        if kind == "Map" and len(value_type.args) == 2 and value_type.args[0].baseType in {"String", "Any"}:
            return value_type.args[1]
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
                f"Member {name!r} is not declared on {describe_step_result_type(value_type)}.",
                location(syntax), code=self._operand_error(purpose),
            )
        return TypeContract("Any")

    def _call(self, syntax, bindings, step, checked, purpose, strategy_only):
        name = syntax.value
        root = name.split(".", 1)[0]
        signature = self.pipeline._resolve_callable(name, self.flow, strategy_only=strategy_only)
        receiver = None
        if (signature is None and not strategy_only and syntax.receiver is not None
                and (root in bindings or root == "result" or "(" in root)):
            receiver = self.resolve(syntax.receiver, bindings, step, checked=checked, purpose=purpose)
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
        arguments = [self.resolve(argument, bindings, step, checked=checked, purpose=purpose)
                     for argument in syntax.operands]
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

    def _steps(self, syntax, step, bindings, checked, purpose):
        matches = self.numbered.get(syntax.value, ())
        if len(matches) == 1 and matches[0] is not step:
            producer = matches[0]
            if producer in self.visible_steps[step]:
                result = bindings.get(refinement_key(syntax)) or self.result_type(producer)
                if result is not None:
                    reference = StepReferenceNode(result, syntax.value, producer.id, [])
                    reference.details = {"sourceMap": location(syntax).to_dict()}
                    return reference
        if checked:
            raise SemanticError(
                f"result_of(step {syntax.value}) requires a unique preceding value-producing step on this path.",
                location(syntax), code=("UnresolvedStepReference" if purpose != "POSTCONDITION"
                                        else "UnresolvedPostconditionOperand"),
            )
        return ResolvedExpression("Unsupported", TypeContract("Any"), syntax.text)

    def _operator(self, syntax, operands, checked, purpose):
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
                f"{purpose} compares {syntax.operands[0].text} ({describe_step_result_type(lhs)}) "
                f"with {syntax.operands[1].text} ({describe_step_result_type(rhs)}) using {operator}.",
                location(syntax), code=self._type_error(purpose),
            )
        return TypeContract(result)

    def resolve(self, syntax, bindings, step, *, checked=True, purpose="POSTCONDITION", strategy_only=False):
        kind = syntax.kind
        value = syntax.value
        details = {}
        items = None
        if kind == "Reference":
            result = bindings.get(refinement_key(syntax)) or bindings.get(value)
            if purpose in {"PERSIST value", "PERSIST destination"}:
                symbol = self.pipeline._resolve_flow_symbol(value, self.flow)
                allowed = ({SymbolKind.Type} if purpose == "PERSIST value"
                           else {SymbolKind.Component, SymbolKind.Resource, SymbolKind.Type})
                if symbol and symbol.kind in allowed and not getattr(symbol, "_builtin", False):
                    declared = TypeContract(symbol.nodeLink.name, qualified_name=symbol.nodeLink.fqn)
                    if result is None or step_result_types_match(result, declared):
                        result = declared
                        details["symbolId"] = symbol.nodeLink.id
            if result is None and value == "result" and purpose == "POSTCONDITION":
                result = self.result_type(step)
            if result is None and value == "stdout":
                result = _STDOUT
            if result is None and checked:
                raise SemanticError(f"Unresolved {purpose} name {value!r}.", location(syntax),
                                    code=self._operand_error(purpose))
            result = result or TypeContract("Any")
        elif kind == "StepReference":
            return self._steps(syntax, step, bindings, checked, purpose)
        elif kind == "Member":
            symbol = (self.pipeline._resolve_flow_symbol(syntax.text, self.flow)
                      if purpose in {"PERSIST value", "PERSIST destination"}
                      and member_path(syntax)[0].value not in bindings else None)
            if symbol and symbol.kind in {SymbolKind.Type, SymbolKind.Component, SymbolKind.Resource}:
                result = TypeContract(symbol.nodeLink.name, qualified_name=symbol.nodeLink.fqn)
                details["symbolId"] = symbol.nodeLink.id
                details["receiver"] = self.resolve(syntax.operands[0], bindings, step, checked=False,
                                                   purpose=purpose).to_dict()
            else:
                subject = self.resolve(syntax.operands[0], bindings, step, checked=checked, purpose=purpose)
                result = bindings.get(refinement_key(syntax)) or self.field_type(subject.type, value, syntax, checked, purpose)
                details["receiver"] = subject.to_dict()
        elif kind == "Call":
            result, value, details = self._call(syntax, bindings, step, checked, purpose, strategy_only)
        elif kind == "Transform":
            operand = self.resolve(syntax.operands[0], bindings, step, checked=checked, purpose=purpose)
            details["operand"] = operand.to_dict()
            result = TypeContract("Any")
        elif kind in {"List", "Map"}:
            items = [self.resolve(operand, bindings, step, checked=checked, purpose=purpose)
                     for operand in syntax.operands]
            if kind == "List":
                details["items"] = [item.to_dict() for item in items]
                result = TypeContract("List", args=[self._common_type([item.type for item in items])])
            else:
                types = []
                entries = []
                for key, item, operand in zip(value, items, syntax.operands):
                    if key is None:
                        self.require_type(item, TypeContract("Map", args=[TypeContract("String"), TypeContract("Any")]),
                                          operand, purpose, self._type_error(purpose))
                        types.append(item.type.args[1] if len(item.type.args) == 2 else TypeContract("Any"))
                    else:
                        types.append(item.type)
                    entries.append({"key": key, "value": item.to_dict()})
                details["entries"] = entries
                result, value = TypeContract("Map", args=[TypeContract("String"), self._common_type(types)]), None
        elif kind == "Logical":
            left = self.resolve(syntax.operands[0], bindings, step, checked=checked, purpose=purpose)
            if checked:
                self.require_boolean(left, syntax.operands[0], purpose)
            details.update(operator=syntax.operator, left=left.to_dict())
            if len(syntax.operands) == 2:
                right_bindings = bindings
                if checked:
                    true, false = self.guard_bindings(syntax.operands[0], bindings, step)
                    right_bindings = true if syntax.operator == "AND" else false
                right = self.resolve(syntax.operands[1], right_bindings, step, checked=checked, purpose=purpose)
                if checked:
                    self.require_boolean(right, syntax.operands[1], purpose)
                details["right"] = right.to_dict()
            result = TypeContract("Boolean")
        elif kind in {"Comparison", "Arithmetic", "Is"}:
            operands = [self.resolve(operand, bindings, step, checked=checked, purpose=purpose)
                        for operand in syntax.operands]
            details.update(operator=syntax.operator, left=operands[0].to_dict())
            if kind == "Is":
                asserted = self.asserted_type(syntax.asserted_type)
                actual = operands[0].type
                same_kind = actual.qualifiedName == asserted.qualifiedName and not asserted.args
                if (checked and not same_kind and not self._matches(actual, asserted, _literal_value(operands[0]))
                        and not self._matches(asserted, actual)):
                    raise SemanticError(
                        f"{purpose} {syntax.text} tests {describe_step_result_type(actual)} "
                        f"against incompatible type {describe_step_result_type(asserted)}.",
                        location(syntax), code=self._type_error(purpose),
                    )
                result = TypeContract("Boolean")
                details["assertedType"] = asserted.to_dict()
            else:
                result = self._operator(syntax, operands, checked, purpose)
            if len(operands) == 2:
                details["right"] = operands[1].to_dict()
        elif kind in _LITERALS:
            result = TypeContract(kind)
            if kind == "Null":
                details["value"] = None
        else:
            if checked:
                raise SemanticError(f"Unsupported {purpose} operand {syntax.text!r}.", location(syntax),
                                    code=self._operand_error(purpose))
            value, result = syntax.text, TypeContract("Any")
        details["sourceMap"] = location(syntax).to_dict()
        expression = ResolvedExpression(kind, result, value, details=details)
        if items is not None:
            expression.items = items
        return expression

    @staticmethod
    def _common_type(types):
        if types and all(step_result_types_match(types[0], item) for item in types[1:]):
            return types[0]
        return TypeContract("Any")

    def require_boolean(self, expression, syntax, purpose):
        if not step_result_types_match(expression.type, TypeContract("Boolean")):
            raise SemanticError(
                f"{purpose} requires a Boolean expression, received {describe_step_result_type(expression.type)}.",
                location(syntax), code=self._type_error(purpose),
            )

    def guard_bindings(self, syntax, bindings, step):
        if syntax.kind == "Logical":
            true, false = self.guard_bindings(syntax.operands[0], bindings, step)
            if syntax.operator == "NOT":
                return false, true
            if syntax.operator == "AND":
                both, only_left = self.guard_bindings(syntax.operands[1], true, step)
                return both, self._common_bindings(false, only_left)
            only_right, neither = self.guard_bindings(syntax.operands[1], false, step)
            return self._common_bindings(true, only_right), neither
        if syntax.kind == "Is":
            operand = syntax.operands[0]
            key = refinement_key(operand)
            if key is not None:
                actual = self.resolve(operand, bindings, step, purpose="guard").type
                asserted = self.asserted_type(syntax.asserted_type)
                if actual.baseType == "Any" and asserted.baseType != "Any":
                    return {**bindings, key: asserted}, bindings
            return bindings, bindings
        if syntax.kind != "Comparison" or syntax.operator not in {"==", "!="}:
            return bindings, bindings
        left, right = syntax.operands
        if left.kind in {"Null", "Boolean"}:
            left, right = right, left
        key = refinement_key(left)
        if key is None or right.kind not in {"Null", "Boolean"}:
            return bindings, bindings
        operand = self.resolve(left, bindings, step, purpose="guard")
        if right.kind == "Boolean":
            equal = {**bindings, key: TypeContract("Boolean")} if operand.type.baseType == "Any" else bindings
            return (equal, bindings) if syntax.operator == "==" else (bindings, equal)
        payload = _payload(operand.type)
        if payload is None:
            return bindings, bindings
        null = {**bindings, key: TypeContract("Null")}
        present = {**bindings, key: payload}
        return (null, present) if syntax.operator == "==" else (present, null)

    @staticmethod
    def _common_bindings(left, right):
        return {key: value for key, value in left.items()
                if key in right and step_result_types_match(value, right[key])}


def location_from_type(syntax):
    return SourceRange(syntax.sourceFile, syntax.line, syntax.column,
                       syntax.endLine or syntax.line, syntax.endColumn or syntax.column)
