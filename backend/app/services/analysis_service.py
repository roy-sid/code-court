import ast
from typing import Any


class AnalysisError(Exception):
    pass


class FunctionEvidenceVisitor(ast.NodeVisitor):
    """Collect evidence from one function without entering nested scopes."""

    def __init__(self, root: ast.AST, source_code: str):
        self.root = root
        self.source_code = source_code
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
                ast.get_source_segment(self.source_code, node.value)
                if node.value else None
            ),
        })
        self.generic_visit(node)

    def visit_Call(self, node):
        self.calls.append({
            "name": ast.unparse(node.func),
            "line": node.lineno,
            "source": ast.get_source_segment(self.source_code, node),
        })
        self.generic_visit(node)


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

    for node in ast.walk(tree):

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):

            visitor = FunctionEvidenceVisitor(node, source_code)
            visitor.visit(node)

            functions.append({
                "name": node.name,
                "line": node.lineno,
                "end_line": node.end_lineno,
                "arguments": [
                    arg.arg for arg in node.args.args
                ],
                "is_async": isinstance(node, ast.AsyncFunctionDef),
                "docstring": ast.get_docstring(node),

                # New function-level evidence
                "source": ast.get_source_segment(source_code, node),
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