from enum import Enum
from typing import List, Dict, Optional, Any, Set
from .ContractValidator import literal_type_value
from .SemanticErrorReporter import StructuredSemanticError, ErrorLevel
from .SemanticNodes import ResolvedFlowNode, SemanticFlowStep, SourceRange, StepReferenceNode, TypeContract
from .SymbolTable import SymbolTable, SemanticError

class FlowControlBlockKind(str, Enum):
    MATCH = "MATCH"
    IF_ELSE = "IF_ELSE"
    ON_ERROR = "ON_ERROR"
    ENSURE_OTHERWISE = "ENSURE_OTHERWISE"


def ungroup_return_operand(text: str) -> str:
    operand = text.strip()
    while operand.startswith("(") and operand.endswith(")"):
        operand = operand[1:-1].strip()
    return operand or text.strip()


def _same_literal_type(actual, expected) -> bool:
    if actual == expected:
        return True
    actual_value = literal_type_value(actual)
    expected_value = literal_type_value(expected)
    return type(actual_value) is type(expected_value) and actual_value == expected_value


def step_result_types_match(actual: TypeContract, expected: TypeContract, *, allow_any: bool = False) -> bool:
    if allow_any and "Any" in (actual.qualifiedName, expected.qualifiedName):
        return True
    return (
        actual.qualifiedName == expected.qualifiedName
        and actual.isOptional == expected.isOptional
        and _same_literal_type(actual.literalValue, expected.literalValue)
        and actual.enumValues == expected.enumValues
        and len(actual.args) == len(expected.args)
        and all(step_result_types_match(a, e, allow_any=allow_any) for a, e in zip(actual.args, expected.args))
    )


def describe_step_result_type(contract: TypeContract) -> str:
    if contract.literalValue is not None:
        return str(contract.literalValue)
    name = contract.qualifiedName
    if contract.enumValues:
        return f"{name}({', '.join(contract.enumValues)})"
    if contract.args:
        args = ", ".join(describe_step_result_type(arg) for arg in contract.args)
        return f"{name}<{args}>"
    return name


def _has_step_result_type_evidence(actual: TypeContract, expected: TypeContract) -> bool:
    if expected.qualifiedName == "Any":
        return True
    return actual.qualifiedName != "Any" and all(
        _has_step_result_type_evidence(actual_arg, expected_arg)
        for actual_arg, expected_arg in zip(actual.args, expected.args)
    )


