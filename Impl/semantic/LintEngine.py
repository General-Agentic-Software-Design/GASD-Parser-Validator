import os
import re
from collections import defaultdict
from typing import List, Dict, Any, Optional, Set
from ..ast.ASTNodes import MatchNode
from .SemanticNodes import ResolvedFlowNode, ScopeEnum, SemanticNodeBase, SemanticSystem, SourceRange
from .SemanticErrorReporter import SemanticErrorReporter, StructuredSemanticError, ErrorLevel
from .VersionResolver import VersionResolver

class LintEngine:
    """
    GASD 1.2 Linting Engine implementing all 13 rules from GEP-6 §9.1.
    Traces: #US-V2-001, #US-V2-009
    """
    def __init__(self, reporter: SemanticErrorReporter, version: str = "1.2"):
        self.reporter = reporter
        self.version = VersionResolver.validation_version(version)
        self.file_versions: Dict[str, str] = {}
        self.formal_files = set()
        self.system: Optional[SemanticSystem] = None

    def _get_version(self, node: Optional[SemanticNodeBase]) -> str:
        """Returns the version for a specific node's source file, or the system default."""
        if node and node.sourceMap and node.sourceMap.file in self.file_versions:
            return self.file_versions[node.sourceMap.file]
        return self.version

    def _get_severity(self, version: str, v12_level: ErrorLevel, v11_level: ErrorLevel) -> ErrorLevel:
        """Determines severity based on the file version."""
        return v12_level if VersionResolver.validation_version(version) == "1.2" else v11_level

    def lint_system(self, system: SemanticSystem, *, cli_version: Optional[str] = None):
        """Runs all LINT rules across the entire semantic system."""
        self.system = system
        
        # Pass 0: Lint the system (top-level properties)
        self.lint_node(system)
        
        # Pass 0b: File-level checks (version placement and authored annotation IDs)
        for fnode in system.metadata.files:
            if not fnode.syntacticRoot: continue
            syntax = fnode.syntacticRoot
            # Unversioned legacy annotations may omit AS unless the caller selects GASD 1.2.
            annotation_version = cli_version or VersionResolver.resolve_declared_version(syntax) or "1.1"
            self._lint_field_annotation_aliases(syntax, fnode.filePath, annotation_version)
            for flow in syntax.flows:
                self._lint_step_annotation_aliases(flow.steps, fnode.filePath, annotation_version)
            
            # US-V2-001: VERSION MUST be first
            if not getattr(syntax, "version_first", True):
                file_ver = self.file_versions.get(fnode.filePath, self.version)
                severity = ErrorLevel.ERROR if file_ver == "1.2" else ErrorLevel.WARNING
                self._report_at("V2-001", "SyntaxError: VERSION directive MUST be the first directive in the file.", 1, 1, fnode.filePath, level=severity)
            
        
        # Pass 2: Node-level linting (Recursive)
        for ns in system.namespaces.values():
            for t in ns.types.values(): self.lint_node(t)
            for c in ns.components.values():
                self.lint_node(c)
                for m in c.methods.values(): self.lint_node(m)
            for f in ns.flows.values(): 
                self._lint_flow(f)
            for d in ns.decisions.values(): self.lint_node(d)
            for s in ns.strategies.values(): self.lint_node(s)
            
        for cnode in system.global_constraints:
            self.lint_node(cnode)

        for contract in system.contracts:
            self.lint_node(contract)
            strict_contract = self._get_version(contract) == "1.2"
            cases = getattr(contract, "cases", [])
            if strict_contract and (not cases or not getattr(contract, "hasBehaviors", True)):
                self._report("LINT-007", f"CONTRACT '{contract.name}' must declare BEHAVIORS with at least one CASE.", contract)
            outcome_types = {"POSTCONDITION", "THROWS"}
            if not strict_contract:
                outcome_types.add("AFTER")
            for case in cases:
                if not any(clause["type"] in outcome_types for clause in case.clauses):
                    self._report_at(
                        "LINT-007",
                        f"CONTRACT CASE '{case.name}' in '{contract.name}' must declare POSTCONDITION or THROWS.",
                        case.line, case.column, contract.sourceMap.file,
                    )

        for ass in system.assumptions:
            self.lint_node(ass)

    def _lint_field_annotation_aliases(self, syntax, file: str, version: str):
        for declaration in syntax.types:
            for field in declaration.fields or ():
                self._lint_authored_annotation_aliases(field, file, version)

    def _lint_step_annotation_aliases(self, steps, file: str, version: str):
        for step in steps:
            self._lint_authored_annotation_aliases(step, file, version)
            self._lint_step_annotation_aliases(getattr(step, "subSteps", None) or (), file, version)
            if isinstance(step, MatchNode):
                for case in step.cases:
                    self._lint_step_annotation_aliases(getattr(case, "steps", ()), file, version)

    def _lint_authored_annotation_aliases(self, node, file: str, version: str):
        for annotation in node.annotations:
            if not annotation.alias:
                line = getattr(annotation, "line", node.line)
                column = getattr(annotation, "column", node.column)
                location = SourceRange(file, line, column, None, None)
                self._report_missing_alias(annotation.name, version, location)

    def _report_missing_alias(self, name: str, version: str, location: SourceRange):
        self.reporter.report(StructuredSemanticError(
            code="LINT-011",
            message=f"Annotation @{name} is missing mandatory 'AS' identifier in GASD 1.2",
            level=self._get_severity(version, ErrorLevel.ERROR, ErrorLevel.INFO),
            location=location,
        ))

    def lint_node(self, node: SemanticNodeBase):
        """Runs node-level LINT rules."""
        version = self._get_version(node)
        aliases: Set[str] = set()
        
        for ann in node.annotations:
            # Trace format validation: identifiers must be alphanumeric with hyphens
            if ann.name == "trace":
                trace_val = ann.arguments.get("value") or ann.arguments.get("id")
                if trace_val and isinstance(trace_val, str):
                    if not re.match(r'^[A-Za-z0-9_ \-./]+$', trace_val):
                        self._report("LINT-003", f"Trace identifier '{trace_val}' must be alphanumeric with hyphens.", node, level=ErrorLevel.ERROR)

            # LINT-011: Annotation without AS identifier (1.2 ERROR, 1.1 Info)
            if not ann.alias:
                self._report_missing_alias(ann.name, version, node.sourceMap)
            else:
                # LINT-010: Identifier collision (1.2 ERROR, 1.1 Error)
                if ann.alias in aliases:
                    self._report("LINT-010", f"Duplicate annotation ID '{ann.alias}' detected on node.", node)
                aliases.add(ann.alias)

            # LINT-004: @retry without @idempotent (1.2 ERROR, 1.1 Warning)
            if ann.name == "retry":
                has_idempotent = any(a.name == "idempotent" for a in node.annotations)
                if not has_idempotent:
                    severity = self._get_severity(version, ErrorLevel.ERROR, ErrorLevel.WARNING)
                    self._report("LINT-004", f"Annotation @retry requires @idempotent on the same node in GASD 1.2.", node, level=severity)

            # LINT-005: @transaction_type without ASSUMPTION (1.2 ERROR, 1.1 Warning)
            # Only fires for environment-dependent types (e.g., ACID requires DB isolation)
            # SAGA is a runtime pattern (compensation) and does not require an ASSUMPTION
            if ann.name == "transaction_type":
                tx_val = ann.arguments.get("t", ann.arguments.get("value", ""))
                _ENV_TX_TYPES = {"ACID", "SERIALIZABLE", "READ_COMMITTED", "REPEATABLE_READ"}
                if isinstance(tx_val, str) and tx_val.upper() in _ENV_TX_TYPES:
                    has_assumption = any(
                        (node is a) or
                        (node.name in a.affected) or
                        (ann.alias and ann.alias in a.affected) or
                        "TX" in a.name or
                        (ann.alias and ann.alias in a.name) or
                        (tx_val.upper() in a.name.upper()) or
                        ann.name in a.name.lower()
                        for a in (self.system.assumptions if self.system else [])
                    )
                    if not has_assumption:
                        severity = self._get_severity(version, ErrorLevel.ERROR, ErrorLevel.WARNING)
                        self._report("LINT-005", f"Annotation @transaction_type must have a corresponding ASSUMPTION in GASD 1.2.", node, level=severity)

            # LINT-012: Environmental dependency without ASSUMPTION (1.2 ERROR, 1.1 Warning)
            # Only fire if the annotation's semantic triple has an environmental component
            # AND the annotation is not already covered by a more specific lint rule
            # Skip annotations where environmental is auxiliary (primary is structural/runtime)
            from .AnnotationRegistry import REGISTRY
            _LINT012_SKIP = {"transaction_type", "retry", "external", "hash", "circuit_breaker"}
            ann_defn = REGISTRY.get(ann.name)
            if ann_defn and ann_defn.triple.environmental and ann.name not in _LINT012_SKIP:
                has_assumption = any(
                    (node is a) or
                    (node.name in a.affected) or
                    (ann.alias and ann.alias in a.affected) or
                    (ann.alias and ann.alias in a.name) or
                    (ann.name in a.name.lower()) or
                    (ann.name.replace('_', ' ') in a.name.lower())
                    for a in (self.system.assumptions if self.system else [])
                )
                if not has_assumption:
                    severity = self._get_severity(version, ErrorLevel.ERROR, ErrorLevel.WARNING)
                    self._report("LINT-012", f"Annotation @{ann.name} has environmental dependencies and requires an ASSUMPTION block in GASD 1.2.", node, level=severity)

        # LINT-003: INVARIANT without scope qualifier (1.2 ERROR, 1.1 Info)
        if node.kind == "Invariant":
            if not getattr(node, "scope", None) or node.scope == ScopeEnum.LOCAL: # Default was LOCAL in 1.1
                 # In 1.2, scope must be explicit
                 pass # Logic handled by parser usually, but linting reinforces
            
            if not getattr(node, "scope", None):
                severity = self._get_severity(version, ErrorLevel.ERROR, ErrorLevel.WARNING)
                self._report("LINT-003", f"INVARIANT '{getattr(node, 'name', 'unnamed')}' is missing mandatory SCOPE (GLOBAL or LOCAL).", node, level=severity)

    def _lint_flow(self, flow: ResolvedFlowNode):
        self.lint_node(flow)
        version = self._get_version(flow)

        self._lint_dependencies(flow)

        # LINT-001: ACHIEVE without POSTCONDITION (1.2 ERROR, 1.1 Warning)
        for step in flow.pipeline:
            if step.operation == "ACHIEVE":
                has_post = bool(step.postconditions) or any(
                    child.operation in {"ENSURE", "POSTCONDITION"} for child in step.subSteps
                )
                if not has_post:
                    severity = self._get_severity(version, ErrorLevel.ERROR, ErrorLevel.WARNING)
                    self._report("LINT-001", f"ACHIEVE step is missing mandatory POSTCONDITION (ENSURE) in GASD {version}.", step, level=severity)

    def _lint_dependencies(self, flow):
        scopes = {}

        def walk(steps, scope=()):
            for step in steps:
                scopes[step] = scope
                yield step
                if step.operation == "IF":
                    then_steps, else_steps = step.if_branches()
                    yield from walk(then_steps, (*scope, (step, "then")))
                    yield from walk(else_steps, (*scope, (step, "else")))
                else:
                    yield from walk(step.subSteps, (*scope, (step, "body")))
                for name, recovery in (("error", step.errorPath), ("otherwise", step.otherwisePath)):
                    if recovery is not None:
                        yield from walk([recovery], (*scope, (step, name)))

        steps = list(walk(flow.pipeline))
        numbered = defaultdict(list)
        named = {}
        for step in steps:
            fields = getattr(step, "cpc_fields", {})
            if step.stepNumber is not None and not fields.get("inferredStepNumber"):
                numbered[str(step.stepNumber)].append(step)
            elif fields.get("stepId"):
                named[fields["stepId"].rstrip(".:")] = step
            named[step.id] = step
            target = getattr(step.targetExpression, "value", None)
            if target:
                named[str(target)] = step

        graph = {step: [] for step in steps}
        for step in steps:
            references = step.dependencyReferences
            for index, dep_id in enumerate(step.dependsOn):
                reference = references[index] if index < len(references) else None
                location = step.sourceMap
                if reference is not None:
                    location = SourceRange(location.file, reference.line, reference.column,
                                           reference.endLine, reference.endColumn)
                    candidates = numbered.get(str(reference.number), ())
                else:
                    candidates = numbered.get(dep_id, ())

                if len(candidates) > 1:
                    declarations = ", ".join(
                        f"line {candidate.sourceMap.startLine} (column {candidate.sourceMap.startCol})"
                        for candidate in candidates
                    )
                    self.reporter.report(StructuredSemanticError(
                        "AmbiguousStepDependency",
                        f"DEPENDS_ON STEP {dep_id} matches multiple declarations in FLOW '{flow.name}' at {declarations}.",
                        ErrorLevel.ERROR, location,
                    ))
                    continue

                target = candidates[0] if candidates else None
                if target is None and (reference is None or reference.number is None):
                    target = named.get(dep_id.strip("'\""))
                if target is None:
                    self.reporter.report(StructuredSemanticError(
                        "LINT-008", f"DEPENDS_ON references non-existent step '{dep_id}'", ErrorLevel.ERROR, location,
                    ))
                    continue
                if reference is not None and reference.number is not None and flow.sourceMap.file in self.formal_files:
                    target_scope = scopes[target]
                    if scopes[step][:len(target_scope)] != target_scope:
                        self.reporter.report(StructuredSemanticError(
                            "UnavailableStepDependency",
                            f"DEPENDS_ON STEP {dep_id} cannot reach its producer in another branch "
                            f"at line {target.sourceMap.startLine}, column {target.sourceMap.startCol}.",
                            ErrorLevel.ERROR, location,
                        ))
                        continue
                    step.cpc_fields.setdefault("dependencyNodes", []).append({
                        "kind": "StepReference", "stepNumber": reference.number,
                        "symbolId": target.id, "sourceMap": location.to_dict(),
                    })
                graph[step].append(target)

        # Circular check (LINT-009)
        visited, stack = set(), set()

        def has_cycle(step):
            visited.add(step)
            stack.add(step)
            for neighbor in graph[step]:
                if neighbor in stack or (neighbor not in visited and has_cycle(neighbor)):
                    return True
            stack.remove(step)
            return False

        for step in steps:
            if step not in visited and has_cycle(step):
                self._report("LINT-009", f"Circular dependency detected in FLOW '{flow.name}'", flow)
                break

    def _report(self, code: str, message: str, node: SemanticNodeBase, level: ErrorLevel = ErrorLevel.ERROR):
        self.reporter.report(StructuredSemanticError(
            code=code, message=message, level=level, location=node.sourceMap
        ))

    def _report_at(self, code: str, message: str, line: int, col: int, file: str, level: ErrorLevel = ErrorLevel.ERROR):
        self.reporter.report(StructuredSemanticError(
            code=code, message=message, level=level, location=SourceRange(file, line, col, line, col)
        ))
