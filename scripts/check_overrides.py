"""Every bridge method of the original b1.7.3 jar must exist in the recompiled class (otherwise an override was lost).
usage: check_overrides.py <client|server>   exit 1 when one is missing. Anonymous classes are matched by superclass and members."""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import classfile

side = sys.argv[1]
A, _ = classfile.read_jar(os.path.join(ROOT, "work", "remapped", f"{side}-b1.7.3.jar"))
B = {}
base = os.path.join(ROOT, "build", side, "classes")
for d, _, fs in os.walk(base):
    for f in fs:
        if f.endswith(".class"):
            c = classfile.parse(open(os.path.join(d, f), "rb").read())
            B[c.name] = c
A = {c.name: c for c in (A.values() if isinstance(A, dict) else A)}
BRIDGE, SYN = 0x40, 0x1000


def anon(n):
    return n.rsplit("$", 1)[-1].isdigit() and "$" in n


missing, checked, unmatched = [], 0, []
for n, a in sorted(A.items()):
    if n.startswith(("paulscode/", "com/jcraft/")):
        continue
    br = [m for m in a.methods if m.access & BRIDGE]
    if not br:
        continue
    b = B.get(n)
    if b is None or (anon(n) and (b.super != a.super or {m.name for m in b.methods} != {m.name for m in a.methods})):
        outer = n.rsplit("$", 1)[0]
        cand = [x for k, x in B.items() if k.startswith(outer + "$") and k[len(outer) + 1:].isdigit() and x.super == a.super and x.interfaces == a.interfaces
                and {(m.name, m.desc) for m in a.methods if not m.name.startswith("<")} <= {(m.name, m.desc) for m in x.methods}]
        if cand:
            checked += len(br)
            continue
        unmatched.append(n)
        continue
    have = {(m.name, m.desc) for m in b.methods}
    for m in br:
        checked += 1
        if (m.name, m.desc) not in have:
            missing.append(f"{n}.{m.name}{m.desc}")
print(f"{side}: bridge methods checked {checked}, missing {len(missing)}, classes without a counterpart {len(unmatched)}")
for x in missing + ["(no counterpart) " + u for u in unmatched]:
    print("  ", x)
sys.exit(bool(missing or unmatched))
