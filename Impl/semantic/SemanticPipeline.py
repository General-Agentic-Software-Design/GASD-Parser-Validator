import os
import re
from ast import Call, parse
from collections import defaultdict
from dataclasses import dataclass, replace
from typing import List, Dict, Any, Optional, Union, Set
from ..ast.ASTNodes import (
    GASDFile, TypeDefinition, ComponentDefinition, FlowDefinition, StrategyDefinition, Decision, 
    QuestionNode, ApprovalNode, ReviewNode, FlowStepNode, TypeExpression, Parameter, MatchNode,
    ContractDefinition, ModelDefinition, AssumptionDefinition
)
from .SemanticNodes import (
    SemanticSystem, NamespaceNode, SystemMetadata, SourceRange, CompilationUnit, ProjectFileNode,
    ResolvedTypeNode, ResolvedComponentNode, ResolvedFlowNode, ResolvedStrategyNode, ResolvedDecisionNode,
    ResolvedConstraintNode, ResolvedFieldNode, TypeContract, ScopeEnum, ResolvedParameter,
    ResolvedQuestionNode, ResolvedApprovalNode, ResolvedReviewNode, SymbolLink, SemanticFlowStep,
    ResolvedExpression, ResolvedMethodNode, SemanticNodeBase, ResolvedAnnotation, StepReferenceNode,
    ResolvedContractNode, ResolvedModelNode, ResolvedAssumptionNode
)
from .SymbolTable import SymbolTable, SymbolEntry, SymbolKind, SemanticError
from .AnnotationResolver import AnnotationResolver
from .AssumptionResolver import AssumptionResolver
from .TypeContractBinder import BinderEngine
from .FlowAnalyzer import FlowAnalyzer, describe_step_result_type, step_result_types_match, ungroup_return_operand
from .StrategyResolver import StrategyResolver
from .DecisionResolver import DecisionResolver
from .NamespaceResolver import NamespaceResolver
from .ImportResolver import ImportResolver
from .DirectiveResolver import DirectiveResolver
from .EntrypointResolver import EntrypointValidationError, resolve_entrypoints
from .ResourceResolver import ResourceResolver
from .HumanInLoopResolver import HumanInLoopResolver
from .SemanticHasher import SemanticHasher
from .SemanticErrorReporter import PROOF_READINESS, SemanticErrorReporter, StructuredSemanticError, ErrorLevel
from .NamespaceResolver import DependencyError
from .ConstraintValidator import ConstraintValidator
from .LintEngine import LintEngine
from .VersionResolver import VersionResolver
from .ContractValidator import ContractValidator, literal_type_value
from .StepExpressionResolver import (
    StepExpressionResolver, location as expression_location, location_from_type, member_path, refinement_key,
)


_VALUE_PRODUCERS = {"ACHIEVE", "APPLY", "CREATE", "EXECUTE", "TRANSFORM", "UPDATE", "PERSIST"}
_MEMBER_NAME = re.compile(r"[A-Za-z_][\w-]*(?:\.[A-Za-z_][\w-]*)*")


@dataclass
class _FlowState:
    bindings: dict
    visible: frozenset = frozenset()
    producer: Optional[SemanticFlowStep] = None

    @classmethod
    def join(cls, paths):
        paths = [path for path in paths if path is not None]
        if not paths:
            return None
        first, *others = paths
        bindings = {
            name: kind for name, kind in first.bindings.items()
            if all(name in path.bindings and step_result_types_match(path.bindings[name], kind) for path in others)
        }
        producer = first.producer if all(path.producer is first.producer for path in others) else None
        return cls(bindings, first.visible.intersection(*(path.visible for path in others)), producer)

    def invalidate(self, name, members=()):
        self.invalidate_key(("Reference", name, *members))

    def invalidate_key(self, prefix):
        for key in list(self.bindings):
            if isinstance(key, tuple) and key[:len(prefix)] == prefix:
                del self.bindings[key]


