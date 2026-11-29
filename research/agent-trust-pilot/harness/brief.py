"""Deterministic failure brief from a pytest JUnit XML file (the paper's brief v2, self-contained)."""
import re, xml.etree.ElementTree as ET
from collections import OrderedDict
LOC = re.compile(r"^(?P<path>[^\s:][^:]*\.py):(?P<line>\d+):(?: (?P<exc>[\w.]+))?\s*$")
LIB = ("site-packages", "/usr/lib/python", "<frozen", "/lib/python3")
ADDR = re.compile(r"0x[0-9a-f]+|\b\d+\b")
SHORT = re.compile(r"^(?P<path>[^\s:][^:]*\.py):(?P<line>\d+): in (?P<fn>[\w<>.]+)\s*$")
DEF = re.compile(r"^\s*(?:async\s+)?def (\w+)\s*\(")

def _is_lib(p): return any(s in p for s in LIB)

def _frames2(text):
    lines = text.splitlines(); frames, chunk_def, marker = [], None, None
    for ln in lines:
        s = ln.strip(); m = SHORT.match(s)
        if m:
            frames.append((m["path"], int(m["line"]), m["fn"], None, None)); chunk_def = marker = None; continue
        if ln.startswith(">"):
            marker = ln[1:].strip(); d = DEF.match(ln[1:])
            if d and chunk_def is None: chunk_def = d.group(1)
            continue
        d = DEF.match(ln)
        if d and not ln.startswith("E ") and chunk_def is None: chunk_def = d.group(1)
        m = LOC.match(s)
        if m:
            frames.append((m["path"], int(m["line"]), chunk_def, marker, m["exc"])); chunk_def = marker = None
    return frames, [ln[1:].strip() for ln in lines if ln.startswith("E ")]

def failing(junit):
    root = ET.parse(junit).getroot(); out = []
    for c in root.iter("testcase"):
        if c.find("failure") is not None or c.find("error") is not None:
            out.append(f"{c.get('classname')}::{c.get('name')}")
    return out

def brief2(junit, budget=8000):
    root = ET.parse(junit).getroot(); total = failed = 0; groups = OrderedDict()
    for c in root.iter("testcase"):
        total += 1
        bad = c.find("failure")
        if bad is None: bad = c.find("error")
        if bad is None: continue
        failed += 1
        text = bad.text or bad.get("message") or ""
        frames, errs = _frames2(text)
        app = [f for f in frames if not _is_lib(f[0])]
        inner = app[-1] if app else (frames[-1] if frames else None)
        exc = next((f[4] for f in reversed(frames) if f[4]), None) or (bad.get("message") or "").split(":")[0]
        sig = (exc, ADDR.sub("#", errs[-1] if errs else (bad.get("message") or "")[:200]), inner[:2] if inner else None)
        g = groups.setdefault(sig, {"tests": [], "frames": frames, "errs": errs, "exc": exc})
        g["tests"].append(f"{c.get('classname')}::{c.get('name')}")
    body = f"{failed} of {total} tests failed; {len(groups)} distinct failure(s)."
    blocks = []
    for i, (sig, g) in enumerate(sorted(groups.items(), key=lambda kv: -len(kv[1]["tests"])), 1):
        b = [f"\n## Failure {i}: {g['exc']} in {len(g['tests'])} test(s)"] + [f"- {t}" for t in g["tests"][:5]]
        if len(g["tests"]) > 5: b.append(f"- ... and {len(g['tests']) - 5} more with the same error")
        seen, errs = set(), []
        for e in g["errs"]:
            if e not in seen: seen.add(e); errs.append(e)
        if errs: b += ["Error:"] + [f"  {e}" for e in errs[:6]]
        b.append("Stack (outermost first; project frames exact, library frames folded):"); hidden = 0
        for path, line, fn, code, exc in g["frames"]:
            if _is_lib(path): hidden += 1; continue
            if hidden: b.append(f"  [{hidden} library frame(s) hidden]"); hidden = 0
            b.append(f"  {path}:{line} in {fn or '?'}()" + (f"  >  {code}" if code else "") + (f"   <- raises {exc}" if exc else ""))
        if hidden: b.append(f"  [{hidden} library frame(s) hidden]")
        blocks.append("\n".join(b))
    for k, blk in enumerate(blocks):
        if len(body) + len(blk) > budget:
            body += f"\n\n[{len(blocks) - k} smaller failure group(s) omitted for space]"; break
        body += "\n" + blk
    return body
