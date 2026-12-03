"""List placeholder groups with owner, flags, builds and what the bytecode shows. usage: leftover.py [new|old]"""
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
groups = defaultdict(list)
for l, v in N.items():
    if v[1] == "placeholder":
        groups[v[3]].append(l)


def nm(b, k, key):
    l = L.get(f"{b}|{k}|{key}")
    return N[l][0] if l in N else key


def cls(b, c):
    return nm(b, "c", c).rsplit("/", 1)[-1]


def desc(b, d):
    return matcher.DESC_CLS.sub(lambda m: cls(b, m.group(1)) + ",", d)


rows = []
for g, ls in groups.items():
    ns = [n for l in ls for n in nodes[l] if not n.startswith("dev:")]
    bs = {n.split("|")[0] for n in ns}
    new = any(b.endswith(":b1.7.3") for b in bs)
    if len(sys.argv) > 1 and (sys.argv[1] == "new") != new:
        continue
    ns.sort(key=lambda n: (n.startswith("server"), -ORDER.index(n.split("|")[0])))
    b, k, key = ns[0].split("|", 2)
    J = match_pair.load(b)
    span = f"{len(bs)} builds, latest {b}"
    if k == "m":
        mk = matcher.parse_mkey(key)
        m = J.methods[mk]
        calls = []
        for op, a in (m.code or ()):
            if op.startswith(("invoke", "get", "put")) and isinstance(a, tuple):
                kk = "m" if op.startswith("invoke") else "f"
                sep = "" if kk == "m" else ":"
                calls.append(op[:4] + " " + cls(b, a[0]) + "." + nm(b, kk, f"{a[0]}.{a[1]}{sep}{a[2]}"))
            elif op.startswith("ldc") and isinstance(a, tuple):
                calls.append(repr(a[1]))
        rows.append((cls(b, mk[0]), f"{N[ls[0]][0]} {desc(b, mk[2])} acc={m.access:x} len={len(m.code or ())} [{span}] {key} :: " + "; ".join(calls[:9])))
    elif k == "f":
        fk = matcher.parse_fkey(key)
        f = next(x for x in J.classes[fk[0]].fields if (x.name, x.desc) == fk[1:])
        uses = []
        for mk, m in J.methods.items():
            for op, a in (m.code or ()):
                if op.startswith(("get", "put")) and isinstance(a, tuple) and tuple(a) == fk:
                    u = ("w " if op.startswith("put") else "r ") + cls(b, mk[0]) + "." + nm(b, "m", f"{mk[0]}.{mk[1]}{mk[2]}")
                    if u not in uses:
                        uses.append(u)
        rows.append((cls(b, fk[0]), f"{N[ls[0]][0]} {desc(b, fk[2])} acc={f.access:x} [{span}] {key} :: " + "; ".join(uses[:7])))
for o, r in sorted(rows):
    print(o, "|", r)
