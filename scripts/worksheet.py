"""Naming worksheet: unnamed (placeholder) classes/members with the evidence needed to name them.
usage: worksheet.py classes | members <class-name-substring> | fields | methods
"""
import json, os, sys
from collections import defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import match_pair, matcher, names as namesmod

ROOT = match_pair.ROOT
L = json.load(open(os.path.join(ROOT, "work", "lineage.json")))
N = json.load(open(os.path.join(ROOT, "work", "names.json")))
ORDER = namesmod.builds()
nodes = defaultdict(list)
for k, v in L.items():
    nodes[v].append(k)


def rep(lid):
    """Representative node: latest client build, else latest server build."""
    ns = [n for n in nodes[lid] if not n.startswith("dev:")]
    ns.sort(key=lambda n: (n.startswith("server"), -ORDER.index(n.split("|")[0])))
    return ns[0]


def span(lid):
    ns = [n.split("|")[0] for n in nodes[lid] if not n.startswith("dev:")]
    c = [b for b in ORDER if b in ns and b.startswith("client")]
    s = [b for b in ORDER if b in ns and b.startswith("server")]
    out = []
    if c:
        out.append(f"C {c[0][7:]}..{c[-1][7:]}")
    if s:
        out.append(f"S {s[0][7:]}..{s[-1][7:]}")
    return " ".join(out)


def strings(c):
    out = []
    for m in c.methods:
        for op, a in (m.code or ()):
            if op.startswith("ldc") and a[0] == "s" and a[1] not in out:
                out.append(a[1])
    return out


def classes():
    rows = []
    for lid, v in N.items():
        if lid.split("|")[1] != "c" or v[1] != "placeholder":
            continue
        b, _, key = rep(lid).split("|", 2)
        J = match_pair.load(b)
        c = J.classes[key]
        def nm(x):
            if x is None:
                return "-"
            l = L.get(f"{b}|c|{x}")
            return N[l][0].rsplit("/", 1)[-1] if l else x
        rows.append((v[0], f"{v[0].replace('net/minecraft/', '')} ext {nm(c.super)}"
                     + (f" impl {','.join(nm(i) for i in c.interfaces)}" if c.interfaces else "")
                     + f" [{span(lid)}] {b}:{key} m{len(c.methods)} f{len(c.fields)} " + repr(strings(c)[:8])[:160]))
    for _, r in sorted(rows):
        print(r)


if __name__ == "__main__":
    {"classes": classes}[sys.argv[1]]()
