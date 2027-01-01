import ast
import math
import operator
from typing import Any, Dict

META = {
    "id": "engineering_calc",
    "title": "Инженерный калькулятор",
    "description": "Точные математические и инженерные расчёты по формулам и переменным на Python (тригонометрия, степени, корни, логарифмы) без ошибок устного счёта.",
    "category": "engineering",
    "app_name": "Python Math Engine",
    "console_type": "Safe AST Evaluator",
    "policy": "allow_only",
    "allowed_actions": ["calculate"],
    "blocked_actions": [],
    "supports_self_debug": False,
    "dependencies": [],
    "ui_controls": [],
}

_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: lambda x,y: math.pow(float(x),float(y)),
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}

_FUNCS = {
    "sin": math.sin, "cos": math.cos, "tan": math.tan,
    "asin": math.asin, "acos": math.acos, "atan": math.atan,
    "sqrt": math.sqrt, "log": math.log, "log10": math.log10,
    "exp": math.exp, "abs": abs, "round": round, "radians": math.radians, "degrees": math.degrees,
}

_CONSTS = {"pi": math.pi, "e": math.e}


def _eval_node(node: ast.AST, env: Dict[str, float]) -> float:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, env)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id in env:
            return float(env[node.id])
        if node.id in _CONSTS:
            return _CONSTS[node.id]
        raise ValueError(f"Неизвестная переменная: {node.id}")
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval_node(node.left, env), _eval_node(node.right, env))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval_node(node.operand, env))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS:
        args = [_eval_node(a, env) for a in node.args]
        return float(_FUNCS[node.func.id](*args))
    raise ValueError("Недопустимое выражение")


def handle(action: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    expr = str(payload.get("expression") or payload.get("formula") or "").strip().replace("^", "**").replace(",", ".")
    if not expr:
        return {"status": "error", "message": "Не передана формула (expression)."}
    raw_vars = payload.get("variables") or {}
    env = {str(k): float(v) for k, v in raw_vars.items()} if isinstance(raw_vars, dict) else {}
    try:
        tree = ast.parse(expr, mode="eval")
        val = _eval_node(tree, env)
        rounded = round(val, 6)
        return {"status": "ok", "expression": expr, "variables": env, "result": rounded, "summary": f"{expr} = {rounded}"}
    except Exception as e:
        return {"status": "error", "message": f"Ошибка расчёта: {e}"}
