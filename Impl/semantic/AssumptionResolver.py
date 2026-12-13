"""Resolve an assumption's targets to declarations or authored annotation occurrences."""

from collections import defaultdict

from .SemanticErrorReporter import ErrorLevel, StructuredSemanticError
from .SemanticNodes import SourceRange


class AssumptionResolver:
    def __init__(self, files, reporter, resolve_method):
        self.files = files
        self.reporter = reporter
        self.resolve_method = resolve_method
        self.targets = {}
        for path, file in files.items():
            index = defaultdict(list)
            self.targets[path] = index
            self._index(file.syntacticRoot, file, index)

    def _index(self, node, file, index, owner=""):
        name = getattr(node, "name", None)
        local = ".".join(filter(None, (owner, name)))
        prefix = "" if file.namespace == "global" else file.namespace + "."
        annotations = getattr(node, "annotations", ()) or ()
        if name and node.kind != "Contract":
            target = self._target(node, file, prefix + local, node.kind)
            if any(annotation.name == "external" for annotation in annotations):
                target["external"] = True
            index[local].append(target)
        for annotation in annotations:
            target = self._target(annotation, file, prefix + local, "Annotation")
            target["annotation"] = annotation.name
            if annotation.alias:
                target["alias"] = annotation.alias
                index[annotation.alias].append(target)
            signature = tuple((arg.key, arg.value.strip('"\'')) for arg in annotation.arguments or ())
            index[annotation.name, signature].append(target)
        for attribute in ("types", "components", "flows", "strategies", "decisions", "contracts", "models", "assumptions",
                          "constraints", "fields", "methods", "parameters", "steps", "subSteps", "cases"):
            for child in getattr(node, attribute, ()) or ():
                self._index(child, file, index, local)

    @staticmethod
    def _target(node, file, name, kind):
        return {"name": name, "kind": kind,
                "sourceMap": SourceRange(file.filePath, node.line, node.column,
                                         getattr(node, "endLine", None), getattr(node, "endColumn", None)).to_dict()}

    def _find(self, file, key):
        local = self.targets[file.filePath]
        if key in local:
            return local[key]
        if isinstance(key, tuple):
            return []
        if key.startswith(file.namespace + "."):
            key = key[len(file.namespace) + 1:]
            if key in local:
                return local[key]
        prefix, _, name = key.partition(".")
        matches = []
        for imported in file.imports:
            provider = self.files.get(imported["path"])
            alias = imported["alias"]
            if provider is not None:
                imported_index = self.targets[provider.filePath]
                if alias and alias == prefix and name:
                    matches.extend(imported_index.get(name, ()))
                elif not alias and key.startswith(provider.namespace + "."):
                    matches.extend(imported_index.get(key[len(provider.namespace) + 1:], ()))
                elif not alias:
                    matches.extend(imported_index.get(key, ()))
            elif alias and alias == prefix and name:
                matches.append({"name": f"{imported['path']}.{name}", "kind": "External", "external": True,
                                "sourceMap": imported["sourceMap"]})
        if not matches and name:
            for provider, method in self.resolve_method(file, key):
                for target in self.targets[provider.filePath].values():
                    matches.extend(item for item in target if item["kind"] == "MethodSignature"
                                   and item["sourceMap"]["startLine"] == method.line
                                   and item["sourceMap"]["startCol"] == method.column)
        return matches

    def resolve(self, assumption, file):
        resolved = []
        references = getattr(assumption, "affectRanges", ())
        keys = getattr(assumption, "affectKeys", assumption.affects)
        for index, (authored, key) in enumerate(zip(assumption.affects, keys)):
            if key == "*":
                resolved.append({"kind": "Wildcard", "name": "*", "authored": authored})
                continue
            matches = self._find(file, key)
            if matches and (len(matches) == 1 or isinstance(key, tuple)):
                resolved.extend({**match, "authored": authored} for match in matches)
                continue
            span = references[index] if index < len(references) else vars(assumption)
            reason = "Ambiguous" if matches else "Unknown"
            self.reporter.report(StructuredSemanticError(
                f"{reason}AssumptionTarget", f"{reason} AFFECTS target {authored!r} in ASSUMPTION {assumption.name!r}.",
                ErrorLevel.ERROR, SourceRange(file.filePath, span["line"], span["column"],
                                              span["endLine"], span["endColumn"]),
            ))
        return resolved
