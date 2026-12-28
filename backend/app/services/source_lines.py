"""One definition of "a source line" for analysis, prompts and validation.

Python's tokenizer (and so ast line numbers) breaks lines only on \\r\\n, \\r and
\\n. str.splitlines() also breaks on form feed and others, which shifts numbers.
"""

import ast
import re
import textwrap

_NEWLINE = re.compile(r"\r\n|\r|\n")
_ODD_SEPARATORS = re.compile("[\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]")


def split_source_lines(source: str) -> list[str]:
    lines = _NEWLINE.split(source)
    if lines and lines[-1] == "":
        lines.pop()
    return [_ODD_SEPARATORS.sub(" ", line) for line in lines]


def docstring_only_lines(source: str) -> set[int]:
    """1-based line numbers that hold nothing but a docstring or bare string."""
    lines = split_source_lines(source)
    text = "\n".join(lines)
    for candidate, shift in ((text, 0), ("if True:\n" + textwrap.indent(textwrap.dedent(text), "    "), 1)):
        try:
            tree = ast.parse(candidate)
            break
        except (SyntaxError, ValueError):
            continue
    else:
        return {n for n, line in enumerate(lines, 1) if line.strip().startswith(('"""', "'''"))}

    parsed = split_source_lines(candidate)
    found: set[int] = set()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)):
            continue
        for number in range(node.lineno, node.end_lineno + 1):
            # ast column offsets count UTF-8 bytes.
            raw = parsed[number - 1].encode()
            before = raw[:node.col_offset] if number == node.lineno else b""
            after = raw[node.end_col_offset:] if number == node.end_lineno else b""
            rest = after.strip().lstrip(b";").strip()
            if not before.strip() and (not rest or rest.startswith(b"#")):
                found.add(number - shift)
    return found
