import ast
import re
import textwrap
from typing import Any

# The same line breaks the tokenizer uses, keeping each line's ending.
_LINE = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$")


def _segment(lines: list[str], node: ast.AST, *, padded: bool = False) -> str:
    """ast.get_source_segment over lines split once, instead of once per call,
    which made large files quadratic."""
    first, last = node.lineno - 1, node.end_lineno - 1
    start, end = node.col_offset, node.end_col_offset  # UTF-8 byte offsets
    if first == last:
        return lines[first].encode()[start:end].decode()
    encoded = lines[first].encode()
    head = encoded[start:].decode()
    if padded:
        head = re.sub(r"[^\f\t]", " ", encoded[:start].decode()) + head
    tail = lines[last].encode()[:end].decode()
    return head + "".join(lines[first + 1:last]) + tail


class AnalysisError(Exception):
    pass


class FunctionEvidenceVisitor(ast.NodeVisitor):
    """Collect evidence from one function without entering nested scopes."""

    def __init__(self, root: ast.AST, lines: list[str]):
        self.root = root
        self.lines = lines
        self.returns = []
        self.calls = []

    def visit_FunctionDef(self, node):
        if node is not self.root:
            return
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node):
        if node is not self.root:
            return
        self.generic_visit(node)

    def visit_ClassDef(self, node):
        return

    def visit_Return(self, node):
        self.returns.append({
            "line": node.lineno,
            "expression": (
                _segment(self.lines, node.value)
                if node.value else None
            ),
        })
        self.generic_visit(node)

    def visit_Call(self, node):
        self.calls.append({
            "name": ast.unparse(node.func),
            "line": node.lineno,
            "source": _segment(self.lines, node),
        })
        self.generic_visit(node)


def _scopes(tree: ast.AST) -> dict[ast.AST, tuple[str | None, bool]]:
    """Function node -> (name of the class that directly owns it, is it nested)."""
    found: dict[ast.AST, tuple[str | None, bool]] = {}

    def walk(node, owner: str | None, inside_function: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found[child] = (owner, inside_function)
                walk(child, None, True)
            elif isinstance(child, ast.ClassDef):
                walk(child, child.name, inside_function)
            else:
                walk(child, owner, inside_function)

    walk(tree, None, False)
    return found


def _function_source(lines: list[str], node: ast.AST) -> str:
    """The function without its class indentation. Line numbers are unchanged."""
    dedented = textwrap.dedent(_segment(lines, node, padded=True))
    try:
        ast.parse(dedented)
        return dedented
    except SyntaxError:
        # A multi-line string at column 0 stops dedent from working.
        return _segment(lines, node)


def analyse_python_file(file_path: str, source_code: str) -> dict[str, Any]:
    try:
        tree = ast.parse(source_code)
    except SyntaxError as exc:
        raise AnalysisError(
            f"Could not parse {file_path}: {exc.msg} at line {exc.lineno}"
        ) from exc

    functions = []
    classes = []
    imports = []
    scopes = _scopes(tree)
    lines = _LINE.findall(source_code)

    for node in ast.walk(tree):

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):

            visitor = FunctionEvidenceVisitor(node, lines)
            visitor.visit(node)

            class_name, is_nested = scopes[node]
            functions.append({
                "name": node.name,
                "class_name": class_name,
                "qualified_name": f"{class_name}.{node.name}" if class_name else node.name,
                "is_nested": is_nested,
                "line": node.lineno,
                "end_line": node.end_lineno,
                "arguments": [
                    arg.arg for arg in node.args.args
                ],
                "is_async": isinstance(node, ast.AsyncFunctionDef),
                "docstring": ast.get_docstring(node),

                # New function-level evidence
                "source": _function_source(lines, node),
                "returns": visitor.returns,
                "calls": visitor.calls,
                "decorators": [
                    ast.unparse(decorator)
                    for decorator in node.decorator_list
                ],
                "argument_annotations": {
                    arg.arg: ast.unparse(arg.annotation)
                    for arg in (
                        node.args.posonlyargs
                        + node.args.args
                        + node.args.kwonlyargs
                    )
                    if arg.annotation is not None
                },
                "return_annotation": (
                    ast.unparse(node.returns)
                    if node.returns else None
                ),
            })

        elif isinstance(node, ast.ClassDef):
            classes.append({
                "name": node.name,
                "line": node.lineno,
                "end_line": node.end_lineno,
                "bases": [
                    ast.unparse(base) for base in node.bases
                ],
                "methods": [
                    child.name
                    for child in node.body
                    if isinstance(
                        child,
                        (ast.FunctionDef, ast.AsyncFunctionDef)
                    )
                ],
                "docstring": ast.get_docstring(node),
            })

        elif isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)

        elif isinstance(node, ast.ImportFrom):
            imports.append(node.module or "")

    return {
        "file_path": file_path,
        "functions": functions,
        "classes": classes,
        "imports": sorted(set(imports)),
        "function_count": len(functions),
        "class_count": len(classes),
        "import_count": len(set(imports)),
    }


def analyse_repository(files: dict[str, str]) -> dict[str, Any]:
    results = []
    errors = []

    for file_path, source_code in files.items():
        try:
            results.append(
                analyse_python_file(file_path, source_code)
            )
        except AnalysisError as exc:
            errors.append(str(exc))

    return {
        "files_analysed": len(results),
        "files_failed": len(errors),
        "total_functions": sum(
            item["function_count"] for item in results
        ),
        "total_classes": sum(
            item["class_count"] for item in results
        ),
        "files": results,
        "errors": errors,
    }