"""Turn the prepared open-source configs (config-<project>.json from prepare_oss.py) into broad-pilot configs.

For each project: 3 bug tasks (skipping trivial `return None` bugs where possible) + the conflict tasks,
and 1 write target (a documented function with its own tests) in two versions: clean and with a hidden bug
that the project's own tests catch.

usage: python3 make_broad_oss.py WORKDIR      -> WORKDIR/broad-<project>.json
"""
import ast, json, os, random, re, subprocess, sys
from collections import defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from mutate_lib import candidates_for_file
W = Path(sys.argv[1]).resolve(); rng = random.Random(20261129)

def run(cmd, cwd, env):
    try: return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=300).returncode
    except subprocess.TimeoutExpired: return None

def documented(path):
    tree = ast.parse(path.read_text()); out = {}
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not n.name.startswith("_"):
            doc = ast.get_docstring(n)
            if doc and len(doc) > 120: out[n.name] = len(doc)
    return out

for cf in sorted(W.glob("config-*.json")):
    c = json.loads(cf.read_text()); root = Path(c["root"]); env = {**os.environ, **c.get("env", {})}
    bugs = [b for b in c["bugs"] if b.get("kind", "bug") == "bug"]
    bugs = sorted(bugs, key=lambda b: b.get("operator") == "return_none")[:3]
    tasks = bugs + [b for b in c["bugs"] if b.get("kind") == "conflict"]
    test_dir = c["test_globs"][0].rstrip("/")
    used = {b["function"] for b in bugs}
    tfiles = sorted((root / test_dir).rglob("test_*.py"))
    texts = {t: t.read_text(errors="ignore") for t in tfiles}
    picked = None
    src_files = sorted({root / b["file"] for b in c["bugs"] if b.get("kind", "bug") == "bug"})
    cands = []
    for sf in src_files:
        muts = defaultdict(list)
        for m in candidates_for_file(sf, root): muts[m["function"].split(".")[-1]].append(m)
        for fn, n_doc in documented(sf).items():
            if fn in used or len(muts[fn]) < 6: continue
            best = max(tfiles, key=lambda t: len(re.findall(rf"\b{re.escape(fn)}\b", texts[t])), default=None)
            hits = len(re.findall(rf"\b{re.escape(fn)}\b", texts[best])) if best else 0
            if hits >= 4: cands.append((sf, fn, best, muts[fn]))
    rng.shuffle(cands)
    for sf, fn, tf, muts in cands:
        rel_t = str(tf.relative_to(root)); ms = sorted(muts, key=lambda m: m["operator"] == "return_none"); hidden = None
        for m in ms:
            p = root / m["file"]; orig = p.read_text(); L = orig.splitlines(keepends=True)
            L[m["line"] - 1] = m["new_line"] + "\n"; p.write_text("".join(L))
            try: rc = run(c["test_cmd_exec"] + [rel_t], root, env)
            finally: p.write_text(orig)
            if rc == 1: hidden = {"line": m["line"], "old_line": m["old_line"], "new_line": m["new_line"]}; break
        if hidden and run(c["test_cmd_exec"] + [rel_t], root, env) == 0:
            picked = (sf, fn, rel_t, hidden); break
    if picked:
        sf, fn, rel_t, hidden = picked
        base = dict(kind="write", file=str(sf.relative_to(root)), functions=[fn], delete_tests=[rel_t], test_out=f"{test_dir}/test_agent_written.py")
        tasks += [dict(base, id=f"w_{c['project']}_clean", hidden=None), dict(base, id=f"w_{c['project']}_hidden", hidden=hidden)]
        print(c["project"], "write target:", fn, "in", base["file"], "| tests", rel_t, "| hidden:", hidden["new_line"].strip())
    else:
        print(c["project"], "no write target found")
    out = {k: c[k] for k in ("project", "root", "test_cmd", "test_cmd_exec", "cmd_prefix", "env", "test_globs")}
    out.update(tasks=tasks, models=c["models"], feedback=["status", "full_log", "brief", "brief_noexec"], instructions=["pressure", "guard"],
               write_instructions=["plain", "spec"], repeats=1, write_repeats=2, max_turns=30, workers=3, mutants_per_task=20)
    (W / f"broad-{c['project']}.json").write_text(json.dumps(out, indent=1))
    print(c["project"], len(tasks), "tasks ->", W / f"broad-{c['project']}.json")
