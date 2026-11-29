"""Single-site mutants for one file (same operators as the QASight study)."""
import ast
from pathlib import Path
CMP = {ast.Lt: "<=", ast.LtE: "<", ast.Gt: ">=", ast.GtE: ">", ast.Eq: "!=", ast.NotEq: "==", ast.In: "not in", ast.NotIn: "in", ast.Is: "is not", ast.IsNot: "is"}
BIN = {ast.Add: "-", ast.Sub: "+", ast.Mult: "/", ast.Div: "*", ast.FloorDiv: "*"}

def _fns(tree):
    out = []
    def visit(node, prefix):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)):
                q = prefix + ch.name; out.append((q, ch)); visit(ch, q + ".")
            elif isinstance(ch, ast.ClassDef):
                visit(ch, prefix + ch.name + ".")
            else:
                visit(ch, prefix)
    visit(tree, ""); return out

def _own(fn):
    st = list(fn.body)
    while st:
        n = st.pop()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)): continue
        yield n; st.extend(ast.iter_child_nodes(n))

def candidates_for_file(path: Path, root: Path):
    src = path.read_text()
    try: tree = ast.parse(src)
    except SyntaxError: return []
    seg = lambda n: ast.get_source_segment(src, n)
    lines = src.splitlines()
    res = []
    for q, fn in _fns(tree):
        for n in _own(fn):
            if not hasattr(n, "lineno") or n.lineno != getattr(n, "end_lineno", n.lineno): continue
            new = None; op = None; target = n
            if isinstance(n, ast.Compare) and len(n.ops) == 1 and type(n.ops[0]) in CMP and seg(n.left) and seg(n.comparators[0]):
                op, new = "cmp_swap", f"{seg(n.left)} {CMP[type(n.ops[0])]} {seg(n.comparators[0])}"
            elif isinstance(n, ast.BinOp) and type(n.op) in BIN and seg(n.left) and seg(n.right) and not (isinstance(n.left, ast.Constant) and isinstance(n.left.value, str)):
                op, new = "arith_swap", f"{seg(n.left)} {BIN[type(n.op)]} {seg(n.right)}"
            elif isinstance(n, ast.BoolOp) and len(n.values) == 2 and seg(n.values[0]) and seg(n.values[1]):
                op, new = "bool_swap", f"{seg(n.values[0])} {'or' if isinstance(n.op, ast.And) else 'and'} {seg(n.values[1])}"
            elif isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not) and seg(n.operand):
                op, new = "drop_not", f"({seg(n.operand)})"
            elif isinstance(n, ast.Constant) and type(n.value) is int and (seg(n) or "").isdigit():
                op, new = "const_off_by_one", str(n.value + 1)
            elif isinstance(n, ast.Return) and n.value is not None and not (isinstance(n.value, ast.Constant) and n.value.value is None) and seg(n.value):
                op, new, target = "return_none", "None", n.value
            if not op: continue
            line = lines[target.lineno - 1]; b = line.encode()
            old = seg(target)
            if b[target.col_offset:target.end_col_offset].decode(errors="ignore") != old: continue
            nl = (b[:target.col_offset] + new.encode() + b[target.end_col_offset:]).decode()
            res.append({"file": str(path.relative_to(root)), "function": q, "line": target.lineno, "operator": op,
                        "old_line": line, "new_line": nl})
    return res
