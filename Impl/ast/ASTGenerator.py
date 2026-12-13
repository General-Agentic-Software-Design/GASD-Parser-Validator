from ast import literal_eval
from dataclasses import asdict, replace
import re

from antlr4.Token import Token
from .ASTNodes import *
from .StepExpressions import (
    StepExpression, expression_span, read_arguments, read_expression, read_postcondition, read_predicate,
)
from ..parser.ParseTreeAPI import parse_fragment
from ..parser.generated.grammar.GASDParser import GASDParser
from ..parser.generated.grammar.GASDParserVisitor import GASDParserVisitor

class ASTGenerator(GASDParserVisitor):
    def __init__(self, source_file="unknown", *, cpc=False):
        self.source_file = source_file
        self.pending_annotations = []
        self.cpc = cpc

    def visit(self, tree):
        # type_name = type(tree).__name__
        # print(f"!!!! DEBUG: visit() for {type_name} !!!!")
        return super().visit(tree)

    def _get_loc(self, ctx):
        return {
            "line": ctx.start.line,
            "column": ctx.start.column,
            "sourceFile": self.source_file
        }

    def _get_span(self, ctx, *, stop=None):
        span = expression_span(ctx, self._get_loc, stop=stop)
        span["endLine"] = span.pop("end_line")
        span["endColumn"] = span.pop("end_column")
        return span

    def _read_step_expression(self, ctx):
        return read_expression(ctx, self._get_loc, self._step_result_reference)

    def visitGasd_file(self, ctx: GASDParser.Gasd_fileContext):
        
        directives = []
        decisions = []
        types = []
        components = []
        flows = []
        strategies = []
        constraints = []
        contracts = []
        models = []
        assumptions = []
        questions = []
        approvals = []
        todos = []
        reviews = []
        ensures = []
        matches = []
        version = None # Default to None to allow pipeline to determine default

        first_directive_seen = False
        version_first = True
        header_sections = []
        
        for section in ctx.section():
            node = self.visit(section)
            if not node: continue
            
            is_version = isinstance(node, str) and getattr(section, 'version_dir', None) and section.version_dir()
            
            if is_version:
                version = node
                if first_directive_seen:
                    version_first = False
            elif len(header_sections) < 2:
                header_sections.append((section.start.text, section.start.line, section.start.column))
            
            # Any non-annotation, non-comment section counts as a directive/construct
            if node and not is_version and not isinstance(node, list):
                first_directive_seen = True

            if not node: continue
            
            if is_version:
                pass # Already handled
            elif isinstance(node, Directive): directives.append(node)
            elif isinstance(node, Decision): decisions.append(node)
            elif isinstance(node, TypeDefinition): types.append(node)
            elif isinstance(node, ComponentDefinition): components.append(node)
            elif isinstance(node, FlowDefinition): flows.append(node)
            elif isinstance(node, StrategyDefinition): strategies.append(node)
            elif isinstance(node, ConstraintNode): constraints.append(node)
            elif isinstance(node, QuestionNode): questions.append(node)
            elif isinstance(node, ApprovalNode): approvals.append(node)
            elif isinstance(node, TodoNode): todos.append(node)
            elif isinstance(node, ReviewNode): reviews.append(node)
            elif isinstance(node, EnsureNode): ensures.append(node)
            elif isinstance(node, MatchNode): matches.append(node)
            elif isinstance(node, ContractDefinition): contracts.append(node)
            elif isinstance(node, ModelDefinition): models.append(node)
            elif isinstance(node, AssumptionDefinition): assumptions.append(node)
            elif isinstance(node, list) and len(node) > 0:
                if isinstance(node[0], str) and node[0] == "POSTCONDITION":
                    for pc in node[1:]:
                        ensures.append(EnsureNode(expression=pc, **self._get_loc(section)))
                elif isinstance(node[0], Annotation):
                    self.pending_annotations.extend(node)

        # Set GASDFile line to 1 (file root always starts at line 1)
        res_file = GASDFile(
            version=version,
            version_first=version_first,
            line=1,
            column=0,
            directives=directives,
            decisions=decisions,
            types=types,
            components=components,
            flows=flows,
            strategies=strategies,
            constraints=constraints,
            questions=questions,
            approvals=approvals,
            todos=todos,
            reviews=reviews,
            ensures=ensures,
            matches=matches,
            contracts=contracts,
            models=models,
            assumptions=assumptions,
            sourceFile=self.source_file
        )
        res_file.annotations = self.pending_annotations
        res_file.header_sections = header_sections
        self.pending_annotations = []
        if self.cpc:
            res_file.cpc_annotation_positions = self._annotation_positions(ctx)
        return res_file

    def _annotation_positions(self, ctx):
        if isinstance(ctx, GASDParser.AnnotationContext):
            yield ctx.start.line, ctx.start.column
        for child in getattr(ctx, "children", None) or ():
            yield from self._annotation_positions(child)

    def visitSection(self, ctx: GASDParser.SectionContext):
        # We need an explicit visitSection because 'section : annotations NEWLINE'
        # would otherwise return the result of NEWLINE (None) instead of the annotations.
        for i in range(ctx.getChildCount()):
            child = ctx.getChild(i)
            # Skip terminal nodes like NEWLINE
            from antlr4.tree.Tree import TerminalNodeImpl
            if not isinstance(child, TerminalNodeImpl):
                return self.visit(child)
        return None

    def visitEnsure_stmt(self, ctx: GASDParser.Ensure_stmtContext):
        result = EnsureNode(expression=ctx.STRING_LITERAL().getText().strip('"'), **self._get_loc(ctx))
        if self.cpc:
            result.annotations = self._visit_anns(ctx.annotations())
        return result

    def visitMatch_section(self, ctx: GASDParser.Match_sectionContext):
        return self.visit(ctx.match_expr())

    def visitContext_dir(self, ctx: GASDParser.Context_dirContext):
        return Directive(directiveType="CONTEXT", values=[v.getText() for v in ctx.value_list().value()], **self._get_loc(ctx))

    def visitVersion_dir(self, ctx: GASDParser.Version_dirContext):
        return ctx.getChild(1).getText().strip('"')

    def visitValue(self, ctx: GASDParser.ValueContext):
        return ctx.getText()
    def visitVersion_dir(self, ctx: GASDParser.Version_dirContext):
        v = ctx.version_number().getText() if ctx.version_number() else ctx.STRING_LITERAL().getText().strip('"')
        return v # visitGasd_file handles this return as a version string

    def visitContext_dir(self, ctx: GASDParser.Context_dirContext):
        return Directive(directiveType="CONTEXT", values=[v.getText() for v in ctx.value_list().value()], **self._get_loc(ctx))

    def visitTarget_dir(self, ctx: GASDParser.Target_dirContext):
        return Directive(directiveType="TARGET", values=[v.getText() for v in ctx.value_list().value()], **self._get_loc(ctx))

    def visitTrace_dir(self, ctx: GASDParser.Trace_dirContext):
        return Directive(directiveType="TRACE", values=[v.getText() for v in ctx.value_list().value()], **self._get_loc(ctx))

    def visitNamespace_stmt(self, ctx: GASDParser.Namespace_stmtContext):
        val = ctx.STRING_LITERAL().getText().strip('"\'') if ctx.STRING_LITERAL() else "unknown"
        return Directive(directiveType="NAMESPACE", values=[val], **self._get_loc(ctx))

    def visitImport_stmt(self, ctx: GASDParser.Import_stmtContext):
        val = ctx.STRING_LITERAL().getText().strip('"\'') if ctx.STRING_LITERAL() else "unknown"
        alias = ctx.soft_id().getText() if ctx.soft_id() else None
        return Directive(directiveType="IMPORT", values=[val], alias=alias, **self._get_loc(ctx))

    def visitEntrypoint_stmt(self, ctx: GASDParser.Entrypoint_stmtContext):
        return Directive(directiveType="ENTRYPOINT", values=[ctx.soft_id().getText()], **self._get_loc(ctx))

    def visitDecision_blk(self, ctx: GASDParser.Decision_blkContext):
        loc = self._get_loc(ctx)
        sl = ctx.STRING_LITERAL()
        name = sl[0].getText().strip('"') if len(sl) > 0 else "Unknown"
        chosen = sl[1].getText().strip('"') if len(sl) > 1 else ""
        
        # Handle RATIONALE correctly based on RATIONALE_KW presence
        rationale = None
        if ctx.RATIONALE_KW():
            # If RATIONALE_KW exists, it must be the 3rd STRING_LITERAL (index 2)
            # because the 1st is name and 2nd is chosen.
            rationale = sl[2].getText().strip('"') if len(sl) > 2 else None
        
        alternatives = []
        if ctx.ALTERNATIVES_KW():
            # Find the list literal following ALTERNATIVES
            idx = -1
            for i in range(ctx.getChildCount()):
                if ctx.getChild(i).getText() == "ALTERNATIVES":
                    # Check if next child or next-next is list_literal
                    for j in range(i+1, min(i+4, ctx.getChildCount())):
                        child = ctx.getChild(j)
                        if isinstance(child, GASDParser.List_literalContext):
                            idx = j
                            break
                    if idx != -1: break
            if idx != -1:
                alt_node = ctx.getChild(idx)
                alternatives = [v.getText().strip('"') for v in alt_node.value()]
                if "*" in alt_node.getText():
                    alternatives.append("*")

        affects = []
        if ctx.AFFECTS_KW():
            # Find the list literal following AFFECTS
            idx = -1
            for i in range(ctx.getChildCount()):
                if ctx.getChild(i).getText() == "AFFECTS":
                    for j in range(i+1, min(i+4, ctx.getChildCount())):
                        child = ctx.getChild(j)
                        if isinstance(child, GASDParser.List_literalContext):
                            idx = j
                            break
                    if idx != -1: break
            if idx != -1:
                affects_node = ctx.getChild(idx)
                affects = [v.getText().strip('"') for v in affects_node.value()]
                if "*" in affects_node.getText():
                    affects.append("*")

        decision = Decision(name=name, chosen=chosen, rationale=rationale, alternatives=alternatives, affects=affects, **loc)
        if self.cpc:
            decision.annotations = self.pending_annotations + self._visit_anns(ctx.annotations())
            decision.affectRanges = [self._get_span(v) for v in affects_node.value()] if affects else []
            self.pending_annotations = []
        return decision

    def visitType_def(self, ctx: GASDParser.Type_defContext):
        loc = self._get_loc(ctx)
        name = ctx.soft_id().getText() if ctx.soft_id() else "Anonymous"
        anns = self.pending_annotations + self._visit_anns(ctx.annotations())
        self.pending_annotations = []
        fields = []
        # Process indented block (type_body_item)
        if hasattr(ctx, 'type_body_item') and ctx.type_body_item():
            for tbi in ctx.type_body_item():
                if tbi.field_def():
                    fields.append(self.visit(tbi.field_def()))
                elif tbi.annotations():
                    self.pending_annotations += self._visit_anns(tbi.annotations())
        
        # Process inline field (field_def)
        fd_ctx = ctx.field_def()
        if fd_ctx:
            if isinstance(fd_ctx, list):
                fields.extend([self.visit(f) for f in fd_ctx])
            else:
                fields.append(self.visit(fd_ctx))
        
        # Detect enum: ENUM_KW lives in the inline type_expr child, not in type_def itself
        is_enum = False
        if ctx.type_expr():
            te_ctx = ctx.type_expr()
            if hasattr(te_ctx, 'ENUM_KW') and te_ctx.ENUM_KW():
                is_enum = True
        result = TypeDefinition(name=name, fields=fields, isEnum=is_enum, annotations=anns, **loc)
        if self.cpc:
            result.definition = self.visit(ctx.type_expr()) if ctx.type_expr() else None
        return result

    def visitField_def(self, ctx: GASDParser.Field_defContext):
        loc = self._get_loc(ctx)
        name = ctx.soft_id().getText() if ctx.soft_id() else "Anonymous"
        anns = self.pending_annotations + self._visit_anns(ctx.annotations())
        anns.extend(self.visit(annotation) for annotation in ctx.annotation())
        self.pending_annotations = []
        type_expr = self.visit(ctx.type_expr()) if ctx.type_expr() else TypeExpression(baseType="Unknown", **loc)
        result = FieldDefinition(name=name, type=type_expr, annotations=anns, **loc)
        if self.cpc:
            result.alias = ctx.alias_val().getText().strip('"\'') if ctx.alias_val() else None
        return result

    # === Labeled Type Expression Visitors ===

    def visitGenericType(self, ctx: GASDParser.GenericTypeContext):
        loc = self._get_span(ctx) if self.cpc else self._get_loc(ctx)
        segments = [id.getText() for id in ctx.soft_id() if id]
        base = ".".join(segments)
        args = [self.visit(a) for a in ctx.type_expr() if a]
        
        is_optional = base == "Optional"
        return TypeExpression(baseType=base, genericArgs=args, isOptional=is_optional, **loc)

    def visitRecordType(self, ctx: GASDParser.RecordTypeContext):
        loc = self._get_loc(ctx)
        fields = self.visit(ctx.param_list()) if ctx.param_list() else []
        result = TypeExpression(baseType="Record", genericArgs=[field.type for field in fields], **loc)
        if self.cpc:
            result.recordFields = fields
        return result

    def visitEnumType(self, ctx: GASDParser.EnumTypeContext):
        loc = self._get_loc(ctx)
        values = []
        for i in range(ctx.getChildCount()):
            child = ctx.getChild(i)
            if isinstance(child, GASDParser.Soft_idContext):
                values.append(child.getText())
            elif hasattr(child, 'getSymbol') and child.getSymbol().type == GASDParser.STRING_LITERAL:
                values.append(child.getText())
        return TypeExpression(baseType="Enum", enumValues=values, **loc)

    def visitOptionalType(self, ctx: GASDParser.OptionalTypeContext):
        loc = self._get_span(ctx) if self.cpc else self._get_loc(ctx)
        inner = self.visit(ctx.type_expr())
        if inner:
            result = replace(inner, isOptional=True, **loc)
            if self.cpc and hasattr(inner, "recordFields"):
                result.recordFields = inner.recordFields
            return result
        return TypeExpression(baseType="Any", isOptional=True, **loc)

    def visitSimpleType(self, ctx: GASDParser.SimpleTypeContext):
        loc = self._get_span(ctx) if self.cpc else self._get_loc(ctx)
        segments = [id.getText() for id in ctx.soft_id() if id]
        base = ".".join(segments)
        if hasattr(ctx, 'STRING_LITERAL') and ctx.STRING_LITERAL():
            return TypeExpression(baseType="literal", literalValue=ctx.STRING_LITERAL().getText(), **loc)
        return TypeExpression(baseType=base, **loc)

    def visitIntType(self, ctx: GASDParser.IntTypeContext):
        loc = self._get_loc(ctx)
        return TypeExpression(baseType="literal", literalValue=ctx.INTEGER().getText(), **loc)

    def visitFloatType(self, ctx: GASDParser.FloatTypeContext):
        loc = self._get_loc(ctx)
        return TypeExpression(baseType="literal", literalValue=ctx.FLOAT_LITERAL().getText(), **loc)

    # Fallback for the rule itself if needed
    def visitType_expr(self, ctx: GASDParser.Type_exprContext):
        return self.visitChildren(ctx)

    def visitComponent_def(self, ctx: GASDParser.Component_defContext):
        loc = self._get_loc(ctx)
        name = ctx.soft_id().getText()
        
        v_anns = self._visit_anns(ctx.annotations()) if ctx.annotations() else []
        anns = self.pending_annotations + v_anns
        self.pending_annotations = []
        
        # Use a temporary holder for the component data
        self._current_component = {
            "pattern": None,
            "dependencies": [],
            "methods": [],
            "fields": [],
            "interfaces": [],
        }
        
        for item in ctx.component_body_item():
            self.visit(item)
            
            
        res = ComponentDefinition(
            name=name, 
            pattern=self._current_component["pattern"],
            methods=self._current_component["methods"],
            dependencies=self._current_component["dependencies"],
            annotations=anns,
            **loc
        )
        if self.cpc:
            res.fields = self._current_component["fields"]
            res.interfaces = self._current_component["interfaces"]
            res.dependencyRanges = self._current_component.get("dependencyRanges", [])
            res.annotations.extend(self.pending_annotations)
        self.pending_annotations = []
        del self._current_component
        return res

    def visitComponent_body_item(self, ctx: GASDParser.Component_body_itemContext):
        if ctx.PATTERN_KW():
            val = ctx.getChild(2).getText().strip('"')
            self._current_component["pattern"] = val
        elif ctx.DEPENDENCIES_KW():
            list_node = ctx.list_literal()
            self._current_component["dependencies"] = [v.getText().strip('"') for v in list_node.value()]
            if self.cpc:
                self._current_component["dependencyRanges"] = [self._get_span(v) for v in list_node.value()]
            if "*" in list_node.getText():
                self._current_component["dependencies"].append("*")
        elif ctx.INTERFACE_KW():
            if self.cpc:
                methods, fields = [], []
                for child in ctx.children:
                    if isinstance(child, GASDParser.Method_sigContext):
                        methods.append(self.visit(child))
                    elif isinstance(child, GASDParser.Field_defContext):
                        fields.append(self.visit(child))
                    elif isinstance(child, GASDParser.AnnotationsContext):
                        self.pending_annotations.extend(self._visit_anns(child))
                self._current_component["methods"].extend(methods)
                self._current_component["fields"].extend(fields)
                self._current_component["interfaces"].append({
                    **self._get_loc(ctx), "kind": "Interface",
                    "operations": [method.name for method in methods], "fields": [field.name for field in fields],
                })
            else:
                for method in ctx.method_sig():
                    self._current_component["methods"].append(self.visit(method))
        elif self.cpc and ctx.annotations():
            self.pending_annotations.extend(self._visit_anns(ctx.annotations()))
        return None
    def visitMethod_sig(self, ctx: GASDParser.Method_sigContext):
        loc = self._get_loc(ctx)
        name = ctx.soft_id().getText()
        anns = self.pending_annotations + self._visit_anns(ctx.annotations())
        self.pending_annotations = []
        params = self.visit(ctx.param_list()) if ctx.param_list() else []
        ret = self.visit(ctx.type_expr()) if ctx.type_expr() else None
        return MethodSignature(name=name, parameters=params, returnType=ret, annotations=anns, **loc)

    def visitParam_list(self, ctx: GASDParser.Param_listContext):
        return [self.visit(p) for p in ctx.param()]

    def visitParam(self, ctx: GASDParser.ParamContext):
        loc = self._get_loc(ctx)
        name = ctx.soft_id().getText()
        t = self.visit(ctx.type_expr()) if ctx.type_expr() else TypeExpression(baseType="Any")
        anns = self._visit_anns(ctx.annotations())
        return Parameter(name=name, type=t, annotations=anns, typeDeclared=ctx.type_expr() is not None, **loc)

    def visitFlow_def(self, ctx: GASDParser.Flow_defContext):
        loc = self._get_loc(ctx)
        name = ctx.soft_id().getText() if ctx.soft_id() else "Anonymous"
        
        anns = self.pending_annotations + self._visit_anns(ctx.annotations())
        self.pending_annotations = []
        
        params = self.visit(ctx.param_list()) if ctx.param_list() else []
        ret = self.visit(ctx.type_expr()) if ctx.type_expr() else None
        
        steps = []
        # Visit children to find flow_steps, match_exprs, etc.
        for i in range(ctx.getChildCount()):
            child = ctx.getChild(i)
            if (self.cpc and not steps and isinstance(child, GASDParser.Flow_stepContext)
                    and isinstance(child.getChild(0), GASDParser.AnnotationsContext) and not child.internal_block()):
                anns.extend(self.visit(child.annotations()))
                continue
            if isinstance(child, (GASDParser.Flow_stepContext, GASDParser.Field_defContext, GASDParser.Match_exprContext)):
                res = self.visit(child)
                if res:
                    steps.append(res)
                    
        return FlowDefinition(name=name, parameters=params, steps=steps, returnType=ret, annotations=anns, **loc)
    def visitFlow_step(self, ctx: GASDParser.Flow_stepContext):
        loc = self._get_loc(ctx)
        own_annotations = []
        
        if hasattr(ctx, 'annotations') and ctx.annotations():
            anns = self.visit(ctx.annotations())
            if anns:
                if self.cpc:
                    own_annotations = anns
                else:
                    self.pending_annotations.extend(anns)
        
        step_num = None
        step_id_ctx = None
        
        if hasattr(ctx, 'step_id'):
            step_id_val = ctx.step_id()
            if isinstance(step_id_val, list):
                if len(step_id_val) > 0:
                    step_id_ctx = step_id_val[0]
            else:
                step_id_ctx = step_id_val
                
        if step_id_ctx:
            number = step_id_ctx.STEP_NUM() or step_id_ctx.INTEGER()
            if number is not None:
                try:
                    step_num = int(number.getText().rstrip("."))
                except ValueError:
                    pass
        
        main_op = None
        if ctx.control_flow():
            main_op = self.visit(ctx.control_flow())
        elif ctx.action():
            main_op = self.visit(ctx.action())
        elif ctx.match_expr():
            main_op = self.visit(ctx.match_expr())
            
        references = self._step_dependencies(ctx.depends_clause())
        if ctx.internal_block():
            for statement in ctx.internal_block().depends_stmt():
                references.extend(self._step_dependencies(statement.depends_clause(), block=True))

        res = None
        if isinstance(main_op, (MatchNode, EnsureNode)):
            res = main_op
        elif main_op:
            # Op is a dict from visitAction or visitControl_flow
            res = self._action_step(
                main_op,
                loc,
                stepNumber=step_num,
                postconditions=main_op.get("postconditions", []),
                timeout=main_op.get("timeout"),
                asBinding=main_op.get("asBinding"),
                typePath=main_op.get("typePath"),
                subSteps=main_op.get("subSteps", []),
            )
        else:
            # Actionless step (only step_id or internal_block)
            res = FlowStepNode(
                stepNumber=step_num,
                action="",
                target="",
                **loc
            )

        res.dependsOn = [reference.target for reference in references]
        res.dependencyReferences = references
        if self.cpc:
            res.stepNumber = step_num
            res.annotations = sorted(
                own_annotations + (main_op.get("annotations", []) if isinstance(main_op, dict) else []),
                key=lambda annotation: (annotation.line, annotation.column),
            )
            res.stepId = step_id_ctx.getText() if step_id_ctx else None
        if isinstance(res, FlowStepNode):
            res.malformedPostcondition = (step_id_ctx is not None
                                          and step_id_ctx.start.type == GASDParser.POSTCONDITION_KW)
            conditions = [item.postcondition_expr() for item in ctx.inline_postcondition()]
            if ctx.internal_block():
                conditions.extend(condition for statement in ctx.internal_block().postcondition_stmt()
                                  for condition in statement.postcondition_expr())
            res.postconditionSyntax = [
                read_postcondition(condition, self._get_loc, self.visit, self._step_result_reference)
                for condition in conditions
            ]
            res.postconditions = [
                syntax.text if syntax.kind == "Is" else authored.getText()
                for syntax, authored in zip(res.postconditionSyntax, conditions)
            ]
            res.resultTypeAssertions = [
                condition.asserted_type for condition in res.postconditionSyntax
                if condition.kind == "Is" and condition.operands[0].kind == "Reference"
                and condition.operands[0].value == "result"
            ]
            if self.cpc:
                res.postconditionNodes = [
                    self._cpc_condition(condition, syntax)
                    for condition, syntax in zip(conditions, res.postconditionSyntax)
                ]
        # Handle internal_block content for properties and nested steps
        if ctx.internal_block():
            block_items = self.visit(ctx.internal_block())
            for item in block_items:
                if isinstance(item, list) and len(item) > 0 and isinstance(item[0], str) and item[0] == "TIMEOUT":
                    res.timeout = item[1]
                elif self.cpc and getattr(item, "action", None) == "ANNOTATION":
                    res.annotations.extend(item.annotations)
                elif isinstance(item, FlowStepNode) or (self.cpc and isinstance(item, MatchNode)):
                    if getattr(res, 'subSteps', None) is None: res.subSteps = []
                    res.subSteps.append(item)

        if self.pending_annotations and res:
            res.annotations = self.pending_annotations
            self.pending_annotations = []
            
        if res and getattr(res, 'action', None) == "" and len(getattr(res, 'annotations', [])) > 0 and getattr(res, 'stepNumber', None) is None:
            res.action = "ANNOTATION"
            
        return res

    def visitInternal_block(self, ctx: GASDParser.Internal_blockContext):
        items = []
        for i in range(ctx.getChildCount()):
            child = ctx.getChild(i)
            if self.cpc and isinstance(child, GASDParser.On_error_clauseContext):
                items.append(self._cpc_action_step(child.action(), "ON_ERROR"))
            elif (self.cpc and isinstance(child, GASDParser.Match_exprContext)) or isinstance(
                    child, (GASDParser.Flow_stepContext, GASDParser.Step_propertyContext,
                                 GASDParser.Otherwise_stmtContext,
                                 GASDParser.Timeout_stmtContext)):
                res = self.visit(child)
                if res:
                    if self.cpc and (getattr(res, "action", None) == "ON_ERROR" or (
                        getattr(res, "stepId", None) == "ON_ERROR:" and not res.action
                    )):
                        res.action = "ON_ERROR"
                        res.branch = "ON_ERROR"
                        res.stepId = None
                    items.append(res)
        return items

    def _step_dependencies(self, clause, *, block=False):
        references = []
        if clause is not None:
            for reference in clause.step_ref():
                token = reference.stop
                target = token.text.strip("'") if block else token.text
                number = int(token.text.rstrip(".")) if token.type in (GASDParser.INTEGER, GASDParser.STEP_NUM) else None
                span = expression_span(reference, self._get_loc)
                references.append(StepDependency(
                    target, number, span["line"], span["column"], span["end_line"], span["end_column"],
                ))
        return references

    def visitPostcondition_stmt(self, ctx: GASDParser.Postcondition_stmtContext):
        pcs = [pe.getText() for pe in ctx.postcondition_expr()]
        return ["POSTCONDITION"] + pcs

    def _cpc_condition(self, ctx, syntax):
        def expression(node):
            left, right = getattr(node, "left", None), getattr(node, "right", None)
            if left is not None and right is not None:
                return {
                    "operator": node.getChild(1).getText(),
                    "left": expression(left),
                    "right": expression(right),
                }
            return {"value": node.getText()}

        authored = {"value": syntax.text} if syntax.kind == "Is" else expression(ctx.expr())
        return {**self._get_loc(ctx), "kind": "Postcondition", "expression": authored}

    def _cpc_annotations(self, ctx):
        if isinstance(ctx, GASDParser.AnnotationContext):
            return [self.visit(ctx)]
        if isinstance(ctx, (GASDParser.Flow_stepContext, GASDParser.Internal_blockContext)):
            return []
        return [
            annotation
            for child in getattr(ctx, "children", None) or ()
            for annotation in self._cpc_annotations(child)
        ]

    def _action_step(self, action, location, **fields):
        step = FlowStepNode(
            action=action["action"], target=action["target"], stepReference=action.get("stepReference"),
            **fields, **location,
        )
        self._copy_action_syntax(step, action)
        return step

    @staticmethod
    def _copy_action_syntax(step, action):
        for name in ("createdType", "validatedType", "targetSyntax", "valueSyntax", "destinationSyntax",
                     "permissiveAction", "proseCreate"):
            if name in action:
                setattr(step, name, action[name])

    def _cpc_action_step(self, ctx, branch=None):
        action = self.visit(ctx)
        step = self._action_step(action, self._get_loc(ctx), annotations=action["annotations"],
                                 asBinding=action.get("asBinding"), typePath=action.get("typePath"))
        step.branch = branch
        return step

    def visitTimeout_stmt(self, ctx: GASDParser.Timeout_stmtContext):
        return ["TIMEOUT", ctx.duration_literal().getText()]

    def visitMatch_expr(self, ctx: GASDParser.Match_exprContext):
        loc = self._get_loc(ctx)
        if ctx.expr():
            expr_text = ctx.expr().getText()
        else:
            expr_text = " ".join([id.getText() for id in ctx.soft_id()])
        cases = [self.visit(c) for c in ctx.match_case()]
        node = MatchNode(expression=expr_text, cases=cases, **loc)
        node.permissiveSubject = ctx.expr() is None
        if self.cpc and ctx.expr() is not None:
            node.targetSyntax = self._read_step_expression(ctx.expr())
        return node

    def visitMatch_case(self, ctx: GASDParser.Match_caseContext):
        if self.cpc:
            patterns = [pattern.getText() for pattern in ctx.match_pattern()] or ["DEFAULT"]
            if ctx.match_case_block_items():
                steps = self.visit(ctx.match_case_block_items())
            elif ctx.flow_step():
                steps = [self.visit(ctx.flow_step())]
            elif ctx.action():
                steps = [self._cpc_action_step(ctx.action())]
            elif ctx.expr():
                steps = [FlowStepNode(action="VALUE", target=ctx.expr().getText(), **self._get_loc(ctx.expr()))]
            else:
                steps = []
            case = MatchCase(condition=" | ".join(patterns), target="")
            case.patterns = patterns
            case.patternSyntax = []
            case.steps = steps
            case.patternIssue = None
            for pattern in ctx.match_pattern():
                tokens = pattern.parser.getTokenStream().tokens[pattern.start.tokenIndex:pattern.stop.tokenIndex + 1]
                tokens = [token for token in tokens if token.channel == Token.DEFAULT_CHANNEL]
                if tokens and tokens[0].type == GASDParser.CONTAINS_KW:
                    tokens = tokens[1:]
                if len(tokens) != 1:
                    case.patternIssue = self._get_loc(pattern)
                    break
                if tokens[0].type == GASDParser.DEFAULT_KW and pattern.CONTAINS_KW() is None:
                    continue
                if pattern.expr() is not None:
                    syntax = self._read_step_expression(pattern.expr())
                else:
                    token = tokens[0]
                    syntax = StepExpression("String", token.text, token.line, token.column, self.source_file,
                                            value=literal_eval(token.text))
                case.patternSyntax.append((pattern.CONTAINS_KW() is not None, syntax))
            case.permissiveSyntax = (ctx.ARROW() is None or ctx.match_case_block_items() is not None
                                     or ctx.expr() is not None or not steps)
            end = ctx.stop
            tokens = ctx.parser.getTokenStream().tokens
            while end.tokenIndex > ctx.start.tokenIndex and (
                end.channel != Token.DEFAULT_CHANNEL or end.type in (
                    GASDParser.NEWLINE, GASDParser.INDENT, GASDParser.DEDENT, Token.EOF,
                )
            ):
                end = tokens[end.tokenIndex - 1]
            for key, value in self._get_span(ctx, stop=end).items():
                setattr(case, key, value)
            return case
        cond = ctx.getChild(0).getText()
        # Find the result part (index 2 or the block)
        res_node = ctx.getChild(2)
        if isinstance(res_node, GASDParser.Match_case_block_itemsContext):
            target = str(self.visit(res_node))
        else:
            target = res_node.getText()
        return MatchCase(condition=cond, target=target)

    def visitMatch_case_block_items(self, ctx: GASDParser.Match_case_block_itemsContext):
        substeps = []
        for i in range(ctx.getChildCount()):
            child = ctx.getChild(i)
            if isinstance(child, (GASDParser.Flow_stepContext, GASDParser.Match_exprContext)):
                res = self.visit(child)
                if res: substeps.append(res)
        return substeps

    def _get_text(self, node_or_list, index=0):
        if node_or_list is None: return ""
        if isinstance(node_or_list, list):
            return node_or_list[index].getText() if len(node_or_list) > index else ""
        return node_or_list.getText()

    def visitParenExpr(self, ctx):
        return self.visit(ctx.expr())

    def visitNotExpr(self, ctx):
        return f"NOT {self.visit(ctx.expr())}"

    def visitArithmeticExpr(self, ctx):
        op = ctx.op.text
        return f"{self.visit(ctx.left)} {op} {self.visit(ctx.right)}"

    def visitComparisonExpr(self, ctx):
        if ctx.comparison_op():
            op = ctx.comparison_op().getText()
        else:
            op = "HAS"
        return f"{self.visit(ctx.left)} {op} {self.visit(ctx.right)}"

    def visitLogicalExpr(self, ctx):
        op = "AND" if ctx.AND_KW() else "OR"
        return f"{self.visit(ctx.left)} {op} {self.visit(ctx.right)}"

    def visitValueExpr(self, ctx):
        return self.visit(ctx.value())

    @staticmethod
    def _step_result_reference(parser, start, stop):
        """Read an entire RETURN operand from tokens, preserving the STEP/number boundary."""
        tokens = [
            token for token in parser.getTokenStream().tokens[start:stop]
            if token.channel == Token.DEFAULT_CHANNEL
        ]
        index = 0
        while index < len(tokens) and tokens[index].type == GASDParser.LPAREN:
            index += 1
        groups = index
        if len(tokens) - index < 5:
            return None
        name, opening, step, number, closing = tokens[index:index + 5]
        if (name.text != "result_of" or opening.type != GASDParser.LPAREN
                or step.text.lower() != "step" or number.type != GASDParser.INTEGER
                or closing.type != GASDParser.RPAREN):
            return None

        members = []
        index += 5
        while index < len(tokens):
            token = tokens[index]
            if token.type == GASDParser.RPAREN and groups > 0:
                groups -= 1
                index += 1
            elif token.type == GASDParser.DOT and index + 1 < len(tokens):
                member = tokens[index + 1]
                if member.type != GASDParser.INTEGER and not re.fullmatch(r"[#a-zA-Z_][#a-zA-Z0-9_-]*", member.text):
                    return None
                members.append(member.text)
                index += 2
            else:
                return None
        if groups:
            return None
        try:
            return StepResultReference(int(number.text), members)
        except ValueError:
            return None

    def visitAction(self, ctx: GASDParser.ActionContext):
        action_name = ""
        # Get action name - handle all possible keywords
        for i in range(ctx.getChildCount()):
            child = ctx.getChild(i)
            # Find the first keyword child (usually at index 0 or after annotations)
            from antlr4.tree.Tree import TerminalNodeImpl
            if isinstance(child, TerminalNodeImpl):
                text = child.getText()
                if text.isupper(): # Basic heuristic for keywords
                    action_name = text
                    break

        target = ""
        postconditions = []
        timeout = None

        as_binding = None
        type_path = None

        if ctx.VALIDATE_KW():
            target = self._get_text(ctx.expr(), 0)
            # Populate AS TYPE binding for VALIDATE actions
            if ctx.AS_KW() and ctx.TYPE_KW():
                as_binding = "AS TYPE"
                # Extract the type path from dot-separated soft_ids after TYPE
                found_type = False
                for i in range(ctx.getChildCount()):
                    child = ctx.getChild(i)
                    text = child.getText()
                    if text == "TYPE":
                        found_type = True
                        continue
                    if found_type:
                        if isinstance(child, GASDParser.Type_exprContext):
                            type_path = text
                            break
                        elif text == ".":
                            continue
                        elif isinstance(child, GASDParser.Soft_idContext):
                            type_path = text
                            break
                        else:
                            break
        elif ctx.ACHIEVE_KW():
            sl = ctx.STRING_LITERAL()
            if not sl:
                sl = ctx.soft_id()
            
            if isinstance(sl, list):
                # Join multi-part ACHIEVE 'A' AND 'B' targets
                parts = []
                for s in sl:
                    parts.append(s.getText().strip('"\''))
                target = " AND ".join(parts)
            else:
                target = sl.getText().strip('"\'') if sl else ""
            
        elif ctx.CREATE_KW() or ctx.RETURN_KW() or ctx.LOG_KW() or ctx.THROW_KW() or ctx.UPDATE_KW():
            # For these, the target is the rest of the line content
            # Reconstruct target from children excluding keywords and punctuation
            parts = []
            for i in range(1, ctx.getChildCount()):
                child = ctx.getChild(i)
                if not isinstance(child, (GASDParser.AnnotationsContext, GASDParser.Internal_blockContext)):
                     parts.append(child.getText())
            target = " ".join(parts).strip()
        elif ctx.PERSIST_KW():
            target = ctx.expr(0).getText() if ctx.expr(0) else ""
            if ctx.VIA_KW() and len(ctx.expr()) > 1: target += f" via {ctx.expr(1).getText()}"
        else:
            # generic action
            parts = []
            for i in range(1, ctx.getChildCount()):
                parts.append(ctx.getChild(i).getText())
            target = " ".join(parts).strip()
        
        result = {
            "action": action_name, 
            "target": target, 
            "postconditions": postconditions,
            "timeout": timeout,
            "asBinding": as_binding,
            "typePath": type_path
        }
        if ctx.RETURN_KW():
            result["stepReference"] = self._step_result_reference(
                ctx.parser, ctx.RETURN_KW().getSymbol().tokenIndex + 1, ctx.stop.tokenIndex + 1,
            )
        elif ctx.CREATE_KW() and ctx.type_expr():
            result["createdType"] = self.visit(ctx.type_expr())
        elif ctx.VALIDATE_KW() and ctx.type_expr():
            result["validatedType"] = self.visit(ctx.type_expr())
        if (ctx.RETURN_KW() or ctx.EXECUTE_KW()) and ctx.expr(0) is not None and not ctx.permissive_action_token():
            result["targetSyntax"] = read_expression(ctx.expr(0), self._get_loc, self._step_result_reference)
        elif ctx.APPLY_KW() and ctx.action_id() is None:
            name = ctx.soft_id(0)
            if ctx.TO_KW():
                operands = (read_expression(ctx.expr(0), self._get_loc, self._step_result_reference),)
            else:
                operands = read_arguments(ctx.call_args(), self._get_loc, self._step_result_reference)
            result["targetSyntax"] = StepExpression(
                "Call", ctx.getText(), **expression_span(name, self._get_loc, stop=ctx.stop), value=name.getText(),
                operands=operands,
            )
        if ctx.action_id() is not None:
            result["permissiveAction"] = True
        if self.cpc:
            if ctx.CREATE_KW():
                result["proseCreate"] = any(
                    token.start.type == GASDParser.STRING_LITERAL for token in ctx.permissive_action_token()
                )
            elif ctx.VALIDATE_KW():
                result["targetSyntax"] = self._read_step_expression(ctx.expr(0))
            elif ctx.PERSIST_KW():
                result["targetSyntax"] = self._read_step_expression(ctx.expr(0))
                if ctx.VIA_KW():
                    result["destinationSyntax"] = self._read_step_expression(ctx.expr(1))
            elif ctx.UPDATE_KW():
                result.update(self._update_operands(ctx))
            if not result["action"]:
                result["action"] = ctx.start.text
            result["annotations"] = self._cpc_annotations(ctx)
        return result

    def _update_operands(self, ctx):
        tokens = ctx.parser.getTokenStream().tokens[ctx.start.tokenIndex + 1:ctx.stop.tokenIndex + 1]
        depth = 0
        separator = None
        for index, token in enumerate(tokens):
            if token.channel != Token.DEFAULT_CHANNEL:
                continue
            if token.text in {"(", "[", "{"}:
                depth += 1
            elif token.text in {")", "]", "}"}:
                depth -= 1
            elif depth == 0 and token.text == "SET":
                separator = index
            elif depth == 0 and token.type == GASDParser.EQUALS:
                left = parse_fragment(tokens[:index if separator is None else separator], "expr")
                right = parse_fragment(tokens[index + 1:], "expr")
                target = self._read_step_expression(left) if left is not None else None
                if target is not None and separator is not None:
                    fields = [t for t in tokens[separator + 1:index] if t.channel == Token.DEFAULT_CHANNEL]
                    if (len(fields) % 2 != 1 or any(t.type != GASDParser.DOT for t in fields[1::2])
                            or any(not re.fullmatch(r"[\w-]+", t.text) for t in fields[::2])):
                        return {"valueSyntax": self._read_step_expression(right) if right is not None else None}
                    for field in fields[::2]:
                        target = StepExpression(
                            "Member", f"{target.text}.{field.text}", target.line, target.column, self.source_file,
                            value=field.text, operands=(target,), end_line=field.line,
                            end_column=field.column + len(field.text),
                        )
                return {"targetSyntax": target,
                        "valueSyntax": self._read_step_expression(right) if right is not None else None}
        return {}

    def visitControl_flow(self, ctx: GASDParser.Control_flowContext):
        loc = self._get_loc(ctx)
        if ctx.ENSURE_KW():
            children = ctx.children[1:]
            if not self.cpc:
                parts = [child.getText() for child in children
                         if not isinstance(child, GASDParser.AnnotationsContext)]
                return {"action": "ENSURE", "target": " ".join(parts).strip()}

            separator = next((i for i, child in enumerate(children) if child.getText() == "OTHERWISE"), None)
            guard, annotations = self._cpc_ensure_content(children[:separator])
            result = {"action": "ENSURE", "target": " ".join(child.getText() for child in guard),
                      "annotations": annotations}
            if guard:
                start, stop = guard[0].start.tokenIndex, guard[-1].stop.tokenIndex + 1
                expression = guard[0] if len(guard) == 1 and isinstance(guard[0], GASDParser.ExprContext) else (
                    parse_fragment(ctx.parser.getTokenStream().tokens[start:stop], "expr")
                )
                result["targetSyntax"] = (
                    read_predicate(expression, self._get_loc, self.visit, self._step_result_reference)
                    if expression is not None else StepExpression(
                        "Unsupported", result["target"], **expression_span(guard[0], self._get_loc, stop=guard[-1].stop),
                    )
                )
            if separator is not None:
                otherwise, *recovery = children[separator:]
                token = otherwise.start if hasattr(otherwise, "start") else otherwise.getSymbol()
                verb = recovery[0].getText() if recovery else ""
                content, annotations = self._cpc_ensure_content(recovery[1:])
                target = " ".join([verb, *(child.getText() for child in content)])
                branch = FlowStepNode(
                    action="OTHERWISE", target=target, annotations=annotations,
                    line=token.line, column=token.column, sourceFile=self.source_file,
                )
                if verb == "RETURN" and content:
                    first, last = content[0], content[-1]
                    start, stop = first.start.tokenIndex, last.stop.tokenIndex + 1
                    branch.stepReference = self._step_result_reference(ctx.parser, start, stop)
                    operand = parse_fragment(ctx.parser.getTokenStream().tokens[start:stop], "expr")
                    if operand is not None:
                        branch.targetSyntax = read_expression(operand, self._get_loc, self._step_result_reference)
                elif verb != "THROW" and recovery and content:
                    start, stop = recovery[0].start.tokenIndex, content[-1].stop.tokenIndex + 1
                    action = parse_fragment(ctx.parser.getTokenStream().tokens[start:stop], "action")
                    if action is not None and action.action_id() is None:
                        parsed = self.visitAction(action)
                        branch.otherwiseAction = parsed["action"]
                        branch.otherwiseTarget = parsed["target"]
                        branch.target = f"{parsed['action']} {parsed['target']}".strip()
                        self._copy_action_syntax(branch, parsed)
                result["subSteps"] = [branch]
            return result
            
        if ctx.IF_KW() or ctx.ON_ERROR_KW() or (self.cpc and ctx.ELSE_KW()):
            action_name = ctx.start.text
            target = self._get_text(ctx.expr(), 0) if ctx.expr() else ""
            substeps = []
            branch = {"IF": "then", "ELSE": "else", "ON_ERROR": "error"}[action_name]
            for i in range(ctx.getChildCount()):
                child = ctx.getChild(i)
                if self.cpc and child.getText() == "ELSE":
                    branch = "else"
                if isinstance(child, (GASDParser.Flow_stepContext, GASDParser.ActionContext)):
                    if self.cpc:
                        step = self._cpc_action_step(child) if isinstance(child, GASDParser.ActionContext) else self.visit(child)
                        step.branch = branch
                        substeps.append(step)
                        continue
                    res = self.visit(child)
                    if res:
                        if isinstance(res, dict):
                            substeps.append(self._action_step(res, loc))
                        else:
                            substeps.append(res)
            result = {"action": action_name, "target": target, "subSteps": substeps}
            if self.cpc:
                if action_name == "IF":
                    result["targetSyntax"] = read_predicate(
                        ctx.expr(0), self._get_loc, self.visit, self._step_result_reference,
                    )
                result["annotations"] = [
                    annotation for ctx_annotations in ctx.annotations()
                    for annotation in self._cpc_annotations(ctx_annotations)
                ]
            return result

        action_name = ctx.getChild(0).getText()
        target = self._get_text(ctx.expr())
        return {"action": action_name, "target": target}

    def _cpc_ensure_content(self, children):
        content = []
        annotations = []
        for child in children:
            attached = self._cpc_annotations(child)
            if isinstance(child, GASDParser.AnnotationsContext):
                annotations.extend(attached)
                continue
            if content and isinstance(child, GASDParser.ValueExprContext):
                primary = child.value().primary_expr()
                if primary is not None and primary.annotation() is not None:
                    # The legacy ENSURE grammar can parse a trailing step annotation as an expression.
                    del attached[0].attachment
                    annotations.extend(attached)
                    continue
            content.append(child)
            annotations.extend(attached)
        return content, annotations

    def visitOtherwise_stmt(self, ctx: GASDParser.Otherwise_stmtContext):
        loc = self._get_loc(ctx)
        action_type = "THROW" if ctx.THROW_KW() else "RETURN"
        target = ctx.expr().getText()
        reference = None
        if action_type == "RETURN":
            expr = ctx.expr()
            reference = self._step_result_reference(ctx.parser, expr.start.tokenIndex, expr.stop.tokenIndex + 1)
        step = FlowStepNode(action="OTHERWISE", target=f"{action_type} {target}", stepReference=reference, **loc)
        if action_type == "RETURN":
            step.targetSyntax = read_expression(expr, self._get_loc, self._step_result_reference)
        return step

    def visitAnnotations(self, ctx: GASDParser.AnnotationsContext):
        return [self.visit(a) for a in ctx.annotation()]

    def visitValue_list(self, ctx: GASDParser.Value_listContext):
        from antlr4.tree.Tree import TerminalNodeImpl
        args = []
        # value_list : (value | named_arg) ( (COMMA)? (value | named_arg))*
        for i in range(ctx.getChildCount()):
            child = ctx.getChild(i)
            if isinstance(child, TerminalNodeImpl):
                continue # Skip commas
            
            res = self.visit(child)
            if isinstance(res, AnnotationArg):
                args.append(res)
            elif res is not None:
                # Simple value from visitValue
                args.append(AnnotationArg(value=str(res)))
        return args

    def visitNamed_arg(self, ctx: GASDParser.Named_argContext):
        key = ctx.soft_id().getText()
        val = self.visit(ctx.value())
        return AnnotationArg(value=str(val), key=key)

    def visitAnnotation(self, ctx: GASDParser.AnnotationContext):
        # name=soft_id
        name = ctx.name.getText() if ctx.name else ""
        args = []
        if hasattr(ctx, 'args') and ctx.args:
            args = self.visit(ctx.args)
        elif hasattr(ctx, 'param_id') and ctx.param_id:
            args = [AnnotationArg(value=ctx.param_id.getText().strip('"\''))]
            
        alias = ctx.alias.getText().strip('"\'') if ctx.AS_KW() and ctx.alias else None
        
        annotation = Annotation(name=name, arguments=args, alias=alias)
        annotation.line = ctx.start.line
        annotation.column = ctx.start.column
        if self.cpc:
            annotation.sourceFile = self.source_file
            if isinstance(ctx.parentCtx, GASDParser.Primary_exprContext):
                annotation.attachment = "expression"
        return annotation

    def visitStep_property(self, ctx: GASDParser.Step_propertyContext):
        name = ctx.soft_id().getText()
        val = ""
        if ctx.expr():
            val = self.visit(ctx.expr())
        elif ctx.value_list():
            val = ctx.value_list().getText()
            
        loc = self._get_loc(ctx)
        # Map step property to a FlowStepNode with action="PROPERTY" to fit in subSteps
        result = FlowStepNode(stepNumber=None, action="PROPERTY", target=f"{name}: {val}", **loc)
        if self.cpc:
            result.annotations = self._cpc_annotations(ctx)
            result.fieldName = name
            result.fieldRange = self._get_span(ctx.soft_id())
            if ctx.expr() is not None:
                result.targetSyntax = self._read_step_expression(ctx.expr())
        return result

    def visitContract_def(self, ctx: GASDParser.Contract_defContext):
        loc = self._get_loc(ctx)
        
        # Handle either qualified_name or STRING_LITERAL
        name = ""
        if ctx.qualified_name():
            name = ctx.qualified_name().getText()
        elif ctx.STRING_LITERAL():
            name = ctx.STRING_LITERAL().getText().strip('"\'')
            
        anns = self.pending_annotations + self._visit_anns(ctx.annotations())
        self.pending_annotations = []
        
        inputs = self.visit(ctx.input_blk()) if ctx.input_blk() else []
        output = self.visit(ctx.output_blk()) if ctx.output_blk() else None
        
        cases = {}
        duplicates = []
        behaviors = ctx.behaviors_blk()
        direct_cases = ctx.case_blk()
        for cblk in (behaviors.case_blk() if behaviors else []) + direct_cases:
            case_node = self.visit(cblk)
            if case_node.name in cases:
                duplicates.append(case_node)
            else:
                cases[case_node.name] = case_node
            
        idem = False
        if ctx.idempotent_blk():
            idem = ctx.idempotent_blk().BOOLEAN_LITERAL().getText().lower() == "true"
            
        ver = None
        if ctx.version_dir():
            version = ctx.version_dir()
            token = version.STRING_LITERAL() or version.version_number()
            ver = token.getText().strip('"\'')

        return ContractDefinition(
            name=name, inputs=inputs, output=output, behaviors=cases, idempotent=idem,
            version=ver, annotations=anns, hasBehaviors=behaviors is not None and not direct_cases,
            duplicateCases=duplicates, **loc,
        )

    def visitInput_blk(self, ctx: GASDParser.Input_blkContext):
        if ctx.param_list():
            return self.visit(ctx.param_list())
        return [self.visit(p) for p in ctx.param()]

    def visitOutput_blk(self, ctx: GASDParser.Output_blkContext):
        return self.visit(ctx.type_expr())

    def visitCase_blk(self, ctx: GASDParser.Case_blkContext):
        loc = self._get_loc(ctx)
        name = ""
        if ctx.soft_id():
            name = ctx.soft_id().getText()
        elif ctx.STRING_LITERAL():
            name = ctx.STRING_LITERAL().getText().strip('"\'')
            
        clauses = [self.visit(clause) for clause in ctx.case_clause()]
        if self.cpc:
            for clause, syntax in zip(clauses, ctx.case_clause()):
                clause.update(self._get_loc(syntax))
        return ContractCase(
            name=name, clauses=clauses,
            when=[self.visit(guard) for guard in ctx.case_guard()],
            hasLegacySteps=bool(ctx.legacy_case_step()), **loc,
        )

    def visitCase_clause(self, ctx: GASDParser.Case_clauseContext):
        if ctx.POSTCONDITION_KW():
            outcome = ctx.contract_predicate() or ctx.STRING_LITERAL() or ctx.postcondition_expr()
            data = {"type": "POSTCONDITION", "value": outcome.getText()}
            if ctx.contract_predicate():
                data["predicate"] = asdict(self.visit(ctx.contract_predicate()))
            if ctx.STRING_LITERAL():
                data["quoted"] = True
            return data
        if ctx.THROWS_KW():
            return {"type": "THROWS", "value": ctx.qualified_name().getText()}
        if ctx.duration_literal():
            return {"type": "AFTER", "value": ctx.duration_literal().getText()}
        value = ctx.soft_id().getText()
        if ctx.LPAREN():
            args = ctx.value_list()
            arguments = ",".join(
                child.getText() for child in args.children
                if isinstance(child, (GASDParser.ValueContext, GASDParser.Named_argContext))
            ) if args else ""
            value = f"{value}({arguments})"
        return {"type": "AFTER", "value": value}

    def _contract_predicate(self, ctx, operands):
        comparison = ctx.contract_comparison()
        right = self.visit(operands[1]) if comparison else {
            "kind": "type", "value": asdict(self.visit(ctx.type_expr()))
        }
        return GuardPredicate(
            operator=comparison.getText() if comparison else "IS",
            left_operand=self.visit(operands[0]), right_operand=right, **self._get_loc(ctx),
        )

    def visitCase_guard(self, ctx: GASDParser.Case_guardContext):
        return self._contract_predicate(ctx, ctx.guard_operand())

    def visitContract_predicate(self, ctx: GASDParser.Contract_predicateContext):
        return self._contract_predicate(ctx, ctx.contract_arithmetic())

    def visitGuard_operand(self, ctx: GASDParser.Guard_operandContext):
        text = ctx.getText()
        if ctx.STRING_LITERAL():
            try:
                value = literal_eval(text)
            except (SyntaxError, ValueError):
                value = text[1:-1]
            return {"kind": "string", "value": value}
        if ctx.INTEGER():
            return {"kind": "integer", "value": int(text)}
        if ctx.FLOAT_LITERAL():
            return {"kind": "float", "value": text}
        if ctx.BOOLEAN_LITERAL():
            return {"kind": "boolean", "value": text.lower() == "true"}
        if text == "null" or (
            text == "void" and isinstance(ctx.parentCtx, GASDParser.Contract_arithmeticContext)
        ):
            return {"kind": text, "value": None}
        return {"kind": "reference", "value": text}

    def visitContract_arithmetic(self, ctx: GASDParser.Contract_arithmeticContext):
        if ctx.guard_operand():
            return self.visit(ctx.guard_operand())
        operands = [self.visit(operand) for operand in ctx.contract_arithmetic()]
        if ctx.op:
            return {"kind": "arithmetic", "operator": ctx.op.text, "operands": operands}
        if ctx.qualified_name():
            return {"kind": "call", "value": ctx.qualified_name().getText(), "operands": operands}
        return operands[0]

    def visitModel_def(self, ctx: GASDParser.Model_defContext):
        loc = self._get_loc(ctx)
        name = ctx.STRING_LITERAL(0).getText().strip('"\'')
        model_type = ctx.tech_id().getText() if ctx.tech_id() else "Unknown"
        file_path = ctx.STRING_LITERAL(1).getText().strip('"\'')
        verifies = []
        if ctx.VERIFIES_KW():
            for ir in ctx.invariant_ref():
                scope = "GLOBAL"
                if "LOCAL" in ir.getText(): scope = "LOCAL"
                elif "GLOBAL" in ir.getText(): scope = "GLOBAL"
                verifies.append(f"{scope} {ir.STRING_LITERAL().getText()}")
        assumptions = []
        if ctx.ASSUMPTIONS_KW():
            assumptions = [a.getText().strip('"\'') for a in ctx.STRING_LITERAL()[2:]] # Skip first name and path
        
        result = ModelDefinition(name=name, type=model_type, file=file_path, verifies=verifies, assumptions=assumptions, **loc)
        if self.cpc:
            result.annotations = self._visit_anns(ctx.annotations())
        return result

    def visitAssumption_def(self, ctx: GASDParser.Assumption_defContext):
        loc = self._get_loc(ctx)
        sl = ctx.STRING_LITERAL()
        if ctx.soft_id():
            name = ctx.soft_id().getText()
        else:
            name = sl[0].getText().strip('"\'') if sl else "Unknown"
        
        affects = []
        affected_values = []
        if ctx.AFFECTS_KW() and ctx.list_literal():
            affected_values = [child for child in ctx.list_literal().children
                               if isinstance(child, GASDParser.ValueContext) or child.getText() == "*"]
            affects = [v.getText().strip('"\'') for v in affected_values]
        
        consequence = None
        if ctx.CONSEQUENCE_KW() and sl:
            consequence = sl[-1].getText().strip('"\'')
        
        result = AssumptionDefinition(name=name, affects=affects, consequence=consequence, **loc)
        if self.cpc and hasattr(ctx, "annotations"):
            result.annotations = self._visit_anns(ctx.annotations())
            result.affectRanges = []
            result.affectKeys = []
            for node, authored in zip(affected_values, affects):
                if not isinstance(node, GASDParser.ValueContext):
                    token = node.getSymbol()
                    result.affectRanges.append({"line": token.line, "column": token.column,
                                                "endLine": token.line, "endColumn": token.column + len(token.text)})
                    result.affectKeys.append(authored)
                    continue
                result.affectRanges.append(self._get_span(node))
                primary = node.primary_expr()
                annotation = self.visit(primary.annotation()) if primary and primary.annotation() else None
                result.affectKeys.append(
                    (annotation.name, tuple((arg.key, arg.value.strip('"\'')) for arg in annotation.arguments or ()))
                    if annotation is not None else authored
                )
        return result

    def visitConstraint_stmt(self, ctx: GASDParser.Constraint_stmtContext):
        name = None
        text = ""
        str_literals = ctx.STRING_LITERAL()
        
        if ctx.expr():
            text = ctx.expr().getText().strip('"\'')
            if ctx.soft_id(): name = ctx.soft_id().getText()
            elif str_literals: name = str_literals[0].getText().strip('"\'')
        else:
            if len(str_literals) == 2:
                name = str_literals[0].getText().strip('"\'')
                text = str_literals[1].getText().strip('"\'')
            elif len(str_literals) == 1:
                if ctx.soft_id():
                    name = ctx.soft_id().getText()
                text = str_literals[0].getText().strip('"\'')
        
        result = ConstraintNode(kind="Constraint", text=text, name=name, **self._get_loc(ctx))
        if self.cpc:
            result.annotations = self._visit_anns(ctx.annotations())
        return result

    def visitInvariant_stmt(self, ctx: GASDParser.Invariant_stmtContext):
        scope = None
        if ctx.GLOBAL_KW(): scope = "GLOBAL"
        elif ctx.LOCAL_KW(): scope = "LOCAL"
        
        name = None
        text = ""
        str_literals = ctx.STRING_LITERAL()
        
        if ctx.expr():
            text = ctx.expr().getText().strip('"\'')
            if ctx.soft_id(): name = ctx.soft_id().getText()
            elif str_literals: name = str_literals[0].getText().strip('"\'')
        else:
            if len(str_literals) == 2:
                name = str_literals[0].getText().strip('"\'')
                text = str_literals[1].getText().strip('"\'')
            elif len(str_literals) == 1:
                if ctx.soft_id():
                    name = ctx.soft_id().getText()
                text = str_literals[0].getText().strip('"\'')
        
        result = ConstraintNode(
            text=text,
            kind="Invariant",
            name=name,
            scope=scope,
            **self._get_loc(ctx)
        )
        if self.cpc:
            result.annotations = self._visit_anns(ctx.annotations())
        if scope == "GLOBAL":
            source = ctx.start.getInputStream().strdata
            prefix = source[:ctx.start.start]
            preceding = prefix.rsplit("\n", 2)
            previous_line = preceding[-2].strip() if len(preceding) > 1 else ""
            current_line = source[ctx.start.start:].split("\n", 1)[0]
            unquoted = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', '', current_line)
            block_end = prefix.rfind("*/")
            block_start = prefix.rfind("/*", 0, block_end) if block_end >= 0 else -1
            preceding_block = (previous_line.endswith("*/") and block_start >= 0
                               and prefix.rfind("*/", 0, block_end) < block_start
                               and bool(re.search(r"\w", prefix[block_start + 2:block_end])))
            result.has_enforcement_comment = bool(
                re.match(r"(?://+|#\s)\s*\w", previous_line)
                or preceding_block
                or re.search(r"//+\s*\w|/\*\s*\w.*\*/", unquoted)
            )
        return result

    def visitTodo_stmt(self, ctx: GASDParser.Todo_stmtContext):
        return TodoNode(text=ctx.STRING_LITERAL().getText().strip('"'), **self._get_loc(ctx))

    def visitReview_stmt(self, ctx: GASDParser.Review_stmtContext):
        return ReviewNode(text=ctx.STRING_LITERAL().getText().strip('"'), **self._get_loc(ctx))

    def visitQuestion_stmt(self, ctx: GASDParser.Question_stmtContext):
        return QuestionNode(text=ctx.STRING_LITERAL().getText().strip('"'), **self._get_loc(ctx))

    def visitApprove_blk(self, ctx: GASDParser.Approve_blkContext):
        loc = self._get_loc(ctx)
        target = ctx.STRING_LITERAL(0).getText().strip('"')
        status = "APPROVED" # Simplified
        by = ctx.STRING_LITERAL(1).getText().strip('"')
        date = ctx.STRING_LITERAL(2).getText().strip('"')
        return ApprovalNode(target=target, status=status, by=by, date=date, **loc)

    def visitStrategy_def(self, ctx: GASDParser.Strategy_defContext):
        loc = self._get_loc(ctx)
        name = ctx.soft_id().getText()
        anns = self.pending_annotations + self._visit_anns(ctx.annotations())
        self.pending_annotations = []
        
        algo = ""
        comp = ""
        prec = None
        inputs = []
        output = TypeExpression(baseType="Any")

        for item in ctx.strategy_item():
            child_text = item.getChild(0).getText()
            if child_text == "ALGORITHM":
                algo = item.STRING_LITERAL(0).getText().strip('"') if item.STRING_LITERAL() else ""
            elif child_text == "COMPLEXITY":
                comp = item.expr().getText() if item.expr() else ""
            elif child_text == "PRECONDITION":
                prec = item.expr().getText() if item.expr() else ""
            elif child_text == "INPUT":
                if item.param_list():
                    inputs = self.visit(item.param_list())
                else:
                    inputs = [self.visit(p) for p in item.param()]
            elif child_text == "OUTPUT":
                output = self.visit(item.type_expr())

        result = StrategyDefinition(
            name=name, algorithm=algo, precondition=prec, complexity=comp,
            inputs=inputs, output=output, annotations=anns, **loc,
        )
        if self.cpc:
            result.clauses = [
                {**self._get_loc(item), "kind": item.start.text,
                 "value": "".join(child.getText() for child in item.children[2:]
                                  if not isinstance(child, GASDParser.AnnotationsContext)).strip()}
                for item in ctx.strategy_item()
            ]
            result.clauseAnnotations = [self._visit_anns(item.annotations()) for item in ctx.strategy_item()]
        return result


    def _visit_anns(self, ctx_list):
        if not ctx_list: return []
        if isinstance(ctx_list, list):
            res = []
            for c in ctx_list:
                res.extend(self.visit(c))
            return res
        return self.visit(ctx_list)
