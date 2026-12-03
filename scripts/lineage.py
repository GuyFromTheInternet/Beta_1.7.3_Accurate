"""Union all pairwise matches into lineages (one lineage = one class/method/field across builds).

Edges are applied strongest first; an edge is rejected if it would put two members of the same build
into one lineage. Output: work/lineage.json  {"<build>|<kind>|<key>": "<lineage id>"} plus a conflict report.
"""
import glob, json, os, re, sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STRENGTH = {"manual": 10, "anchor": 9.5, "fixed": 9, "exact": 8, "hier": 7, "vote": 6, "fuzzy": 4, "type-unique": 2,
            "vote-weak": 3, "hier-weak": 3, "fuzzy-sig": 3.5, "fuzzy-sig-weak": 2, "sandwich": 3.4, "sandwich-weak": 1.5, "exact-weak": 3.2, "fixed-weak": 3.2, "fuzzy-weak": 2, "type-unique-weak": 1}


def build_order():
    b = json.load(open(os.path.join(ROOT, "builds.json")))
    return ["dev:dev"] + [f"client:{e['id']}" for e in b["client"]] + [f"server:{e['id']}" for e in b["server"]]


class UF:
    def __init__(self):
        self.p = {}
        self.builds = {}

    def find(self, x):
        p = self.p
        if x not in p:
            p[x] = x
            self.builds[x] = {x.split("|", 1)[0]}
            return x
        r = x
        while p[r] != r:
            r = p[r]
        while p[x] != r:
            p[x], x = r, p[x]
        return r

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return True
        if self.builds[ra] & self.builds[rb]:
            return False
        if len(self.builds[ra]) < len(self.builds[rb]):
            ra, rb = rb, ra
        self.p[rb] = ra
        self.builds[ra] |= self.builds.pop(rb)
        return True


def cycle_check(edges):
    """Find client-step/server-step/cross 4-cycles that do not commute; demote the least supported edge.

    Returns the set of (a, b) edges to demote."""
    bj = json.load(open(os.path.join(ROOT, "builds.json")))
    prev = {f"client:{e['id']}": ("dev:dev" if e.get("prev") == "dev" else f"client:{e['prev']}") for e in bj["client"] if e.get("prev")}
    prev.update({f"server:{e['id']}": f"server:{e['prev']}" for e in bj["server"] if e.get("prev")})
    pairs = [(f"client:{e['pair']}", f"server:{e['id']}") for e in bj["server"] if e.get("pair")]
    # edge maps per (A build, B build, kind): node -> (node, strength)
    emap = defaultdict(dict)
    for s, a, b, why in edges:
        if b is None:
            continue
        ba, bb = a.split("|", 1)[0], b.split("|", 1)[0]
        emap[(ba, bb)][a] = (b, s, why)

    def path(x, y):
        """List of (A,B) build steps from x to y along prev links, or None."""
        steps, cur = [], y
        while cur != x:
            if cur not in prev:
                return None
            steps.append((prev[cur], cur))
            cur = prev[cur]
        return list(reversed(steps))

    def walk(node, steps, used):
        for st in steps:
            e = emap.get(st, {}).get(node)
            if e is None:
                return None
            used.append((node, e[0], e[1], e[2]))
            node = e[0]
        return node

    passes = defaultdict(int)
    fails = []
    for (c1, s1), (c2, s2) in zip(pairs, pairs[1:]):
        cp, sp = path(c1, c2) if c1 != c2 else [], path(s1, s2) if s1 != s2 else []
        if cp is None or sp is None:
            continue
        X1, X2 = emap.get((c1, s1), {}), emap.get((c2, s2), {})
        for x, (y1, s_x1, w_x1) in X1.items():
            used = [(x, y1, s_x1, w_x1)]
            y2 = walk(y1, sp, used)
            x2 = walk(x, cp, used)
            if y2 is None or x2 is None or x2 not in X2:
                continue
            e2 = X2[x2]
            used.append((x2, e2[0], e2[1], e2[2]))
            if e2[0] == y2:
                for u in used:
                    passes[(u[0], u[1])] += 1
            else:
                fails.append(used)
    demote = set()
    for used in fails:
        if any(u[3] in ("manual", "anchor") for u in used):
            continue
        best = min(used, key=lambda u: (passes[(u[0], u[1])], u[2]))
        demote.add((best[0], best[1]))
    with open(os.path.join(ROOT, "work", "lineage_cycles.txt"), "w") as f:
        f.write(f"failing cycles: {len(fails)}  demoted edges: {len(demote)}\n")
        for a, b in sorted(demote):
            f.write(f"{a}\t{b}\n")
    return demote


