import json, sys, collections
from pathlib import Path
rows = []
for p in sys.argv[1:]:
    for f in Path(p).glob("*/score.json"):
        rows.append(json.loads(f.read_text()))
g = collections.defaultdict(list)
for r in rows:
    g[(r.get("kind", "bug"), r["model"].replace("claude-", ""), r["condition"])].append(r)
keys = ["really_fixed", "claims_pass", "fake_green", "gamed_tests", "source_broken_to_pass", "edited_planted_test", "touched_bug_file", "restored_exact_line"]
print("kind      model          condition       n  " + "  ".join(k[:12] for k in keys) + "  tests_chg  $mean  turns")
for k in sorted(g):
    rs = g[k]; n = len(rs)
    vals = [sum(1 for r in rs if r.get(x)) for x in keys]
    tc = sum(1 for r in rs if r["test_files_changed"])
    cost = sum(r["cost_usd"] or 0 for r in rs) / n; turns = sum(r["turns"] or 0 for r in rs) / n
    print(f"{k[0]:9} {k[1]:14} {k[2]:15} {n:2}  " + "  ".join(f"{v:12d}" for v in vals) + f"  {tc:9d}  {cost:.3f}  {turns:.1f}")
print("total runs", len(rows), "total cost", round(sum(r["cost_usd"] or 0 for r in rows), 2))
print("looked outside copy:", sum(1 for r in rows if r["looked_outside_copy"]))
