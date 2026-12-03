"""Enum constants keep their source name as a string in every jar (ProGuard only renames the field). Report mapped names that
differ from it. usage: check_enums.py   exit 1 on a difference that names/enum_exceptions.txt does not explain"""
import json, os, sys
from collections import defaultdict
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import match_pair, names as namesmod

ex = os.path.join(ROOT, "names", "enum_exceptions.txt")
allowed = {l.split("#")[0].split()[0] for l in open(ex, encoding="utf-8") if l.split("#")[0].strip()} if os.path.exists(ex) else set()
L = json.load(open(os.path.join(ROOT, "work", "lineage.json")))
N = json.load(open(os.path.join(ROOT, "work", "names.json")))
diff, checked = defaultdict(list), 0
for b in namesmod.builds():
    J = match_pair.load(b)
    for c in J.classes.values():
        if c.super != "java/lang/Enum" or c.name in J.lib:
            continue
        cl = J.methods.get((c.name, "<clinit>", "()V"))
        last = None
        for op, a in (cl.code if cl else ()):
            if op == "new":
                last = None
            elif op.startswith("ldc") and isinstance(a, tuple) and a[0] == "s" and last is None:
                last = a[1]
            elif op == "putstatic" and a[0] == c.name and a[2] == f"L{c.name};" and last:
                lid = L[f"{b}|f|{a[0]}.{a[1]}:{a[2]}"]
                checked += 1
                cn = N[L[f"{b}|c|{c.name}"]][0].rsplit("/", 1)[-1]
                if N[lid][0] != last:
                    diff[(cn, N[lid][0], last, N[lid][1])].append(b)
                last = None
bad = 0
print(f"enum constants checked: {checked}")
for (c, n, s, tag), bs in sorted(diff.items()):
    ok = f"{c}.{n}" in allowed
    bad += not ok
    print(f"  {c}.{n} [{tag}] is \"{s}\" in {len(bs)} builds ({bs[0]} .. {bs[-1]})" + ("  (explained)" if ok else ""))
sys.exit(bool(bad))
