"""Safe AST-based calculator tool (no eval/exec or arbitrary Python execution)."""

import ast
import math
import operator
from typing import Any, Callable, Dict, Optional

from pydantic import BaseModel, Field, ValidationError

from app.tools.base import BaseTool, ToolResult

_BINARY_OPS: Dict[type, Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_UNARY_OPS: Dict[type, Callable[[float], float]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_SAFE_FUNCTIONS: Dict[str, Callable[..., float]] = {
    "abs": abs,
    "round": round,
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
    "ceil": math.ceil,
    "floor": math.floor,
}

_SAFE_CONSTANTS: Dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
}

_MAX_EXPONENT = 1000


class CalculatorInput(BaseModel):
    """Validated input schema for CalculatorTool."""

    expression: str = Field(..., min_length=1, max_length=256)


def _eval_ast_node(node: ast.AST) -> float:
    """Recursively evaluate a strictly allowlisted arithmetic AST."""
    if isinstance(node, ast.Expression):
        return _eval_ast_node(node.body)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        raise ValueError(f"Unsupported constant type: {type(node.value).__name__}")

    if isinstance(node, ast.Name):
        if node.id in _SAFE_CONSTANTS:
            return _SAFE_CONSTANTS[node.id]
        raise ValueError(f"Unknown identifier: '{node.id}'")

    if isinstance(node, ast.UnaryOp):
        op_fn = _UNARY_OPS.get(type(node.op))
        if op_fn is None:
            raise ValueError(f"Unsupported unary operator: {type(node.op).__name__}")
        return op_fn(_eval_ast_node(node.operand))

    if isinstance(node, ast.BinOp):
        op_fn = _BINARY_OPS.get(type(node.op))
        if op_fn is None:
            raise ValueError(f"Unsupported binary operator: {type(node.op).__name__}")
        left = _eval_ast_node(node.left)
        right = _eval_ast_node(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > _MAX_EXPONENT:
            raise ValueError("Exponent exceeds safe limit.")
        return op_fn(left, right)

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in _SAFE_FUNCTIONS:
            raise ValueError("Only safe math functions are permitted.")
        if node.keywords:
            raise ValueError("Keyword arguments are not supported in calculator.")
        args = [_eval_ast_node(arg) for arg in node.args]
        return float(_SAFE_FUNCTIONS[node.func.id](*args))

    raise ValueError(f"Disallowed expression element: {type(node).__name__}")


class CalculatorTool(BaseTool):
    """Performs safe arithmetic and basic scientific calculations."""

    name = "calculator"
    description = (
        "Evaluate mathematical expressions safely using arithmetic (+, -, *, /, //, %, **) "
        "and basic math functions (sqrt, abs, round, sin, cos, tan, log, log10, exp, ceil, floor)."
    )
    permission = "read"
    is_external = False
    idempotent = True
    input_schema = {
        "type": "object",
        "properties": {
            "expression": {
                "type": "string",
                "description": "Mathematical expression to evaluate, e.g. '(12 + 8) * 3 / 2'",
            }
        },
        "required": ["expression"],
    }

    def execute(self, params: Dict[str, Any], user_id: Optional[str] = None) -> ToolResult:
        try:
            validated = CalculatorInput(**params)
        except ValidationError as exc:
            return ToolResult(
                tool_name=self.name,
                success=False,
                error=f"Invalid calculator input: {exc}",
            )

        expr = validated.expression.strip()
        try:
            parsed = ast.parse(expr, mode="eval")
            value = _eval_ast_node(parsed)
            # Return int if exact integer value for cleaner output
            clean_value: Any = int(value) if value.is_integer() else round(value, 10)
            return ToolResult(
                tool_name=self.name,
                success=True,
                output={"expression": expr, "result": clean_value},
            )
        except ZeroDivisionError:
            return ToolResult(
                tool_name=self.name,
                success=False,
                error="Division by zero is not allowed.",
            )
        except Exception as exc:
            return ToolResult(
                tool_name=self.name,
                success=False,
                error=f"Calculation failed: {exc}",
            )
