"""Exact decimal arithmetic, so the model never does sums itself."""
import ast
import operator
from decimal import Decimal

OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
FUNCS = {"min": min, "max": max}


def calculate(expression: str) -> str:
    """Evaluate + - * / with brackets, min() and max(). Returns the exact result (no rounding to cents)."""
    if len(expression) > 2000:
        raise ValueError("expression too long")

    def walk(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return Decimal(str(node.value))
        if isinstance(node, ast.BinOp) and type(node.op) in OPS:
            return OPS[type(node.op)](walk(node.left), walk(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -walk(node.operand)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCS
                and len(node.args) >= 2 and not node.keywords):
            return FUNCS[node.func.id](walk(a) for a in node.args)
        raise ValueError(f"not allowed in a calculation: {ast.dump(node)[:60]}")

    return f"{walk(ast.parse(expression, mode='eval').body).normalize():f}"