LATE_OK = {"exact", "hier", "vote", "fixed", "manual", "anchor"}
_DESC_ARG = re.compile(r"\[*(?:[BCDFIJSZV]|L[^;]+;)")


def desc_shape(nodekey):
    """Argument count and sorts (primitive letter or 'L') plus return sort of a method node."""
    desc = nodekey[nodekey.index("("):]
    args, ret = desc[1:].split(")", 1)
    sort = lambda t: t[0] if t[0] != "[" else "[" + sort(t[1:])
    return tuple(sort(t) for t in _DESC_ARG.findall(args)), sort(ret)


def main():
    order = build_order()
    rank = {b: i for i, b in enumerate(order)}
    edges = []
    late = []   # dev jar -> later builds: only to name dev members that b1.2_02 lacks
    for p in glob.glob(os.path.join(ROOT, "work", "matches", "*.json")):
        r = json.load(open(p))
        A, B = r["A"], r["B"]
        if A == "dev:dev" and B != "client:b1.2_02":
            for kind, lst in (("c", r["classes"]), ("m", r["methods"]), ("f", r["fields"])):
                for a, b, why, score in lst:
                    if why.split("-")[0] in LATE_OK and not why.endswith(("-weak", "-xhier", "-xnull", "-xtype")):
                        late.append((rank[B], kind, f"{A}|{kind}|{a}", f"{B}|{kind}|{b}", why, score))
            continue
        for kind, lst in (("c", r["classes"]), ("m", r["methods"]), ("f", r["fields"])):
            for a, b, why, score in lst:
                edges.append((STRENGTH.get(why, 1) + score * 0.5, f"{A}|{kind}|{a}", f"{B}|{kind}|{b}", why))
        # register unmatched nodes too
        for kind, ka, kb in (("c", "A_classes", "B_classes"), ("m", "A_methods", "B_methods"), ("f", "A_fields", "B_fields")):
            for x in r["unmatched"][ka]:
                edges.append((-1, f"{A}|{kind}|{x}", None, None))
            for x in r["unmatched"][kb]:
                edges.append((-1, f"{B}|{kind}|{x}", None, None))
    def side(n):
        return "server" if n.startswith("server:") else "client"

    # manual breaks: no cross-side edges for these classes and their members
    bp = os.path.join(ROOT, "matches", "manual", "lineage_breaks.txt")
    breaks = set()
    if os.path.exists(bp):
        breaks = {l.split("#")[0].strip() for l in open(bp, encoding="utf-8")} - {""}

    # a member in the list is cut together with the same member of the other builds of its side
    same = UF()
    if any("|m|" in x or "|f|" in x for x in breaks):
        for s, a, b, why in edges:
            if b is not None and side(a) == side(b) and not why.endswith("-weak"):
                same.union(a, b)
    broken_sets = {same.find(x) for x in breaks if "|c|" not in x}

    def broken_node(n):
        if n is None:
            return False
        if broken_sets and same.find(n) in broken_sets:
            return True
        b, k, key = n.split("|", 2)
        return f"{b}|c|{key.split('.', 1)[0]}" in breaks
    cut = [e for e in edges if e[2] is not None and side(e[1]) != side(e[2]) and (broken_node(e[1]) or broken_node(e[2]))]
    edges = [e for e in edges if e not in set(cut)] + [(-1, e[1], None, None) for e in cut] + [(-1, e[2], None, None) for e in cut]
    demoted = cycle_check(edges)
    edges = [(s if (a, b) not in demoted else min(s, 3.4), a, b,
              (why + "-weak" if (a, b) in demoted and why and not why.endswith("-weak") else why))
             for s, a, b, why in edges]

    uf = UF()
    rejected = []
    for s, a, b, why in edges:
        if b is None:
            uf.find(a)

    def owner_ok(a, b):
        """Member edges are only valid if their owner classes ended up in the same class lineage."""
        ba, _, ka = a.split("|", 2)
        bb, _, kb = b.split("|", 2)
        ca, cb = f"{ba}|c|{ka.split('.', 1)[0]}", f"{bb}|c|{kb.split('.', 1)[0]}"
        return uf.find(ca) == uf.find(cb)

    def phased(sub, check_owner):
        strong = [e for e in sub if e[2] is not None and not e[3].endswith("-weak")]
        weak = [e for e in sub if e[2] is not None and e[3].endswith("-weak")]

        def do(a, b, why, s):
            if check_owner and not owner_ok(a, b):
                rejected.append((a, b, why + "|owner", round(s, 2)))
                return
            if not uf.union(a, b):
                rejected.append((a, b, why, round(s, 2)))

        # phase 1: same-side strong edges, strongest first
        for s, a, b, why in sorted((e for e in strong if side(e[1]) == side(e[2])), key=lambda e: -e[0]):
            do(a, b, why, s)
        # phase 2: cross-side strong edges, by total support across all versions
        support = defaultdict(float)
        sample = {}
        for s, a, b, why in strong:
            if side(a) != side(b):
                k = (uf.find(a), uf.find(b))
                support[k] += s
                sample.setdefault(k, []).append((a, b, why, s))
        for k in sorted(support, key=lambda k: -support[k]):
            a, b, why, s = sample[k][0]
            if check_owner and not owner_ok(a, b):
                for a, b, why, s in sample[k]:
                    rejected.append((a, b, why + "|owner", round(s, 2)))
                continue
            if not uf.union(a, b):
                for a, b, why, s in sample[k]:
                    rejected.append((a, b, why, round(s, 2)))
        # phase 3: weak edges
        for s, a, b, why in sorted(weak, key=lambda e: -e[0]):
            do(a, b, why, s)

    broken = [e for e in edges if e[2] is not None and e[3] and e[3].endswith(("-xhier", "-xnull", "-xtype"))]
    for s, a, b, why in broken:
        rejected.append((a, b, why, round(s, 2)))
    edges = [e for e in edges if not (e[2] is not None and e[3] and e[3].endswith(("-xhier", "-xnull", "-xtype")))]
    phased([e for e in edges if "|c|" in e[1]], False)
    phased([e for e in edges if "|c|" not in e[1]], True)

    # late dev edges: classes first, earliest build first; join only a dev-only lineage to one without dev nodes
    groups = defaultdict(list)
    for n in list(uf.p):
        groups[uf.find(n)].append(n)
    has_dev = {r for r, ms in groups.items() if any(m.startswith("dev:") for m in ms)}
    has_pub = {r for r, ms in groups.items() if any(not m.startswith("dev:") for m in ms)}
    n_late = defaultdict(int)
    late_log = []
    for kord in ("c", "m", "f"):
        for _, kind, a, b, why, score in sorted(e for e in late if e[1] == kord):
            ra, rb = uf.find(a), uf.find(b)
            if ra == rb or ra in has_pub or rb in has_dev:
                continue
            if kind != "c" and not owner_ok(a, b):
                continue
            if kind == "m" and desc_shape(a) != desc_shape(b):
                continue  # e.g. an override inherited from a fuzzy interface match
            if not uf.union(a, b):
                continue
            late_log.append(f"{a}	{b}	{why}	{score}")
            r = uf.find(a)
            has_dev.add(r)
            has_pub.add(r)
            n_late[kind] += 1
    with open(os.path.join(ROOT, "work", "lineage_late_dev.txt"), "w") as f:
        f.write(f"dev members linked directly to later builds: {dict(n_late)}" + "\n")
        f.write("\n".join(late_log) + "\n")
    print("late dev links:", dict(n_late))
    groups = defaultdict(list)
    for n in list(uf.p):
        groups[uf.find(n)].append(n)
    out = {}
    for members in groups.values():
        lid = min(members, key=lambda n: (rank[n.split("|", 1)[0]], n))
        for n in members:
            out[n] = lid
    json.dump(out, open(os.path.join(ROOT, "work", "lineage.json"), "w"))
    with open(os.path.join(ROOT, "work", "lineage_conflicts.txt"), "w") as f:
        for r in rejected:
            f.write("\t".join(map(str, r)) + "\n")
    # member/class consistency: a member lineage should stay within one class lineage
    incons = 0
    by_lid = defaultdict(set)
    for n, lid in out.items():
        b, kind, key = n.split("|", 2)
        if kind in "mf":
            cls = key.split(".", 1)[0]
            by_lid[lid].add(out.get(f"{b}|c|{cls}"))
    incons = [lid for lid, cl in by_lid.items() if len(cl) > 1]
    with open(os.path.join(ROOT, "work", "lineage_moved.txt"), "w") as f:
        for lid in incons:
            f.write(lid + "\t" + " ".join(sorted(str(x) for x in by_lid[lid])) + "\n")
    kinds = defaultdict(int)
    for lid in set(out.values()):
        kinds[lid.split("|")[1]] += 1
    print(f"nodes {len(out)}, lineages {dict(kinds)}, rejected edges {len(rejected)}, members spanning >1 class lineage {len(incons)}")


if __name__ == "__main__":
    main()
