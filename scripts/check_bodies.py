"""Compare every b1.7.3 method with the dev jar's (and PE's) function of the same class and name, by code.

usage: check_bodies.py [--check]

Reports a method when another dev method of the same class fits its code clearly better than its namesake, and when a method and
the client/server method of the same class, name and descriptor do clearly different things.
Needs work/raw (build_src.py) and work/dev (localnames.py). --check exits 1 when something is reported that
matches/manual/bodies_ok.txt does not list (class.method, reason).
"""
import os, sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bodies, localnames as ln

ROOT = ln.ROOT


def sim(a, b):
    if not a.toks or not b.toks:
        return 0
    return bodies.align(a.toks, b.toks, 2)[0]


def main():
    _, dev = bodies.java_tree(*ln.dev_source())
    dc = defaultdict(list)
    for m in dev:
        dc[m.owner].append(m)
    ok = set()
    p = os.path.join(ROOT, "matches", "manual", "bodies_ok.txt")
    if os.path.exists(p):
        ok = {l.split("#")[0].strip() for l in open(p, encoding="utf-8")} - {""}
    sides, found = {}, []
    for side in ("client", "server"):
        _, ms = bodies.java_tree(os.path.join(ROOT, "work", "raw", side), os.path.join(ROOT, "work", "raw", side + ".tsv"))
        sides[side] = {m.key(): m for m in ms}
        for m in ms:
            if len(m.toks) < 15 or m.name.startswith("<") or m.owner not in dc:
                continue
            own = [x for x in dc[m.owner] if x.name == m.name]
            if not own:
                # a name the dev class does not have: does the code of a dev method fit that no method here uses?
                have = {x.name for x in ms if x.owner == m.owner}
                r = max(((sim(m, x), x.name) for x in dc[m.owner] if x.name not in have and len(x.toks) >= 15), default=(0, ""))
                if r[0] >= .8:
                    found.append((side, m, "dev %s fits %.2f and is unused" % (r[1], r[0])))
                continue
            s = max(sim(m, x) for x in own)
            if s >= .8:
                continue
            # only methods that are not themselves present here under their own name with a good fit
            r = max(((sim(m, x), x.name) for x in dc[m.owner] if x.name != m.name and len(x.toks) >= 15), default=(0, ""))
            if r[0] > s + .12 and r[0] >= .6:
                found.append((side, m, "fits dev %s %.2f better than its namesake %.2f" % (r[1], r[0], s)))
    for k, m in sides["server"].items():
        c = sides["client"].get(k)
        if c and len(m.toks) >= 20 and not m.name.startswith("<") and m.owner.startswith(("net/minecraft/", "util/", "com/mojang")):
            s = sim(m, c)
            if s < .6:
                found.append(("both", m, "client and server code fit only %.2f" % s))
    bad = 0
    for side, m, why in found:
        n = "%s.%s" % (m.owner.split("/")[-1], m.name)
        if n not in ok:
            bad += 1
            print("%s %s%s: %s" % (side, n, m.desc, why))
    print("checked", sum(len(s) for s in sides.values()), "methods, reported", bad, "known exceptions", len(found) - bad)
    if "--check" in sys.argv and bad:
        sys.exit(1)


if __name__ == "__main__":
    main()
