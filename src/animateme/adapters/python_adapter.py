"""Constrained Python adapter.

Only a literal data document and the optional ``animateme.dsl`` import are
accepted. The AST is interpreted without ``exec`` or ``eval``.
"""

from __future__ import annotations

import ast

from ..errors import EngineIssue, InputAdapterError
from ..ir import AnimationDocument
from .base import InputAdapter


ALLOWED_CALLS = {"animation", "document"}


class _SafeEvaluator:
    def __init__(self) -> None:
        self.names: dict[str, object] = {}

    def value(self, node: ast.AST) -> object:
        if isinstance(node, ast.Constant) and isinstance(node.value, (str, int, float, bool, type(None))):
            return node.value
        if isinstance(node, (ast.List, ast.Tuple)):
            return [self.value(item) for item in node.elts]
        if isinstance(node, ast.Dict):
            if any(key is None for key in node.keys):
                raise ValueError("dictionary unpacking is not allowed")
            return {str(self.value(key)): self.value(value) for key, value in zip(node.keys, node.values)}
        if isinstance(node, ast.Name) and node.id in self.names:
            return self.names[node.id]
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            operand = self.value(node.operand)
            if isinstance(operand, (int, float)):
                return -operand if isinstance(node.op, ast.USub) else operand
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ALLOWED_CALLS:
            if len(node.args) != 1 or node.keywords:
                raise ValueError(f"{node.func.id}() accepts exactly one positional object")
            return self.value(node.args[0])
        raise ValueError(f"unsupported Python syntax: {type(node).__name__}")

    def run(self, tree: ast.Module) -> object:
        result: object | None = None
        for node in tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                if isinstance(node, ast.ImportFrom) and node.module == "animateme.dsl":
                    continue
                raise ValueError("only `from animateme.dsl import ...` is allowed")
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                self.names[node.targets[0].id] = self.value(node.value)
                continue
            if isinstance(node, ast.Expr):
                candidate = self.value(node.value)
                if isinstance(candidate, dict):
                    result = candidate
                continue
            raise ValueError(f"unsupported top-level Python syntax: {type(node).__name__}")
        if not isinstance(result, dict):
            raise ValueError("script must contain animation({...}) or document({...})")
        return result


class PythonAdapter(InputAdapter):
    name = "python-safe-dsl"
    extensions = (".py",)

    def parse(self, source: str, *, source_path: str | None = None) -> AnimationDocument:
        try:
            tree = ast.parse(source, filename=source_path or "<animation>")
            value = _SafeEvaluator().run(tree)
        except (SyntaxError, ValueError) as exc:
            location = f"line {exc.lineno}, column {exc.offset}" if isinstance(exc, SyntaxError) else "$"
            raise InputAdapterError("Python input was rejected by the safe DSL adapter", issues=[EngineIssue("UNSAFE_OR_INVALID_PYTHON", str(exc), location, "Use literals and animation({...}); arbitrary imports, loops, calls, and code execution are not supported.")]) from exc
        return AnimationDocument.from_dict(value)