class FlowAnalyzer:
    def __init__(self, symbol_table: SymbolTable, reporter=None, version: str = "1.2"):
        self.symbol_table = symbol_table
        self.reporter = reporter
        self.version = version

    def set_version(self, version: str):
        self.version = version

    def analyze(self, flow_node: ResolvedFlowNode) -> ResolvedFlowNode:
        # Build CFG from raw AST steps (AC-SEMAST-006-01)
        # In this implementation, we treat the 'pipeline' list as our graph edges for linear flows.
        # Complex flows with IF/MATCH would ideally build a real Graph object.
        return flow_node

    def validate_steps(self, steps: List[SemanticFlowStep]) -> None:
        last_out_type = None
        for step in steps:
            # Simplistic compatibility check (§10, §11)
            expected_input = getattr(step, 'expectedInputType', None)
            produces_type = getattr(step, 'producesType', None)
            
            if last_out_type and expected_input:
                if last_out_type.baseType != expected_input.baseType:
                    # AC-SEMAST-006-02
                    raise SemanticError(f"TypeMismatch: Step expects {expected_input.baseType} but received {last_out_type.baseType}", location=step.sourceMap)
            
            # Cross-file CALL resolution (AC-X-SEMAST-006-01)
            if step.operation == "CALL":
                target_name = str(getattr(step.targetExpression, 'value', ''))
                if target_name and '.' in target_name:
                    # Only validate qualified (cross-file) method references
                    method_entry = self.symbol_table.resolve(target_name)
                    if not method_entry:
                        # In a multi-file system, we check global scope
                        raise SemanticError(f"UnboundFlow: Could not resolve remote method '{target_name}'", location=step.sourceMap)
            
            last_out_type = produces_type

    def validate_step_result_return(self, step: SemanticFlowStep, flow: ResolvedFlowNode,
                                    operand: StepReferenceNode) -> None:
        self.validate_return_type(step, flow, operand.type, f"step {operand.stepNumber}", require_evidence=True)

    def validate_return_type(self, step, flow, actual, operand, *, require_evidence=False):
        expected = flow.output
        if expected is None:
            return

        allowed = [expected]
        payload = expected
        while payload.qualifiedName in {"Result", "Optional"} and payload.args:
            if payload.qualifiedName == "Optional":
                allowed.append(TypeContract("Null"))
            payload = payload.args[0]
            allowed.append(payload)
        compatible = [target for target in allowed if step_result_types_match(actual, target, allow_any=True)]
        if not compatible:
            raise SemanticError(
                f"RETURN in FLOW '{flow.name}' uses {operand} of type "
                f"{describe_step_result_type(actual)}, which is incompatible with "
                f"the declared output {describe_step_result_type(expected)}.",
                location=step.sourceMap, code="ReturnTypeMismatch",
            )
        if require_evidence and self.version == "1.2" and not any(
            _has_step_result_type_evidence(actual, target) for target in compatible
        ):
            raise SemanticError(
                f"RETURN in FLOW '{flow.name}' has insufficient type evidence from {operand} "
                f"for declared output {describe_step_result_type(expected)}. "
                "Give the producer a known type, such as a result IS T postcondition.",
                location=step.sourceMap, code="MissingStepResultType",
            )

    def check_consistency(self, flow_node: ResolvedFlowNode, *, formal=False) -> None:
        # None means every path terminates. Otherwise keep one path for the diagnostic.
        def check_steps(steps):
            fallthrough = "the sequence has no steps"
            for step in steps:
                if fallthrough is None:
                    raise SemanticError("UnreachableCode: Step follows a terminating action.", location=step.sourceMap)
                fallthrough = check_step(step)
                handlers = [("ON_ERROR", step.errorPath)]
                if step.operation != "ENSURE":
                    handlers.append(("OTHERWISE", step.otherwisePath))
                for name, handler in handlers:
                    if handler is not None:
                        recovery = check_steps([handler])
                        if fallthrough is None and recovery is not None:
                            fallthrough = f"{name} at line {handler.sourceMap.startLine} resumes execution"
            return fallthrough

        def check_step(step):
            operation = step.operation
            line = step.sourceMap.startLine
            if operation == "ACHIEVE" and (not step.targetExpression or not step.targetExpression.value):
                raise SemanticError("ReachabilityError: ACHIEVE step must have a target.", location=step.sourceMap)
            if operation == "LOOP":
                if getattr(step, "isUnhalting", False):
                    raise SemanticError("InfiniteLoop: Static analysis detected unhalting loop.", location=step.sourceMap)
                return f"LOOP at line {line} can end"
            if operation == "IF":
                then_steps, else_steps = step.if_branches()
                then_path = check_steps(then_steps)
                else_path = check_steps(else_steps)
                guard = step.literal_guard_value()
                if guard is not True and else_path is not None:
                    return else_path if else_steps else f"the false branch of IF at line {line} has no ELSE"
                return then_path if guard is not False else None
            if operation == "MATCH":
                branches = [check_steps(arm.subSteps) for arm in step.subSteps]
                if not getattr(step, "isExhaustive", True) and all(
                    arm.operation != "DEFAULT" for arm in step.subSteps
                ):
                    if not formal:
                        raise SemanticError("NonExhaustiveMatch: MATCH block is missing cases and has no DEFAULT.",
                                            location=step.sourceMap)
                    return f"MATCH at line {line} has an unmatched branch"
                return next((branch for branch in branches if branch is not None),
                            None if branches else f"MATCH at line {line} has no branches")
            if operation in {"RETURN", "THROW"}:
                return None

            nested = check_steps(step.subSteps) if step.subSteps else f"{operation} at line {line} can complete"
            if operation != "ENSURE":
                return nested if formal or not step.subSteps else f"{operation} at line {line} can complete"

            if step.otherwisePath is None:
                message = "ENSURE block must have an OTHERWISE recovery path."
                if self.reporter is None:
                    raise SemanticError(f"MissingOtherwise: {message}", location=step.sourceMap)
                self.reporter.report(StructuredSemanticError(
                    "MissingOtherwise", message, ErrorLevel.WARNING, step.sourceMap or SourceRange("", 0, 0, 0, 0),
                ))
                return nested

            otherwise = check_steps([step.otherwisePath])
            guard = step.literal_guard_value()
            if guard is not False and nested is not None:
                return f"the success path of ENSURE at line {line} can complete"
            return otherwise if guard is not True else None

        fallthrough = check_steps(flow_node.pipeline)
        if formal and flow_node.output and flow_node.output.qualifiedName != "Void" and fallthrough is not None:
            raise SemanticError(
                f"FLOW '{flow_node.name}' can reach its end without returning "
                f"{describe_step_result_type(flow_node.output)} because {fallthrough}.",
                location=flow_node.sourceMap, code="MissingReturn",
            )

    def enforce_on_error_scope(self, flow_node: ResolvedFlowNode) -> bool:
        # AT-SEMAST-006-07
        # Ensure ON_ERROR at flow scope wraps block executions
        return hasattr(flow_node, 'globalErrorHandler') and flow_node.globalErrorHandler is not None
