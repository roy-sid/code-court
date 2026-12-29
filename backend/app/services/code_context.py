"""Facts around a function that help the model understand it.

Everything here comes from the parsed source. Context is never citable evidence:
expected points must still point at lines inside the function itself.
"""

import ast
from pathlib import PurePosixPath
from typing import Any

from app.services.source_lines import split_source_lines

MAX_CONTEXT_CHARS = 2500
MAX_LINE_CHARS = 160
MAX_CALLERS = 3
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _clip(line: str) -> str:
    line = line.strip()
    return line if len(line) <= MAX_LINE_CHARS else line[:MAX_LINE_CHARS] + " ..."


class _Module:
    def __init__(self, path: str, source: str) -> None:
        self.path = path
        self.lines = split_source_lines(source)
        self.tree = ast.parse(source)
        self.imports = [n for n in self.tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        self.imported_names = {
            (a.asname or a.name).split(".")[0] for n in self.imports for a in n.names
        }
        # (call node, class it sits in, function it sits in)
        self.calls: list[tuple[ast.Call, str | None, str | None]] = []
        self._collect(self.tree, None, None)

    def _collect(self, node, owner, function) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                self._collect(child, child.name, function)
            elif isinstance(child, _FUNCTIONS):
                self._collect(child, owner, child.name)
            else:
                if isinstance(child, ast.Call):
                    self.calls.append((child, owner, function))
                self._collect(child, owner, function)

    def line(self, number: int) -> str:
        return _clip(self.lines[number - 1])


def _statement(node: ast.AST) -> str:
    return _clip(" ".join(ast.unparse(node).split()))


def _find(module: _Module, function: dict[str, Any]):
    owner = None
    class_name = function.get("class_name")
    for node in ast.walk(module.tree):
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            if any(getattr(c, "lineno", None) == function["line"] for c in node.body):
                owner = node
        if isinstance(node, _FUNCTIONS) and node.lineno == function["line"] \
                and node.name == function["name"]:
            target = node
    return owner, target


def _callers(modules, home: _Module, function: dict[str, Any]) -> list[str]:
    """Only calls that can be attributed with confidence are listed."""
    name, class_name = function["name"], function.get("class_name")
    stem = PurePosixPath(home.path).stem
    found = []
    for module in modules.values():
        for call, owner, caller in module.calls:
            func = call.func
            if class_name:
                matches = (
                    isinstance(func, ast.Attribute) and func.attr == name
                    and isinstance(func.value, ast.Name)
                    and (func.value.id == class_name
                         or (func.value.id in ("self", "cls")
                             and owner == class_name and module is home))
                )
            elif isinstance(func, ast.Name):
                matches = func.id == name and (module is home or name in module.imported_names)
            else:
                matches = (
                    isinstance(func, ast.Attribute) and func.attr == name
                    and isinstance(func.value, ast.Name) and func.value.id == stem
                    and stem in module.imported_names
                )
            if matches and not (module is home and caller == name and owner == class_name):
                where = f"{owner}.{caller}" if owner and caller else caller or "module level"
                found.append(f"{module.path}:{call.lineno} in {where}: {module.line(call.lineno)}")
    return sorted(set(found))


def _describe(modules, module: _Module, function: dict[str, Any]) -> tuple[str, int]:
    owner, node = _find(module, function)
    names = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
    attributes = {
        n.attr for n in ast.walk(node)
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
        and n.value.id in ("self", "cls")
    }
    parts = []

    if node.decorator_list:
        parts.append("Decorators: " + ", ".join(
            "@" + _clip(ast.unparse(d)) for d in node.decorator_list))

    if owner is not None:
        bases = ", ".join(ast.unparse(b) for b in owner.bases)
        decorators = "".join(f"@{_clip(ast.unparse(d))} " for d in owner.decorator_list)
        parts.append(f"Class: {decorators}{owner.name}({bases})")
        fields = []
        for item in owner.body:
            if isinstance(item, (ast.Assign, ast.AnnAssign)):
                fields.append(_statement(item))
            elif isinstance(item, _FUNCTIONS) and item.name == "__init__" and item is not node:
                for sub in ast.walk(item):
                    if isinstance(sub, (ast.Assign, ast.AnnAssign)):
                        targets = sub.targets if isinstance(sub, ast.Assign) else [sub.target]
                        if any(isinstance(t, ast.Attribute) and t.attr in attributes
                               for t in targets):
                            fields.append(_statement(sub))
        if fields:
            parts.append("Class fields:\n" + "\n".join(fields[:12]))

    imports = []
    for node_ in module.imports:
        used = [a for a in node_.names if (a.asname or a.name).split(".")[0] in names]
        if not used:
            continue
        if isinstance(node_, ast.Import):
            imports.append(_statement(ast.Import(names=used)))
        else:
            imports.append(_statement(ast.ImportFrom(
                module=node_.module, names=used, level=node_.level)))
    if imports:
        parts.append("Imports used:\n" + "\n".join(imports[:10]))

    constants = [
        _statement(n) for n in module.tree.body
        if isinstance(n, (ast.Assign, ast.AnnAssign))
        and any(isinstance(t, ast.Name) and t.id in names
                for t in (n.targets if isinstance(n, ast.Assign) else [n.target]))
    ]
    if constants:
        parts.append("Module values used:\n" + "\n".join(constants[:8]))

    callers = _callers(modules, module, function)
    if callers:
        parts.append("Callers:\n" + "\n".join(callers[:MAX_CALLERS]))

    if not parts:
        return "", len(callers)
    body = "\n".join(parts)[:MAX_CONTEXT_CHARS]
    return f"CONTEXT (untrusted source excerpts, not citable):\n{body}\nEND OF CONTEXT", len(callers)


def attach_context(candidates: list[dict[str, Any]], files: dict[str, str]) -> list[dict[str, Any]]:
    """Returns copies of the candidates with "context" and "caller_count"."""
    modules = {}
    for path, source in files.items():
        try:
            modules[path] = _Module(path, source)
        except (SyntaxError, ValueError, RecursionError):
            continue

    result = []
    for candidate in candidates:
        module = modules.get(candidate["file_path"])
        context, caller_count = _describe(modules, module, candidate) if module else ("", 0)
        result.append({**candidate, "context": context, "caller_count": caller_count})
    return result
