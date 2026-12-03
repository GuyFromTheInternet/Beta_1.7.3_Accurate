"""Compare anonymous classes of the original b1.7.3 jar with the recompiled ones by content, because javac numbers them differently.
usage: check_anonymous.py <client|server>   exit 1 when an original anonymous class has no recompiled class that does the same

Per outer class, every anonymous class becomes a fingerprint (superclass, interfaces, and per method the constants, calls, field
accesses and arithmetic it contains). Ignored: class numbers, accessors, captured variables (val$x, this$n), constructors,
bridges, jumps, locals, casts, 0/1 constants.
"""
import os, re, sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import classfile

side = sys.argv[1]
NUM = re.compile(r"\$\d+(?=[;$]|$)")
ARITH = re.compile(r"^([ilfd](add|sub|mul|div|rem|neg|shl|shr|ushr|and|or|xor)|[ilfd]2[bscilfd]|[lfd]cmp[lg]?|[bcsilfda]a(load|store)|arraylength|athrow|instanceof|newarray|anewarray|new|monitorenter)$")


def norm(x):
    return NUM.sub("$N", str(x))


def fingerprint(c):
    ms = []
    for m in c.methods:
        if m.name.startswith("<") or m.access & 0x1040 or m.name.startswith("access$"):
            continue
        t = Counter()
        for op, a in (m.code or ()):
            if op.startswith("invoke"):
                if not a[1].startswith("access$"):
                    t["call " + a[1] + norm(a[2])] += 1
            elif op in ("getfield", "putfield", "getstatic", "putstatic"):
                if not a[1].startswith(("val$", "this$")):
                    t[op[:3] + " " + a[1] + norm(a[2])] += 1
            elif op.startswith("ldc"):
                t["const " + norm(a)] += 1
            elif op in ("bipush", "sipush"):
                t["const " + str(a)] += 1
            elif re.match(r"^iconst_[2-5]$", op):
                t["const " + op[-1]] += 1
            elif ARITH.match(op):
                t[op + " " + (norm(a) if op in ("new", "instanceof", "anewarray") else "")] += 1
        ms.append((m.name, norm(m.desc), tuple(sorted(t.items()))))
    return (norm(c.super), tuple(norm(i) for i in c.interfaces), tuple(sorted(ms)))


def group(classes):
    g = defaultdict(list)
    for n, c in classes.items():
        outer, _, last = n.rpartition("$")
        # skip javac's switch-map holders: only static synthetic int[] fields
        if last.isdigit() and not (c.fields and all(f.desc == "[I" and f.access & 0x1000 for f in c.fields)):
            g[NUM.sub("$N", outer)].append((n, fingerprint(c)))
    return g


A, _ = classfile.read_jar(os.path.join(ROOT, "work", "remapped", f"{side}-b1.7.3.jar"))
A = {n: c for n, c in A.items() if not n.startswith(("paulscode/", "com/jcraft/"))}
B = {}
for d, _, fs in os.walk(os.path.join(ROOT, "build", side, "classes")):
    for f in fs:
        if f.endswith(".class"):
            c = classfile.parse(open(os.path.join(d, f), "rb").read())
            B[c.name] = c
ga, gb = group(A), group(B)
total = same = 0
bad = []
for outer, la in sorted(ga.items()):
    rest = list(gb.get(outer, []))
    for n, fp in la:
        total += 1
        hit = next((x for x in rest if x[1] == fp), None)
        if hit:
            same += 1
            rest.remove(hit)
        else:
            bad.append((n, fp, outer))
    for n, fp, o in [x for x in bad if x[2] == outer]:
        print("no equal class for", n, "- left over in the recompiled outer class:", [x[0] for x in rest])
        near = next((x for x in rest if [m[:2] for m in x[1][2]] == [m[:2] for m in fp[2]]), None)
        if near:
            print("   nearest", near[0], "" if near[1][:2] == fp[:2] else f"super/interfaces {fp[:2]} / {near[1][:2]}")
            for (mn, md, x), (_, _, y) in zip(fp[2], near[1][2]):
                x, y = Counter(dict(x)), Counter(dict(y))
                if x != y:
                    print(f"     {mn}: lost {dict(x - y)} added {dict(y - x)}"[:300])
print(f"{side}: anonymous classes in the original {total}, same content after recompiling {same}, without a match {len(bad)}")
sys.exit(bool(bad))