class SemanticPipeline:
    def __init__(self, validate_built_in_types: bool = True, *, cpc=False, strict_language=False):
        self.validate_built_in_types = validate_built_in_types
        self.cpc = cpc
        self.strict_language = strict_language
        self.proof_readiness = False
        self.reporter = None
        self.symbol_table = SymbolTable(validate_built_in_types=validate_built_in_types)
        self.annotation_resolver = AnnotationResolver()
        self.type_binder = BinderEngine(self.symbol_table)
        self.flow_analyzer = FlowAnalyzer(self.symbol_table, None)
        self.decision_resolver = DecisionResolver()
        self.namespace_resolver = NamespaceResolver()
        self.strategy_resolver = StrategyResolver()
        from .DependencyGraphBuilder import DependencyAnalyzer
        self.constraint_validator = ConstraintValidator(DependencyAnalyzer(self.symbol_table))
        self.global_version = "1.2"
        self.file_versions = {}
        self.formal_files = set()
        self.import_resolver = ImportResolver(self.symbol_table)
        self.directive_resolver = DirectiveResolver()
        self.resource_resolver = ResourceResolver()
        self.hil_resolver = HumanInLoopResolver(self.symbol_table)
        self.hasher = SemanticHasher()
        self.reporter = SemanticErrorReporter() 
        self.flow_analyzer.reporter = self.reporter

    def get_reporter(self) -> SemanticErrorReporter:
        return self.reporter

    def _get_range(self, node: Any, file: str) -> SourceRange:
        return SourceRange(
            file or "", 
            getattr(node, 'line', 0), 
            getattr(node, 'column', 0), 
            getattr(node, 'endLine', getattr(node, 'line', 0)), 
            getattr(node, 'endColumn', getattr(node, 'column', 0))
        )

    def _reference_range(self, references, index, declaration, file):
        if index >= len(references):
            return self._get_range(declaration, file)
        span = references[index]
        return SourceRange(file, span["line"], span["column"], span["endLine"], span["endColumn"])

    def _res_type_expr(self, expr, file: str = "unknown", *, assertion_location=None) -> Optional[TypeContract]:
        """Convert a syntactic type expression into its semantic form."""
        if not expr: return None
        
        args = [self._res_type_expr(a, file, assertion_location=assertion_location)
                for a in getattr(expr, "genericArgs", []) or []]
        
        # GASD 1.1: Literal types (baseType == "literal") are self-resolving; skip resolution.
        # @trace #AC-X-SEMAST-004-05
        if expr.baseType in ("literal", "Record", "Enum"):
            lit_val = getattr(expr, "literalValue", None)
            return self._type_contract(expr, expr.baseType, args, file, lit_val)

        # AC-X-SEMAST-004-04: Resolve type reference
        symbol = self.symbol_table.resolve(expr.baseType)
        if not symbol or (assertion_location is not None and symbol.kind != SymbolKind.Type):
             if assertion_location is not None:
                 raise SemanticError(f"Unknown step result type '{expr.baseType}'.",
                                     location=assertion_location, code="InvalidStepResultType")
             # Builtins are already registered in global_scope, so if not found, it's truly unknown
             file_ver = self.file_versions.get(file, self.global_version)
             level = ErrorLevel.INFO if file_ver == "1.1" else ErrorLevel.ERROR
             # V008: Unknown type reference
             err = StructuredSemanticError(
                 code="V008",
                 message=f"UnknownType reference: '{expr.baseType}'",
                 level=level,
                 location=self._get_range(expr, file)
             )
             self.reporter.report(err)
             if level == ErrorLevel.ERROR and not self.cpc:
                 raise SemanticError(err.message, location=err.location)
             return self._type_contract(expr, expr.baseType, args, file) # Non-resolving but preserved
             
        # AC-SEMAST-019-03: Built-in Generic Argument Validation
        from .SymbolTable import BuiltinTypeRegistry
        arity_err = BuiltinTypeRegistry.validateGenerics(symbol.name, len(args))
        if arity_err:
             if assertion_location is not None:
                 raise SemanticError(arity_err, location=assertion_location, code="InvalidStepResultType")
             file_ver = self.file_versions.get(file, self.global_version)
             level = ErrorLevel.INFO if file_ver == "1.1" else ErrorLevel.ERROR
             err = StructuredSemanticError(
                 code="V004",
                 message=f"GenericArityMismatch: {arity_err}",
                 level=level,
                 location=self._get_range(expr, file)
             )
             self.reporter.report(err)
             if level == ErrorLevel.ERROR and not self.cpc:
                 raise SemanticError(err.message, location=err.location)

        # Use the canonical name (FQN) for the type reference
        return self._type_contract(expr, symbol.name, args, file,
                                   qualified_name=getattr(symbol.nodeLink, "fqn", symbol.name))

    def _type_contract(self, expr, name, args, file, literal=None, *, qualified_name=None):
        resolved = TypeContract(name, args=args, literal_value=literal, qualified_name=qualified_name,
                                optional=expr.isOptional, enum_values=expr.enumValues)
        if self.cpc:
            resolved.cpc_fields = {
                "declaredType": expr.baseType,
                "optional": expr.isOptional,
                "enumValues": list(expr.enumValues or ()),
            }
            if hasattr(expr, "recordFields"):
                fields = self._res_params(expr.recordFields, file)
                resolved.recordFields = {field.name: field.typeRef for field in fields}
                resolved.cpc_fields["recordFields"] = [field.to_dict() for field in fields]
        return resolved

    def _node_fields(self, node, file, scope):
        return {
            "sourceMap": self._get_range(node, file).to_dict(),
            "annotations": [a.to_dict() for a in self.annotation_resolver.resolve(node.annotations, scope)],
        }

    def _res_field(self, field, file):
        resolved = ResolvedFieldNode(field.name, self._res_type_expr(field.type, file), field.type.isOptional)
        if self.cpc:
            resolved.cpc_fields = {
                "kind": "ResolvedField", "alias": getattr(field, "alias", None),
                **self._node_fields(field, file, ScopeEnum.FIELD),
            }
        return resolved

    def _res_params(self, params: List[Parameter], file: str = "unknown") -> List[ResolvedParameter]:
        resolved = [ResolvedParameter(p.name, self._res_type_expr(p.type, file)) for p in params]
        if self.cpc:
            for parameter, result in zip(params, resolved):
                result.cpc_fields = {"kind": "ResolvedParameter",
                                     **self._node_fields(parameter, file, ScopeEnum.FIELD)}
                if file in self.formal_files and parameter.annotations:
                    if self.strict_language:
                        for annotation in parameter.annotations:
                            self._report_flow_error(SemanticError(
                                "Inline parameter annotations are outside GASD 1.2 Appendix A. "
                                "Use Optional<T> for an optional parameter.",
                                self._get_range(annotation, file), code="UnsupportedParameterAnnotation",
                            ))
                    else:
                        result.cpc_fields["extensions"] = ["parameter-annotation"]
        return resolved

    def _res_match(self, node: MatchNode, file: str, step_sources: Optional[dict] = None) -> SemanticFlowStep:
        """Resolve a MATCH node into a SemanticFlowStep tree."""
        step_sources = {} if step_sources is None else step_sources
        target_expr = ResolvedExpression("String", TypeContract("String"), node.expression)
        cases = []
        for c in node.cases:
            case_step = SemanticFlowStep(
                self._get_range(c if self.cpc else node, file),
                "CASE",
                ResolvedExpression("String", TypeContract("String"), c.condition),
                {}
            )
            if self.cpc:
                case_step.cpc_fields = {"patterns": c.patterns}
                case_step.subSteps = [self._res_step(step, file, step_sources) for step in c.steps]
                cases.append(case_step)
                continue
            # MatchCase.target is currently a string representation of the result
            case_step.subSteps = [SemanticFlowStep(
                self._get_range(node, file),
                "ACTION",
                ResolvedExpression("String", TypeContract("String"), c.target),
                {}
            )]
            cases.append(case_step)
            
        resolved = SemanticFlowStep(
            self._get_range(node, file),
            "MATCH",
            target_expr,
            {},
            sub_steps=cases,
            depends_on=getattr(node, "dependsOn", None),
            dependency_references=getattr(node, "dependencyReferences", ()),
            step_number=getattr(node, "stepNumber", None),
        )
        if self.cpc:
            resolved.annotations = self.annotation_resolver.resolve(node.annotations, ScopeEnum.STEP)
            resolved.cpc_fields = {"stepId": getattr(node, "stepId", None), "branch": getattr(node, "branch", None)}
        step_sources[resolved] = node
        return resolved

    def _res_step(self, step: Any, file: str, step_sources: dict) -> SemanticFlowStep:
        if isinstance(step, MatchNode):
            return self._res_match(step, file, step_sources)
            
        # Robust handling for non-FlowStepNodes (like FieldNode if it appears in flow)
        if not hasattr(step, "action") or not hasattr(step, "target"):
            name = getattr(step, "name", "unknown")
            kind = getattr(step, "kind", "UNKNOWN")
            resolved = SemanticFlowStep(
                self._get_range(step, file),
                "DATA" if kind == "Field" else kind.upper(),
                ResolvedExpression("String", TypeContract("String"), name),
                {}
            )
            if self.cpc:
                resolved.annotations = self.annotation_resolver.resolve(step.annotations, ScopeEnum.FIELD)
                if hasattr(step, "type"):
                    resolved.cpc_fields = {"dataType": self._res_type_expr(step.type, file).to_dict()}
                    step_sources[resolved] = step
            return resolved

        # Resolve target expression
        target = step.target
        otherwise_path = None
        
        # Handle inline OTHERWISE (e.g. ENSURE x OTHERWISE THROW y)
        if not self.cpc and step.action == "ENSURE" and " OTHERWISE " in target:
            parts = target.split(" OTHERWISE ", 1)
            target = parts[0]
            ow_text = parts[1]
            ow_op = "THROW" if ow_text.startswith("THROW") else "RETURN"
            ow_target = ow_text[len(ow_op):].strip()
            otherwise_path = SemanticFlowStep(
                self._get_range(step, file),
                ow_op,
                ResolvedExpression("String", TypeContract("String"), ow_target),
                {}
            )
            
        target_expr = ResolvedExpression("String", TypeContract("String"), target)
        
        # Resolve bindings if any
        bindings = {}
        if hasattr(step, "asBinding") and step.asBinding and step.typePath:
             bindings[step.asBinding] = SymbolLink(step.typePath)
             
        # Resolve sub-steps
        subs = [self._res_step(s, file, step_sources) for s in (getattr(step, "subSteps", []) or [])]
        
        # Handle block-level OTHERWISE from sub-steps
        for i, s in enumerate(subs):
            if s.operation == "OTHERWISE":
                ow_text = s.targetExpression.value
                source = step_sources.get(s)
                explicit_action = getattr(source, "otherwiseAction", None)
                ow_op = explicit_action or ("THROW" if ow_text.startswith("THROW") else "RETURN")
                ow_target = ow_text[len(ow_op):].strip()
                otherwise_path = SemanticFlowStep(
                    s.sourceMap,
                    ow_op,
                    ResolvedExpression("String", TypeContract("String"), ow_target),
                    {}
                )
                if self.cpc:
                    otherwise_path.annotations = s.annotations
                    otherwise_path.cpc_fields = {"branch": "otherwise"}
                step_sources[otherwise_path] = step_sources.pop(s)
                # Remove from sub-steps as it's now in otherwise_path
                subs.pop(i)
                break

        resolved = SemanticFlowStep(
            self._get_range(step, file),
            step.action,
            target_expr,
            bindings,
            otherwise_path=otherwise_path,
            sub_steps=subs,
            postconditions=getattr(step, "postconditions", []),
            timeout=getattr(step, "timeout", None),
            depends_on=getattr(step, "dependsOn", None) or [],
            step_number=getattr(step, "stepNumber", None),
            dependency_references=getattr(step, "dependencyReferences", ()),
        )
        if self.cpc:
            resolved.annotations = self.annotation_resolver.resolve(step.annotations, ScopeEnum.STEP)
            resolved.cpc_fields = {
                "stepId": getattr(step, "stepId", None),
                "branch": getattr(step, "branch", None),
                "conditionNodes": [dict(node) for node in getattr(step, "postconditionNodes", ())],
            }
            handlers = [
                child for child in resolved.subSteps
                if getattr(child, "cpc_fields", {}).get("branch") == "ON_ERROR"
            ]
            if len(handlers) == 1:
                resolved.errorPath = handlers[0]
                resolved.subSteps.remove(handlers[0])
        step_sources[resolved] = step
        return resolved

    def _created_result_type(self, expr, file: str) -> TypeContract:
        symbol = self.symbol_table.resolve(expr.baseType) if expr else None
        if not symbol or symbol.kind != SymbolKind.Type:
            return TypeContract("Any")
        args = [self._created_result_type(arg, file) for arg in expr.genericArgs or ()]
        return self._type_contract(expr, symbol.name, args, file,
                                   qualified_name=getattr(symbol.nodeLink, "fqn", symbol.name))

    def _asserted_step_result_type(self, producer, file: str, return_location: SourceRange) -> Optional[TypeContract]:
        known_type = None
        for expr in getattr(producer, "resultTypeAssertions", ()):
            asserted_type = self._res_type_expr(expr, file, assertion_location=return_location)
            if asserted_type.qualifiedName == "Any":
                continue
            if known_type is not None and not step_result_types_match(known_type, asserted_type):
                raise SemanticError(
                    f"Step {producer.stepNumber} has conflicting whole-result type assertions "
                    f"{describe_step_result_type(known_type)} and {describe_step_result_type(asserted_type)}.",
                    location=return_location, code="InvalidStepResultType",
                )
            known_type = asserted_type
        return known_type

    def _project_step_result_type(self, result_type: TypeContract, member_path, *, return_location=None) -> Optional[TypeContract]:
        for member in member_path:
            symbol = self.symbol_table.resolve(result_type.qualifiedName)
            if not symbol or symbol.kind != SymbolKind.Type:
                return None
            field = symbol.nodeLink.fields.get(member)
            if field is None:
                if return_location is not None and symbol.nodeLink.fields:
                    raise SemanticError(
                        f"RETURN member {member!r} is not declared on {result_type.qualifiedName}.",
                        location=return_location, code="UnresolvedReturnOperand",
                    )
                return None
            result_type = field.typeRef
        return result_type

    def _infer_achieve_result_type(self, member_paths, declarations: List[ResolvedTypeNode]) -> Optional[TypeContract]:
        if not member_paths:
            return None
        match = None
        for declaration in declarations:
            candidate = TypeContract(declaration.name, qualified_name=declaration.fqn)
            if all(self._project_step_result_type(candidate, path) is not None for path in member_paths):
                if match is not None:
                    return None
                match = candidate
        return match

    def _res_flow_steps(self, flow: FlowDefinition, resolved: ResolvedFlowNode, file: str,
                        declarations: List[ResolvedTypeNode], *, formal=False) -> List[SemanticFlowStep]:
        sources = {}
        pipeline = [self._res_step(step, file, sources) for step in flow.steps]
        numbered = defaultdict(list)
        for step in sources:
            if step.stepNumber is not None:
                numbered[step.stepNumber].append(step)
            syntax = getattr(sources[step], "targetSyntax", None)
            if step.operation in {"IF", "ENSURE"} and syntax is not None and syntax.kind == "String":
                span = expression_location(syntax)
                step.targetExpression.details["sourceMap"] = span.to_dict()
                self._proof_warning("ProseGuard", f"Proof extraction needs a machine-readable Boolean {step.operation} guard.", span)
        if formal:
            self._validate_step_expressions(resolved, pipeline, sources, numbered, declarations)
        else:
            for step, source in sources.items():
                if getattr(source, "stepReference", None) is not None:
                    try:
                        self._resolve_numbered_return(step, resolved, sources, numbered)
                    except SemanticError as error:
                        if not self.cpc:
                            raise
                        self._report_flow_error(error)
        return pipeline

    def _resolve_numbered_return(self, step, flow, sources, numbered, state=None, resolver=None):
        source = sources[step]
        reference = source.stepReference
        matches = numbered[reference.stepNumber]
        description = f"result_of references step {reference.stepNumber} in FLOW '{flow.name}'"
        syntax = getattr(source, "targetSyntax", None)
        if state is not None and (
            len(matches) != 1 or matches[0] not in state.visible or matches[0] is step
        ):
            raise SemanticError(
                f"{description}, which must identify a unique earlier step available on this path.",
                expression_location(syntax) if syntax is not None else step.sourceMap,
                code="UnresolvedStepReference",
            )
        if not matches:
            raise SemanticError(f"{description}, but that step does not exist.", location=step.sourceMap)
        if len(matches) > 1:
            raise SemanticError(f"{description}, but that step number is ambiguous.", location=step.sourceMap)
        producer = matches[0]
        if producer is step:
            raise SemanticError(f"{description}, but a step cannot reference its own result.", location=step.sourceMap)
        if producer.operation in {"ENSURE", "VALIDATE", "IF", "ELSE", "ON_ERROR", "LOG", "RETURN", "THROW"}:
            raise SemanticError(
                f"{description}, but {producer.operation} does not produce a result.",
                location=step.sourceMap, code="StepHasNoResult",
            )
        producer_source = sources[producer]
        file = step.sourceMap.file
        if resolver is None:
            asserted = self._asserted_step_result_type(producer_source, file, step.sourceMap)
            result = (asserted or self._operation_result_type(producer, flow)
                      or self._created_result_type(getattr(producer_source, "createdType", None), file))
        else:
            result = resolver.result_type(producer)
        prefix = ("StepReference", reference.stepNumber)
        for member in reference.memberPath:
            if state is not None:
                result = state.bindings.get(prefix, result)
            if resolver is not None and syntax is not None:
                result = resolver.field_type(result or TypeContract("Any"), member, syntax, True, "RETURN")
            elif result is not None:
                result = self._project_step_result_type(result, [member])
            prefix = (*prefix, member)
        if state is not None:
            result = state.bindings.get(prefix, result)
        operand = StepReferenceNode(result or TypeContract("Any"), reference.stepNumber,
                                    producer.id, reference.memberPath)
        if state is not None and syntax is not None:
            operand.details["sourceMap"] = expression_location(syntax).to_dict()
        if not getattr(producer, "invalidResultEvidence", False):
            self.flow_analyzer.validate_step_result_return(step, flow, operand)
        step.targetExpression = operand

    def _report_flow_error(self, error):
        self.reporter.report(StructuredSemanticError(
            code=error.code, level=ErrorLevel.ERROR, message=str(error), location=error.location,
        ))

    def _proof_warning(self, code, message, source, context=()):
        if self.proof_readiness:
            self.reporter.report(StructuredSemanticError(
                code, message, ErrorLevel.WARNING, source, context_path=context, category=PROOF_READINESS,
            ))

    def _warn_observations(self, expression, step, numbered, *, producer=None, step_result=False, expected=None):
        if not self.proof_readiness:
            return

        def check(node, expected=None):
            kind = node["kind"]
            if kind == "Is":
                return
            if kind == "Comparison":
                left, right = node["left"], node["right"]
                if "Null" not in {left["kind"], right["kind"]}:
                    check(left, right["type"])
                    check(right, left["type"])
                return
            contract = node["type"]
            if contract["baseType"] == "Any" and kind != "Arithmetic":
                span = node["sourceMap"]
                reference = node
                while reference["kind"] == "Member":
                    reference = reference["receiver"]
                origin = None
                if reference["kind"] == "StepReference":
                    origin = next((item for item in numbered.get(reference["stepNumber"], ())
                                   if item.id == reference["symbolId"]), producer)
                if reference.get("value") == "result" and step_result:
                    origin = step
                if getattr(origin, "invalidResultEvidence", False):
                    return
                context = ()
                if origin is not None:
                    context = (f"Producer at line {origin.sourceMap.startLine}, column {origin.sourceMap.startCol}",)
                expected_type = expected.get("baseType") if expected else None
                evidence = f" of type {expected_type}" if expected_type and expected_type != "Any" else ""
                self._proof_warning(
                    "MissingObservationType",
                    f"Proof extraction needs a concrete observation type for this {step.operation} operand "
                    f"(requires evidence{evidence}, found Any).",
                    SourceRange(span["file"], span["startLine"], span["startCol"], span["endLine"], span["endCol"]),
                    context,
                )
                return
            for key in ("left", "right", "operand"):
                if key in node:
                    check(node[key])
            for argument in node.get("arguments", ()):
                check(argument)
            for item in node.get("items", ()):
                check(item)
            for entry in node.get("entries", ()):
                check(entry["value"])

        check(expression.to_dict(), expected.to_dict() if expected is not None else None)

    @staticmethod
    def _whole_result(operand):
        return operand.kind == "Reference" and operand.value == "result"

    def _resolve_result_evidence(self, step, source, resolver, declared=None):
        candidates = []
        for condition in getattr(source, "postconditionSyntax", ()):
            if condition.kind == "Is" and self._whole_result(condition.operands[0]):
                try:
                    asserted = resolver.asserted_type(condition.asserted_type)
                except SemanticError as error:
                    step.invalidResultEvidence = True
                    self._report_flow_error(error)
                    continue
                if asserted.baseType != "Any":
                    candidates.append((asserted, location_from_type(condition.asserted_type)))
            elif step.operation == "ACHIEVE" and condition.kind == "Comparison" and condition.operator == "==":
                left, right = condition.operands
                if self._whole_result(right):
                    left, right = right, left
                if self._whole_result(left) and right.kind == "Boolean":
                    candidates.append((TypeContract("Boolean"), expression_location(right)))
        if not candidates:
            return None
        first = declared or candidates[0][0]
        for other, span in candidates if declared else candidates[1:]:
            if not (step_result_types_match(first, other) or
                    (declared and first.qualifiedName == other.qualifiedName and first.args and not other.args)):
                step.invalidResultEvidence = True
                self._report_flow_error(SemanticError(
                    f"Conflicting whole-result evidence for step {step.stepNumber}: "
                    f"{describe_step_result_type(first)} and {describe_step_result_type(other)}.",
                    span, code="InvalidStepResultType",
                ))
        return first if not getattr(step, "invalidResultEvidence", False) else TypeContract("Any")

    def _validate_step_expressions(self, flow, steps, sources, numbered, declarations):
        visible_steps = {}
        positions = {}
        evidence = {}
        postcondition_errors = defaultdict(list)
        resultless_producers = set()
        last_number = max(0, max(numbered, default=0))

        def result_type(step):
            if step.operation not in _VALUE_PRODUCERS:
                return None
            source = sources[step]
            if evidence.get(step) is not None:
                return evidence[step]
            if step.targetExpression.kind == "TypeReference":
                return step.targetExpression.type
            if step.targetExpression.kind == "Call" and step.targetExpression.type.baseType != "Any":
                return step.targetExpression.type
            target = getattr(source, "targetSyntax", None)
            if target is not None and target.kind == "Call":
                signature = self._resolve_callable(target.value, flow)
                if signature is not None and signature[2].baseType != "Any":
                    return signature[2]
            created = getattr(source, "createdType", None)
            if created is not None:
                return self._created_result_type(created, step.sourceMap.file)
            if step.operation == "ACHIEVE" and step in evidence and not getattr(source, "resultTypeAssertions", ()):
                paths = set()
                for condition in getattr(source, "postconditionSyntax", ()):
                    for operand in condition.walk():
                        root, members = member_path(operand)
                        if members and root.kind == "Reference" and root.value == "result":
                            paths.add(members)
                inferred = self._infer_achieve_result_type(paths, declarations)
                if inferred is not None:
                    return inferred
            return TypeContract("Any")

        resolver = StepExpressionResolver(self, flow, numbered, result_type, visible_steps)

        def walk(block, incoming):
            nonlocal last_number
            state = _FlowState(incoming.bindings.copy(), incoming.visible, incoming.producer)
            for index, step in enumerate(block, 1):
                positions[step] = index
                visible_steps[step] = state.visible
                source = sources.get(step)
                operation = step.operation
                true_bindings = false_bindings = state.bindings
                if source is not None:
                    if operation in _VALUE_PRODUCERS and "result" not in state.bindings:
                        declared = result_type(step)
                        evidence[step] = self._resolve_result_evidence(
                            step, source, resolver, declared if declared.baseType != "Any" else None,
                        )
                    try:
                        self._check_step_syntax(step, source)
                        syntax = getattr(source, "targetSyntax", None)
                        if operation == "RETURN":
                            if getattr(source, "stepReference", None) is not None:
                                self._resolve_numbered_return(step, flow, sources, numbered, state, resolver)
                            else:
                                returned = self._resolve_return(step, flow, state, sources, resolver)
                                if returned is not None and returned.stepNumber is None:
                                    last_number += 1
                                    returned.stepNumber = last_number
                                    returned.cpc_fields["inferredStepNumber"] = True
                                    if returned.cpc_fields.get("stepId") is None:
                                        returned.cpc_fields["stepId"] = str(positions[returned])
                                    step.targetExpression.stepNumber = last_number
                            self._warn_observations(step.targetExpression, step, numbered, producer=state.producer,
                                                    expected=flow.output)
                        elif operation in {"IF", "ENSURE"} and syntax is not None:
                            if syntax.kind != "String":
                                expression = resolver.resolve(syntax, state.bindings, step, purpose="guard")
                                resolver.require_boolean(expression, syntax, "guard")
                                step.targetExpression = expression
                                step.cpc_fields["conditionNodes"].append(expression.to_dict())
                                true_bindings, false_bindings = resolver.guard_bindings(syntax, state.bindings, step)
                                self._warn_observations(expression, step, numbered)
                        elif operation == "MATCH" and syntax is not None:
                            self._validate_match(step, source, state, resolver)
                        elif operation in {"APPLY", "EXECUTE"}:
                            if syntax is not None and syntax.kind == "Call":
                                step.targetExpression = resolver.resolve(
                                    syntax, state.bindings, step, purpose=operation,
                                    strategy_only=(operation == "APPLY"
                                                   and getattr(source, "otherwiseTarget", source.target).startswith("STRATEGY ")),
                                )
                            elif operation == "EXECUTE":
                                raise SemanticError(
                                    f"EXECUTE requires a declared operation call, received {source.target!r}.",
                                    step.sourceMap, code="UnresolvedOperation",
                                )
                    except SemanticError as error:
                        self._report_flow_error(error)
                        if error.code == "StepHasNoResult" and getattr(source, "stepReference", None) is not None:
                            resultless_producers.update(numbered[source.stepReference.stepNumber])
                    postcondition_errors[step].extend(self._validate_step_postconditions(
                        step, source, state.bindings, resolver,
                    ))

                error_state = walk([step.errorPath], state) if step.errorPath is not None else None
                otherwise_state = None
                if operation != "ENSURE" and step.otherwisePath is not None:
                    otherwise_state = walk([step.otherwisePath], state)
                if operation in {"RETURN", "THROW"}:
                    state = None
                elif operation == "IF":
                    then_steps, else_steps = step.if_branches()
                    then_state = walk(then_steps, _FlowState(true_bindings, state.visible, state.producer))
                    else_state = walk(else_steps, _FlowState(false_bindings, state.visible, state.producer))
                    guard = step.literal_guard_value()
                    state = _FlowState.join([
                        then_state if guard is not False else None,
                        else_state if guard is not True else None,
                    ])
                elif operation == "MATCH":
                    step.isExhaustive = self._match_is_exhaustive(step)
                    branches = [walk(case.subSteps, state) for case in step.subSteps]
                    if not step.isExhaustive:
                        if step.targetExpression.details.get("sourceMap"):
                            self._report_flow_error(SemanticError(
                                "MATCH must be exhaustive or declare a DEFAULT case.",
                                location=step.sourceMap, code="NonExhaustiveMatch",
                            ))
                        branches.append(state)
                    state = _FlowState.join(branches)
                elif operation == "ENSURE":
                    success = walk(step.subSteps, _FlowState(true_bindings, state.visible, state.producer))
                    otherwise_steps = [step.otherwisePath] if step.otherwisePath is not None else []
                    failure = walk(otherwise_steps, _FlowState(false_bindings, state.visible, state.producer))
                    guard = step.literal_guard_value()
                    state = _FlowState.join([
                        success if guard is not False else None,
                        failure if guard is not True else None,
                    ])
                else:
                    if source is not None:
                        self._bind_flow_value(step, source, state, resolver, sources)
                    if step.subSteps and walk(step.subSteps, state) is None and operation != "LOOP":
                        state = None
                    if state is not None and operation in _VALUE_PRODUCERS:
                        state.producer = step
                if state is not None:
                    state.visible = state.visible.union((step,))
                if error_state is not None or otherwise_state is not None:
                    state = _FlowState.join([state, error_state, otherwise_state])
                if state is None:
                    return None
            return state

        walk(steps, _FlowState({parameter.name: parameter.typeRef for parameter in flow.inputs}))
        for step, errors in postcondition_errors.items():
            for condition, error in errors:
                if not (step in resultless_producers and condition.kind == "Is"
                        and self._whole_result(condition.operands[0])):
                    self._report_flow_error(error)

    def _validate_step_postconditions(self, step, source, bindings, resolver):
        nodes = step.cpc_fields.get("conditionNodes", ())
        for node, condition in zip(nodes, getattr(source, "postconditionSyntax", ())):
            try:
                if condition.kind == "String":
                    if self.strict_language:
                        raise SemanticError(
                            "GASD 1.2 step POSTCONDITION requires a comparison or IS type check. "
                            "Quoted outcomes are supported in CONTRACT cases.",
                            expression_location(condition), code="QuotedStepPostcondition",
                        )
                    self._step_extension(step, "quoted-step-postcondition")
                elif condition.kind in {"Comparison", "Is"}:
                    if (condition.kind == "Is" and self._whole_result(condition.operands[0])
                            and getattr(step, "invalidResultEvidence", False)):
                        continue
                    expression = resolver.resolve(condition, bindings, step)
                    node.update({key: value for key, value in expression.to_dict().items() if key != "kind"})
                    self._warn_observations(expression, step, resolver.numbered, step_result="result" not in bindings)
                else:
                    raise SemanticError(
                        "GASD 1.2 step POSTCONDITION requires a comparison or an IS type check.",
                        expression_location(condition), code="InvalidStepPostcondition",
                    )
            except SemanticError as error:
                yield condition, error

    def _bind_flow_value(self, step, source, state, resolver, sources):
        operation = step.operation
        if operation == "CREATE":
            binding = self._validate_create(step, source, state, resolver, sources)
            if binding:
                name, kind = binding
                state.invalidate(name)
                state.bindings[name] = kind
        elif operation == "DATA":
            state.invalidate(source.name)
            state.bindings[source.name] = self._res_type_expr(source.type, step.sourceMap.file)
        elif operation == "VALIDATE":
            self._validate_binding(step, source, state, resolver)
        elif operation == "UPDATE":
            self._validate_update(step, source, state, resolver)
        elif operation == "PERSIST":
            for attr, purpose in (("targetSyntax", "PERSIST value"), ("destinationSyntax", "PERSIST destination")):
                syntax = getattr(source, attr, None)
                if syntax is None:
                    if attr == "destinationSyntax":
                        self._report_flow_error(SemanticError("PERSIST requires a destination after via.",
                                                             step.sourceMap, code="UnresolvedPersistOperand"))
                    continue
                expression = self._resolve_flow_operand(syntax, step, state, resolver, purpose)
                if expression is not None:
                    if attr == "targetSyntax":
                        step.targetExpression = expression
                    else:
                        step.cpc_fields["destinationExpression"] = expression.to_dict()

    def _resolve_flow_operand(self, syntax, step, state, resolver, purpose):
        try:
            return resolver.resolve(syntax, state.bindings, step, purpose=purpose)
        except SemanticError as error:
            self._report_flow_error(error)
            return None

    def _validate_binding(self, step, source, state, resolver):
        syntax = source.targetSyntax
        operand = self._resolve_flow_operand(syntax, step, state, resolver, "VALIDATE operand")
        validated = source.validatedType
        span = location_from_type(validated)
        segments = validated.baseType.split(".")
        # The longest resolvable prefix is the type, with the remaining segments denoting fields.
        type_name, members = validated.baseType, []
        for length in range(len(segments), 0, -1):
            prefix = ".".join(segments[:length])
            symbol = self.symbol_table.resolve(prefix)
            if symbol and symbol.kind == SymbolKind.Type:
                type_name, members = prefix, segments[length:]
                break
        try:
            contract = self._res_type_expr(replace(validated, baseType=type_name), span.file, assertion_location=span)
            expected = contract
            for member in members:
                expected = resolver.field_type(expected, member, syntax, True, "VALIDATE binding")
        except SemanticError:
            self._report_flow_error(SemanticError(f"Unresolved VALIDATE binding TYPE.{validated.baseType}.",
                                                 span, code="UnresolvedValidateType"))
            return
        binding = {"kind": "TypeBinding", "type": expected.to_dict(), "memberPath": members,
                   "sourceMap": span.to_dict()}
        if (symbol := self.symbol_table.resolve(type_name)) is not None:
            binding["symbolId"] = symbol.nodeLink.id
        step.cpc_fields["validatedType"] = binding
        if operand is None:
            return
        step.targetExpression = operand
        try:
            resolver.require_type(operand, expected, syntax, "VALIDATE operand", "ValidationBindingTypeMismatch")
        except SemanticError as error:
            self._report_flow_error(error)
            return
        key = refinement_key(syntax)
        if key is not None:
            state.invalidate_key(key)
            state.bindings[key] = expected

    def _validate_update(self, step, source, state, resolver):
        target = getattr(source, "targetSyntax", None)
        value = getattr(source, "valueSyntax", None)
        expression = self._resolve_flow_operand(value, step, state, resolver, "UPDATE value") if value else None
        if expression is not None:
            step.cpc_fields["valueExpression"] = expression.to_dict()
        if target is None or value is None or target.kind != "Member":
            span = expression_location(target) if target is not None else step.sourceMap
            self._report_flow_error(SemanticError("UPDATE requires a field target and an assigned value.",
                                                 span, code="InvalidUpdateAssignment"))
        if target is None or target.kind != "Member":
            return
        key = refinement_key(target)
        if key is not None:
            state.invalidate_key(key)
        receiver = self._resolve_flow_operand(target, step, state, resolver, "UPDATE field")
        if receiver is not None:
            step.targetExpression = receiver
        if expression is not None and receiver is not None:
            try:
                resolver.require_type(expression, receiver.type, value, "UPDATE value", "UpdateFieldTypeMismatch")
            except SemanticError as error:
                self._report_flow_error(error)

    @staticmethod
    def _step_extension(step, name):
        extensions = step.cpc_fields.setdefault("extensions", [])
        if name not in extensions:
            extensions.append(name)

    def _check_step_syntax(self, step, source):
        if getattr(source, "malformedPostcondition", False):
            raise SemanticError("Invalid POSTCONDITION expression.", step.sourceMap, code="InvalidStepPostcondition")
        if isinstance(source, MatchNode):
            for case in source.cases:
                if case.patternIssue:
                    raise SemanticError("Malformed MATCH pattern. Use a literal or identifier pattern.",
                                        self._get_range(case, step.sourceMap.file), code="InvalidMatchPattern")
            if source.permissiveSubject or any(case.permissiveSyntax for case in source.cases):
                if self.strict_language:
                    raise SemanticError("GASD 1.2 MATCH requires an expression and pattern -> action arms.",
                                        step.sourceMap, code="InvalidMatchPattern")
                self._step_extension(step, "legacy-match")
        elif getattr(source, "permissiveAction", False):
            if step.operation == "MATCH":
                invalid = next((child for child in step.subSteps if child.operation == "IS"), None)
                if invalid or self.strict_language:
                    raise SemanticError("Malformed MATCH arm. Use a literal or identifier pattern followed by ->.",
                                        (invalid or step).sourceMap, code="InvalidMatchPattern")
                self._step_extension(step, "legacy-match")
            elif self.strict_language:
                raise SemanticError(f"Unsupported GASD 1.2 action {step.operation!r}.",
                                    step.sourceMap, code="UnsupportedAction")
            else:
                self._step_extension(step, "free-form-action")
        elif step.operation == "EXECUTE":
            if self.strict_language:
                raise SemanticError("EXECUTE is a compatibility extension outside GASD 1.2 Appendix A.",
                                    step.sourceMap, code="UnsupportedAction")
            self._step_extension(step, "EXECUTE")

    def _resolve_return(self, step, flow, state, sources, resolver):
        syntax = getattr(sources[step], "targetSyntax", None)
        text = ungroup_return_operand(step.targetExpression.value)
        if not text:
            raise SemanticError("RETURN requires an operand.", location=step.sourceMap, code="MissingReturnOperand")

        # An explicit binding named result takes precedence over the preceding operation.
        if _MEMBER_NAME.fullmatch(text) and text.split(".", 1)[0] == "result" and "result" not in state.bindings:
            producer = state.producer
            if producer is None:
                raise SemanticError(f"RETURN operand {text!r} has no available producer.",
                                    location=step.sourceMap, code="UnresolvedReturnOperand")
            evidence = resolver.result_type(producer)
            members = text.split(".")[1:]
            operand_type = evidence
            for member in members:
                if syntax is None:
                    operand_type = self._project_step_result_type(operand_type, [member]) or TypeContract("Any")
                else:
                    operand_type = resolver.field_type(operand_type, member, syntax, True, "RETURN")
            if not getattr(producer, "invalidResultEvidence", False):
                self.flow_analyzer.validate_return_type(step, flow, operand_type, text, require_evidence=True)
            operand = StepReferenceNode(operand_type, producer.stepNumber, producer.id, members)
            operand.value = step.targetExpression.value
            if syntax is not None:
                operand.details["sourceMap"] = expression_location(syntax).to_dict()
            step.targetExpression = operand
            return producer

        if syntax is None:
            raise SemanticError(f"RETURN operand {text!r} is not a complete expression.",
                                location=step.sourceMap, code="UnresolvedReturnOperand")
        expression = resolver.resolve(syntax, state.bindings, step, purpose="RETURN")
        actual = expression.type
        if flow.output and flow.output.literalValue is not None and syntax.kind in {"String", "Integer", "Float"}:
            actual = TypeContract("literal", literal_value=syntax.text)
        self.flow_analyzer.validate_return_type(step, flow, actual, text)
        step.targetExpression = expression
        return None

    def _operation_result_type(self, step, flow):
        if step.targetExpression.kind == "Call":
            return step.targetExpression.type
        target = ungroup_return_operand(step.targetExpression.value)
        if step.operation == "APPLY":
            match = re.match(r"STRATEGY\s+([\w.-]+)", target)
        else:
            match = re.match(r"([\w.-]+)\s*\(", target)
            if match:
                try:
                    expression = parse(target, mode="eval").body
                except (SyntaxError, ValueError):
                    return None
                if not isinstance(expression, Call):
                    return None
        if not match:
            return None
        signature = self._resolve_callable(match[1], flow)
        return signature[2] if signature is not None else None

    def _resolve_callable(self, name, flow, *, strategy_only=False):
        namespace, _, _ = flow.fqn.rpartition(".")
        symbol = self._resolve_flow_symbol(name, flow)
        if symbol and (symbol.kind == SymbolKind.Strategy
                       or (symbol.kind == SymbolKind.Flow and not strategy_only)):
            operation = symbol.nodeLink
            return operation.fqn, [item.typeRef for item in operation.inputs], operation.output or TypeContract("Void")
        component, _, method = name.rpartition(".")
        if component and not strategy_only:
            qualified = self.symbol_table.resolve(f"{namespace}.{component}") if namespace else None
            symbol = qualified or self.symbol_table.resolve(component)
            if symbol and symbol.kind == SymbolKind.Component and method in symbol.nodeLink.methods:
                operation = symbol.nodeLink.methods[method]
                return (f"{symbol.nodeLink.fqn}.{method}", [item.typeRef for item in operation.inputs],
                        operation.output or TypeContract("Void"))
        return None

    def _resolve_flow_symbol(self, name, flow):
        namespace, _, _ = flow.fqn.rpartition(".")
        return self.symbol_table.resolve(f"{namespace}.{name}" if namespace else name) or self.symbol_table.resolve(name)

    def _validate_create(self, step, source, state, resolver, sources):
        syntax = getattr(source, "createdType", None)
        if syntax is None:
            return None
        name = syntax.baseType
        symbol = self.symbol_table.resolve(name)
        created = self._created_result_type(syntax, step.sourceMap.file)
        properties = [child for child in step.subSteps if hasattr(sources.get(child), "fieldName")]
        if getattr(source, "proseCreate", False) and not properties:
            return name, created

        span = location_from_type(syntax)
        fields = None
        try:
            if not symbol or symbol.kind != SymbolKind.Type or getattr(symbol, "_builtin", False):
                raise SemanticError(f"Unknown CREATE type {name!r}.", span, code="UnknownCreateType")
            created = self._res_type_expr(syntax, span.file, assertion_location=span)
            fields = symbol.nodeLink.fields
            step.targetExpression = ResolvedExpression("TypeReference", created, name, details={
                "symbolId": symbol.nodeLink.id, "sourceMap": span.to_dict(),
            })
        except SemanticError as error:
            self._report_flow_error(error)
            step.invalidResultEvidence = True

        initialized = set()
        for child in properties:
            initializer = sources[child]
            field_name = initializer.fieldName
            field_span = self._reference_range([initializer.fieldRange], 0, initializer, step.sourceMap.file)
            field = fields.get(field_name) if fields is not None else None
            if field_name in initialized:
                self._report_flow_error(SemanticError(f"Duplicate CREATE field {field_name!r}.",
                                                     field_span, code="DuplicateCreateField"))
            elif fields is not None and field is None:
                self._report_flow_error(SemanticError(f"Field {field_name!r} is not declared on {name}.",
                                                     field_span, code="UnknownCreateField"))
            initialized.add(field_name)
            operand = getattr(initializer, "targetSyntax", None)
            if operand is None:
                self._report_flow_error(SemanticError(f"CREATE field {field_name!r} requires a value expression.",
                                                     field_span, code="InvalidCreateInitializer"))
                continue
            expression = self._resolve_flow_operand(operand, step, state, resolver, "CREATE initializer")
            if expression is not None:
                child.targetExpression = expression
            if field is not None:
                child.cpc_fields["field"] = {"kind": "ResolvedField", "name": field_name, "type": field.typeRef.to_dict(),
                                             "sourceMap": field_span.to_dict()}
                if expression is not None:
                    try:
                        resolver.require_type(expression, field.typeRef, operand, f"CREATE field {field_name!r}",
                                              "CreateFieldTypeMismatch")
                    except SemanticError as error:
                        self._report_flow_error(error)
        if fields is not None:
            missing = []
            for field in fields.values():
                annotations = {a["name"] for a in getattr(field, "cpc_fields", {}).get("annotations", ())}
                if (field.name not in initialized and not field.isOptional
                        and field.typeRef.qualifiedName != "Optional"
                        and not annotations.intersection({"default", "optional", "auto_generate"})):
                    missing.append(field.name)
            if missing:
                self._report_flow_error(SemanticError(f"CREATE {name} is missing required fields {', '.join(missing)}.",
                                                     step.sourceMap, code="MissingCreateField"))
        return name, created

    def _validate_match(self, step, source, state, resolver):
        selector = resolver.resolve(source.targetSyntax, state.bindings, step, purpose="MATCH selector")
        step.targetExpression = selector
        self._warn_observations(selector, step, resolver.numbered)
        for arm, case in zip(step.subSteps, source.cases):
            patterns = []
            for contains, syntax in case.patternSyntax:
                subject = selector.type
                try:
                    if contains:
                        if subject.baseType in {"List", "Map"} and subject.args:
                            subject = subject.args[0]
                        elif subject.baseType not in {"String", "Any"}:
                            raise SemanticError("CONTAINS requires a String or collection MATCH selector.",
                                                expression_location(syntax), code="MatchPatternTypeMismatch")
                    declaration = resolver.declared_type(subject)
                    enum_values = subject.enumValues or (declaration.enumValues if declaration else ())
                    if syntax.kind == "Reference" and syntax.value in enum_values:
                        expression = ResolvedExpression("Reference", subject, syntax.value, details={
                            "sourceMap": expression_location(syntax).to_dict(),
                        })
                    else:
                        expression = resolver.resolve(syntax, state.bindings, step, purpose="MATCH pattern")
                        resolver.require_type(expression, subject, syntax, "MATCH pattern", "MatchPatternTypeMismatch")
                    pattern = expression.to_dict()
                    if contains:
                        pattern["operator"] = "CONTAINS"
                    patterns.append(pattern)
                except SemanticError as error:
                    self._report_flow_error(error)
            arm.cpc_fields["patternNodes"] = patterns

    def _match_is_exhaustive(self, step):
        patterns = [pattern for case in step.subSteps
                    for pattern in case.cpc_fields.get("patterns", [case.targetExpression.value.rstrip(": ")])]
        if (any(case.operation == "DEFAULT" for case in step.subSteps)
                or any(re.fullmatch(r"DEFAULT(?:\s*[:>-]\s*)?", pattern) for pattern in patterns)):
            return True
        subject = step.targetExpression.type if step.targetExpression.details.get("sourceMap") else None
        expected = []
        if subject and subject.qualifiedName == "Boolean":
            expected = ["true", "false"]
        elif subject and subject.literalValue is not None:
            expected = [subject.literalValue]
        elif subject:
            symbol = self.symbol_table.resolve(subject.qualifiedName)
            expected = subject.enumValues or (getattr(symbol.nodeLink, "enumValues", []) if symbol else [])
        covered = [literal_type_value(pattern) for pattern in patterns]
        literals = [literal_type_value(value) for value in expected]
        return bool(literals) and all(any(type(value) is type(case) and value == case for case in covered)
                                      for value in literals)

    def _signatures_match(self, flow: ResolvedFlowNode, method: ResolvedMethodNode) -> bool:
        if len(flow.inputs) != len(method.inputs):
            return False
        for p1, p2 in zip(flow.inputs, method.inputs):
            t1 = getattr(p1, "typeRef", None)
            t2 = getattr(p2, "typeRef", None)
            if t1 and t2:
                if t1.baseType != t2.baseType:
                    return False
            elif t1 != t2: # Both None is OK, one None is not
                return False
        
        # Also check return type if both exist
        if flow.output and method.output:
            t1 = getattr(flow.output, "baseType", None)
            t2 = getattr(method.output, "baseType", None)
            if t1 != t2:
                return False
        elif flow.output or method.output:
            # One has return type and the other doesn't
            return False
            
        return True

    def run(self, ast: Union[GASDFile, List[GASDFile]], global_version: Optional[str] = None,
            *, executable: bool = False) -> SemanticSystem:
        """Validate the supplied ASTs. Executable validation requires the complete import set."""
        if self.reporter is None:
            self.reporter = SemanticErrorReporter()
        self.reporter.reset()
        self.flow_analyzer.reporter = self.reporter
        self.proof_readiness = self.cpc and executable
        self.global_version = global_version or "1.2"
        
        asts = [ast] if isinstance(ast, GASDFile) else ast
        
        # AC-X-SEMAST-001-03: Create CompilationUnit
        file_nodes = {}
        unknown_counter = 0
        for ast in asts:
            if (self.cpc or executable) and ast.sourceFile == "stdin":
                fpath = "stdin"
            elif ast.sourceFile and ast.sourceFile != "unknown":
                fpath = os.path.abspath(ast.sourceFile)
                if executable and ast.sourceFile != "<string>":
                    fpath = os.path.realpath(fpath)
                    if fpath in file_nodes:
                        continue
            else:
                fpath = f"unknown_{unknown_counter}"
                unknown_counter += 1
            # Ensure unique path keys
            while fpath in file_nodes:
                fpath = f"{fpath}_{unknown_counter}"
                unknown_counter += 1
            ns_directive = next((d for d in ast.directives if d.directiveType == "NAMESPACE"), None)
            ns_raw = ns_directive.values[0] if ns_directive and ns_directive.values else "global"
            ns_name = ns_raw.strip('"\' ').lower()
            imports = []
            for d in ast.directives:
                if d.directiveType == "IMPORT":
                    val_clean = d.values[0].strip('"\' ') if d.values else ""
                    if val_clean.endswith(".gasd") and fpath and not fpath.startswith("unknown"):
                        # Resolve relative path to absolute
                        abs_import = os.path.abspath(os.path.join(os.path.dirname(fpath), val_clean))
                        if executable:
                            abs_import = os.path.realpath(abs_import)
                        imports.append({"path": abs_import, "alias": d.alias})
                    else:
                        imports.append({"path": val_clean, "alias": d.alias})
            if self.cpc:
                imports = ast.cpc_imports
            file_nodes[fpath] = ProjectFileNode(fpath, ns_name, imports, ast)
            if self.cpc:
                file_nodes[fpath].cpc_fields = {"directives": [
                    {"directive": directive.directiveType, "values": directive.values,
                     "sourceMap": self._get_range(directive, fpath).to_dict()}
                    for directive in ast.directives if directive.directiveType not in ("IMPORT", "ENTRYPOINT")
                ]}

        self.formal_files = {
            path for path, node in file_nodes.items()
            if self.cpc and VersionResolver.validation_version(
                global_version or VersionResolver.resolve_declared_version(node.syntacticRoot) or "1.1"
            ) == "1.2"
        }
        try:
            entrypoints = resolve_entrypoints(
                {path: node.syntacticRoot for path, node in file_nodes.items()}, executable=executable,
            )
        except EntrypointValidationError as exc:
            for diagnostic in exc.diagnostics:
                self.reporter.report(diagnostic)
            raise
        for path, selection in entrypoints.items():
            file_nodes[path].entrypoint = selection

        if executable and not self.cpc:
            namespaces = {node.namespace for node in file_nodes.values()}
            for node in file_nodes.values():
                for dependency in node.imports:
                    path = dependency["path"]
                    if path not in file_nodes and path.lower() not in namespaces:
                        raise SemanticError(
                            f"Executable import {path!r} must be supplied as a resolved source AST",
                            location=node.sourceMap,
                        )
        
        comp_unit = CompilationUnit(file_nodes, sorted(file_nodes.keys()))
        asts = [node.syntacticRoot for node in file_nodes.values()]
        
        # AC-X-SEMAST-002-03: Topological Sort
        dep_graph = self.namespace_resolver.build_dependency_graph(comp_unit)
        try:
            processing_order = self.namespace_resolver.topological_sort(dep_graph)
        except DependencyError as e:
            raise SemanticError(str(e))
            
        comp_unit.deterministicOrder = processing_order
        
        # AC-X-SEMAST-002: Filter processing order to only include provided files
        # Imported files not in the compilation unit will be handled by ImportResolver later
        processing_order = [f for f in processing_order if f in file_nodes]

        # Global directives aggregation
        all_directives = []
        for ast in asts:
            for d in ast.directives:
                all_directives.append({
                    "kind": d.directiveType,
                    "value": ",".join(d.values) if d.values else "",
                    "scope": "Global"
                })
        
        metadata = self.directive_resolver.resolve(all_directives)
        
        # Pass 1: Global Symbol Collection (Discovery)
        for fpath in processing_order:
            ast = file_nodes[fpath].syntacticRoot
            node = file_nodes[fpath]
            
            # Enter namespace scope
            self.symbol_table.enter_scope(node.namespace)
            # AC-X-SEMAST-003-01: Symbol Table Population
            # Define namespace in global scope if not already there
            if node.namespace not in self.symbol_table.global_scope.symbols:
                ns_res = NamespaceNode(SourceRange("", 0, 0, 0, 0), node.namespace, {}, {}, {}, {}, {})
                self.symbol_table.global_scope.symbols[node.namespace] = SymbolEntry(
                    node.namespace, SymbolKind.Namespace, self.symbol_table.global_scope, ns_res
                )
            
            # Types
            for t in ast.types:
                fqn = f"{node.namespace}.{t.name}" if node.namespace != "global" else t.name
                if self.validate_built_in_types and t.name in ["String", "Integer", "Boolean", "List", "Map", "Result"]:
                    raise SemanticError(f"BuiltinShadowingError: Cannot redefine built-in type '{t.name}'")
                
                res = ResolvedTypeNode(self._get_range(t, fpath), t.name, {}, False)
                res.fqn = fqn
                res.annotations = self.annotation_resolver.resolve(getattr(t, "annotations", []), ScopeEnum.TYPE)
                self.symbol_table.define(SymbolEntry(fqn, SymbolKind.Type, self.symbol_table.global_scope, res))
                # Local alias
                if node.namespace != "global":
                    self.symbol_table.define(SymbolEntry(t.name, SymbolKind.Type, self.symbol_table.current_scope, res))
            
            for c in ast.components:
                fqn = f"{node.namespace}.{c.name}" if node.namespace != "global" else c.name
                res_comp = ResolvedComponentNode(self._get_range(c, fpath), c.name, c.pattern or "", [], [], {})
                res_comp.fqn = fqn
                res_comp.annotations = self.annotation_resolver.resolve(getattr(c, "annotations", []), ScopeEnum.COMPONENT)
                self.symbol_table.define(SymbolEntry(fqn, SymbolKind.Component, self.symbol_table.global_scope, res_comp))
                if node.namespace != "global":
                    self.symbol_table.define(SymbolEntry(c.name, SymbolKind.Component, self.symbol_table.current_scope, res_comp))

            # Flows, Strategies, Decisions similarly...
            for f in ast.flows:
                fqn = f"{node.namespace}.{f.name}" if node.namespace != "global" else f.name
                res = ResolvedFlowNode(self._get_range(f, fpath), f.name, [], None, [])
                res.fqn = fqn
                res.annotations = self.annotation_resolver.resolve(getattr(f, "annotations", []), ScopeEnum.FLOW)
                self.symbol_table.define(SymbolEntry(fqn, SymbolKind.Flow, self.symbol_table.global_scope, res))

            for s in ast.strategies:
                fqn = f"{node.namespace}.{s.name}" if node.namespace != "global" else s.name
                res = ResolvedStrategyNode(self._get_range(s, fpath), s.name)
                res.fqn = fqn
                res.annotations = self.annotation_resolver.resolve(getattr(s, "annotations", []), ScopeEnum.FLOW) # Strategies as flows
                self.symbol_table.define(SymbolEntry(fqn, SymbolKind.Strategy, self.symbol_table.global_scope, res))

            for d in ast.decisions:
                fqn = f"{node.namespace}.{d.name}" if node.namespace != "global" else d.name
                res = ResolvedDecisionNode(self._get_range(d, fpath), d.name, d.chosen, [], [], "")
                if self.cpc:
                    res.rationale = d.rationale or ""
                    res.alternatives = d.alternatives
                    res.annotations = self.annotation_resolver.resolve(d.annotations, ScopeEnum.GLOBAL)
                res.fqn = fqn
                self.symbol_table.define(SymbolEntry(fqn, SymbolKind.Decision, self.symbol_table.global_scope, res))
                self.decision_resolver.resolve(res)

            # Register symbols in ImportResolver for cross-file access
            file_symbols = []
            prefix = node.namespace + "." if node.namespace != "global" else ""
            for sym_name, sym in self.symbol_table.global_scope.symbols.items():
                if sym_name.startswith(prefix) or (node.namespace == "global" and "." not in sym_name):
                    file_symbols.append(sym)
            self.import_resolver.export_symbols(node.namespace, file_symbols, fpath)

            self.symbol_table.exit_scope()

        # Pass 2: Resolution & Cross-linking
        flows_to_resolve = []
        types_by_namespace = defaultdict(list)
        for fpath in processing_order:
            node = file_nodes[fpath]
            ast = node.syntacticRoot
            self.symbol_table.enter_scope(node.namespace)
            
            # AC-X-SEMAST-002: Resolve imports
            for imp in node.imports:
                res_ns = self.import_resolver.resolve_import(imp["path"], imp["alias"])
                if imp["alias"]:
                    # Define alias in current scope to support Dotted Resolution: Alias.Symbol
                    self.symbol_table.define(SymbolEntry(imp["alias"], SymbolKind.Namespace, self.symbol_table.current_scope, res_ns))
            
            for t in ast.types:
                fqn = f"{node.namespace}.{t.name}" if node.namespace != "global" else t.name
                res_t: ResolvedTypeNode = self.symbol_table.resolve(fqn).nodeLink
                res_t.fields = {f.name: self._res_field(f, fpath) for f in t.fields}
                types_by_namespace[node.namespace].append(res_t)
                if self.cpc and t.definition is not None:
                    res_t.cpc_fields = {"definition": self._res_type_expr(t.definition, fpath).to_dict()}
                    res_t.isEnum = t.isEnum
                    res_t.enumValues = list(t.definition.enumValues or ())
                
            for c in ast.components:
                fqn = f"{node.namespace}.{c.name}" if node.namespace != "global" else c.name
                res_c: ResolvedComponentNode = self.symbol_table.resolve(fqn).nodeLink
                res_c.methods = {
                    m.name: ResolvedMethodNode(
                        self._get_range(m, fpath), m.name, self._res_params(m.parameters, fpath), self._res_type_expr(m.returnType, fpath),
                        annotations=self.annotation_resolver.resolve(getattr(m, "annotations", []), ScopeEnum.COMPONENT)
                    ) for m in c.methods
                }
                if self.cpc:
                    res_c.cpc_fields = {
                        "fields": {field.name: self._res_field(field, fpath).to_dict() for field in c.fields},
                        "interfaces": c.interfaces,
                    }
                
                # US-X-SEMAST-005 / AT-X-SEMAST-005-03: Dependency Resolution
                res_deps = []
                for index, dep_name in enumerate(c.dependencies or []):
                    if dep_name == "*":
                        res_deps.append(SymbolLink("*"))
                        continue
                    dep_sym = self.symbol_table.resolve(dep_name)
                    if not dep_sym or dep_sym.kind != SymbolKind.Component:
                        error = SemanticError(
                            f"UnknownComponent: Unknown component dependency: '{dep_name}'",
                            self._reference_range(getattr(c, "dependencyRanges", ()), index, c, fpath),
                            code="UnknownComponent",
                        )
                        if not self.cpc:
                            raise error
                        self._report_flow_error(error)
                        continue
                    res_deps.append(SymbolLink(dep_name))
                res_c.dependencies = res_deps
            
            for d_node in ast.decisions:
                fqn = f"{node.namespace}.{d_node.name}" if node.namespace != "global" else d_node.name
                res_d: ResolvedDecisionNode = self.symbol_table.resolve(fqn).nodeLink
                res_affects = []
                for index, aff in enumerate(d_node.affects):
                    if aff == "*":
                        res_affects.append(SymbolLink("*"))
                        continue
                    aff_sym = self.symbol_table.resolve(aff)
                    if not aff_sym and node.namespace != "global":
                        aff_sym = self.symbol_table.resolve(f"{node.namespace}.{aff}")
                        
                    if aff_sym:
                        # SymbolLink only takes symbol_id (the FQN or name)
                        res_affects.append(SymbolLink(aff_sym.name))
                    else:
                        error = SemanticError(
                            f"DecisionTargetError: Unknown symbol '{aff}' in DECISION {d_node.name}",
                            self._reference_range(getattr(d_node, "affectRanges", ()), index, d_node, fpath),
                            code="DecisionTargetError",
                        )
                        if not self.cpc:
                            raise error
                        self._report_flow_error(error)
                res_d.affectedComponents = res_affects

            for f in ast.flows:
                fqn = f"{node.namespace}.{f.name}" if node.namespace != "global" else f.name
                res_f: ResolvedFlowNode = self.symbol_table.resolve(fqn).nodeLink
                res_f.inputs = self._res_params(f.parameters, fpath if self.cpc else "unknown")
                res_f.output = self._res_type_expr(f.returnType, fpath)
                flows_to_resolve.append((node.namespace, fpath, f, res_f))

            for s in ast.strategies:
                fqn = f"{node.namespace}.{s.name}" if node.namespace != "global" else s.name
                res_s: ResolvedStrategyNode = self.symbol_table.resolve(fqn).nodeLink
                res_s.inputs = self._res_params(s.inputs, fpath if self.cpc else "unknown")
                res_s.output = self._res_type_expr(s.output, fpath)
                if self.cpc:
                    res_s.algorithm = s.algorithm
                    res_s.cpc_fields = {
                        "inputs": [parameter.to_dict() for parameter in res_s.inputs],
                        "output": res_s.output.to_dict(),
                        "clauses": [
                            {**clause, "annotations": [
                                resolved.to_dict() for resolved in self.annotation_resolver.resolve(
                                    annotations, ScopeEnum.FLOW
                                )
                            ]}
                            for clause, annotations in zip(s.clauses, s.clauseAnnotations)
                        ],
                    }

            self.symbol_table.exit_scope()

        # Step results can use fields from any imported type. Bind them after all field contracts.
        for namespace, fpath, flow, resolved in flows_to_resolve:
            self.symbol_table.enter_scope(namespace)
            try:
                self.flow_analyzer.set_version(VersionResolver.resolve_version(file_nodes[fpath].syntacticRoot, global_version))
                resolved.pipeline = self._res_flow_steps(
                    flow, resolved, fpath, types_by_namespace[namespace], formal=fpath in self.formal_files,
                )
            finally:
                self.symbol_table.exit_scope()

        # Pass 3: Global Validation & GEP-6 Collections
        all_contracts = []
        all_models = []
        all_assumptions = []
        contract_validator = ContractValidator(file_nodes, self.reporter)
        assumption_resolver = AssumptionResolver(file_nodes, self.reporter, contract_validator.resolve_method) if self.formal_files else None
        
        for fpath, fnode in file_nodes.items():
            ast = fnode.syntacticRoot
            for c in ast.contracts:
                cases = list(c.behaviors.values()) if isinstance(c.behaviors, dict) else c.behaviors
                if VersionResolver.is_version_12(ast, global_version):
                    contract_validator.validate(c, fnode, cases)
                res_c = ResolvedContractNode(
                    self._get_range(c, fpath), c.name, cases, c.inputs, c.output,
                    c.idempotent, c.version, c.hasBehaviors,
                )
                res_c.annotations = self.annotation_resolver.resolve(getattr(c, "annotations", []), ScopeEnum.COMPONENT)
                if self.cpc:
                    self.symbol_table.enter_scope(fnode.namespace)
                    try:
                        res_c.cpc_fields = {
                            "parameters": [parameter.to_dict() for parameter in self._res_params(c.inputs, fpath)],
                            "resultType": self._res_type_expr(c.output, fpath).to_dict() if c.output else None,
                        }
                    finally:
                        self.symbol_table.exit_scope()
                all_contracts.append(res_c)
            for m in ast.models:
                res_m = ResolvedModelNode(self._get_range(m, fpath), m.name, getattr(m, 'fields', []), m.verifies)
                res_m.annotations = self.annotation_resolver.resolve(getattr(m, "annotations", []), ScopeEnum.COMPONENT)
                if self.cpc:
                    res_m.cpc_fields = {"modelType": m.type, "modelFile": m.file, "assumptions": m.assumptions}
                all_models.append(res_m)
            for a in ast.assumptions:
                res_a = ResolvedAssumptionNode(self._get_range(a, fpath), a.name, a.consequence, affected=getattr(a, 'affects', []))
                res_a.annotations = self.annotation_resolver.resolve(getattr(a, "annotations", []), ScopeEnum.COMPONENT)
                if fpath in self.formal_files and a.affects:
                    res_a.cpc_fields = {"affectedTargets": assumption_resolver.resolve(a, fnode)}
                all_assumptions.append(res_a)

        contract_validator.validate_imports(global_version)

        all_flows = [s.nodeLink for s in self.symbol_table.global_scope.symbols.values() if s and s.kind == SymbolKind.Flow and s.nodeLink]
        all_decs = [s.nodeLink for s in self.symbol_table.global_scope.symbols.values() if s and s.kind == SymbolKind.Decision and s.nodeLink]
        all_comps = [s.nodeLink for s in self.symbol_table.global_scope.symbols.values() if s and s.kind == SymbolKind.Component and s.nodeLink]
        
        for f in all_flows:
            for c in all_comps:
                if f and c and hasattr(c, 'methods') and f.name in c.methods:
                    # AC-X-SEMAST-004-06: Only compare if they are in the same namespace
                    f_ns = f.fqn.rsplit('.', 1)[0] if '.' in f.fqn else "global"
                    c_ns = c.fqn.rsplit('.', 1)[0] if '.' in c.fqn else "global"
                    if f_ns != c_ns:
                        continue
                        
                    m = c.methods[f.name]
                    if not self._signatures_match(f, m):
                        error = SemanticError(
                            f"SignatureMismatch: Flow '{f.name}' signature doesn't match component method in '{c.name}'",
                            f.sourceMap, code="SignatureMismatch",
                        )
                        if not self.cpc:
                            raise error
                        self._report_flow_error(error)

        for d in all_decs:
            if d:
                self.decision_resolver.resolve(d)
        self.decision_resolver.detect_conflicts()

        # Constraints - use metadata from directives
        all_constraints = []
        for fnode in file_nodes.values():
            if not fnode or not fnode.syntacticRoot: continue
            for c_ast in fnode.syntacticRoot.constraints:
                # Resolve constraint to semantic node, preserving kind (Constraint vs Invariant)
                kind_override = getattr(c_ast, 'kind', 'ResolvedConstraint') or 'ResolvedConstraint'
                # Map AST kinds to semantic kinds
                if kind_override == 'Invariant':
                    kind_override = 'Invariant'
                res_c = ResolvedConstraintNode(SourceRange(fnode.filePath, c_ast.line, c_ast.column, c_ast.line, c_ast.column), c_ast.text, kind_override=kind_override)
                # Preserve scope and name for LINT-003/006
                res_c.scope = getattr(c_ast, 'scope', None)
                res_c.name = getattr(c_ast, 'name', None)
                if self.cpc:
                    constraint_scope = ScopeEnum.LOCAL if res_c.scope == "LOCAL" else ScopeEnum.GLOBAL
                    res_c.annotations = self.annotation_resolver.resolve(c_ast.annotations, constraint_scope)
                    res_c.cpc_fields = {"scope": res_c.scope, "name": res_c.name}
                all_constraints.append(res_c)
        
        # Build NamespaceNodes for ConstraintValidator/System
        # Collect all unique namespaces from file nodes
        all_ns_names = set()
        for fn in file_nodes.values():
            all_ns_names.add(fn.namespace)
        all_ns_names.add("global")  # Always ensure global is present

        ns_nodes = {}
        for ns_name in all_ns_names:
            prefix = ns_name + "." if ns_name != "global" else ""
            kinds = (SymbolKind.Type, SymbolKind.Component, SymbolKind.Flow, SymbolKind.Strategy, SymbolKind.Decision)
            members = {kind: {} for kind in kinds}
            for symbol in self.symbol_table.global_scope.symbols.values():
                if symbol.kind in members and symbol.name == prefix + symbol.nodeLink.name:
                    members[symbol.kind][symbol.nodeLink.name] = symbol.nodeLink
            source_range = SourceRange("", 0, 0, 0, 0)
            ns_nodes[ns_name] = NamespaceNode(
                source_range, ns_name, members[SymbolKind.Type], members[SymbolKind.Component],
                members[SymbolKind.Flow], members[SymbolKind.Strategy] if self.cpc else {},
                members[SymbolKind.Decision],
            )

        metadata.files = list(file_nodes.values())

        # Determine system version
        # AC-V2-009-02: global_version (CLI flag) is authoritative if provided.
        # AC-V2-009-03: Default to 1.2 if neither flag nor directive provides it.
        effective_version = global_version or "1.2"
        
        # Pass 3b: Collect explicit file versions and check for LINT-013
        self.file_versions = {}
        for fn in file_nodes.values():
            if fn.syntacticRoot:
                fver = VersionResolver.resolve_version(fn.syntacticRoot, cli_version=global_version)
                self.file_versions[fn.filePath] = fver
                
                # LINT-013: Validate version consistency
                v_errors = VersionResolver.validate_version_consistency(fn.syntacticRoot, global_version)
                for v_err in v_errors:
                    self.reporter.report(v_err)

        # Update effective_version based on resolved file versions if not overridden by CLI
        if not global_version:
             # Highest version among all files
             if any(v == "1.2" for v in self.file_versions.values()):
                 effective_version = "1.2"
             else:
                 effective_version = "1.1"
        else:
             effective_version = global_version

        metadata.version = VersionResolver.resolve_metadata_version(asts, cli_version=global_version)
        
        for ns in ns_nodes.values():
            for flow in ns.flows.values():
                # Determine file version for this flow
                flow_file = getattr(flow.sourceMap, "file", "") if flow.sourceMap else ""
                flow_version = self.file_versions.get(flow_file, effective_version)
                self.flow_analyzer.set_version(flow_version)
                try:
                    self.flow_analyzer.check_consistency(flow, formal=flow_file in self.formal_files)
                except SemanticError as error:
                    if flow_file not in self.formal_files:
                        raise
                    self._report_flow_error(error)
        
        # Collect top-level annotations and postconditions
        system_annotations = []
        system_postconditions = []
        for fn in file_nodes.values():
            if fn.syntacticRoot:
                system_annotations.extend(self.annotation_resolver.resolve(fn.syntacticRoot.annotations, ScopeEnum.GLOBAL))
                system_postconditions.extend([e.expression for e in fn.syntacticRoot.ensures])
        
        system = SemanticSystem(
            ns_nodes, all_constraints, metadata, comp_unit,
            contracts=all_contracts,
            models=all_models,
            assumptions=all_assumptions,
            postconditions=system_postconditions
        )
        system.annotations = system_annotations
        if executable:
            system.entrypoint = next(iter(entrypoints.values()), None)
        if self.cpc:
            system.cpc_fields = {
                "postconditions": [
                    {"kind": "ResolvedPostcondition", "expression": condition.expression,
                     **self._node_fields(condition, fnode.filePath, ScopeEnum.GLOBAL)}
                    for fnode in file_nodes.values() for condition in fnode.syntacticRoot.ensures
                ],
                "matches": [
                    self._res_match(match, fnode.filePath).to_dict()
                    for fnode in file_nodes.values() for match in fnode.syntacticRoot.matches
                ],
            }
        
        # Pass 4: Linting Engine (GEP-6)
        linter = LintEngine(self.reporter, version=effective_version)
        linter.file_versions = self.file_versions
        linter.formal_files = self.formal_files
        linter.lint_system(system, cli_version=global_version)
        
        constraint_errors = self.constraint_validator.validate_system(system)
        for msg in constraint_errors:
            self.reporter.report(StructuredSemanticError("CONSTRAINT-ERR", msg, ErrorLevel.ERROR, SourceRange("",0,0,0,0)))

        # Note: We no longer raise SemanticError here for lint violations.
        # The CLI will check the reporter for any errors.
        return system
