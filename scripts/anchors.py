"""Registration anchors: the game itself registers packets, tiles, items, entities, tile entities and biomes by number
or string, so the same key in two builds is the same thing. This checks the lineages against those keys.

usage: anchors.py [-v]        report to work/anchor_report.txt; exit 1 if any key disagrees with the lineages

Registries are read by anchorlib.registrations (any class): the class passed to a static register call, and static
fields built as new X(<unique id or name>, ...). Biomes are keyed by their setName string.
"""
import json, os, sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import match_pair, anchorlib, names as namesmod

BIOME = "net/minecraft/world/level/biome/Biome"


def biomes(J, owner):
    for m in J.classes[owner].methods:
        if m.name != "<clinit>" or not m.code:
            continue
        start = 0
        for i, (op, a) in enumerate(m.code):
            if op == "putstatic":
                seg = m.code[start:i]
                start = i + 1
                k = next((j for j, x in enumerate(seg) if x[0] == "new"), None)
                strs = [x[1][1] for x in seg if anchorlib.is_ldc(x, "s")]
                if a[0] == owner and k is not None and strs:
                    yield strs[-1], "f", a
                    yield strs[-1], "c", seg[k][1]


def collect(L, N):
    table = defaultdict(dict)           # (class name, registry kind, key, node kind) -> build -> node
    for b in ["dev:dev"] + [x for x in namesmod.builds() if x != "dev:dev"]:
        J = match_pair.load(b)
        for cn in J.classes:
            if cn in J.lib or f"{b}|c|{cn}" not in L:
                continue
            owner = N[L[f"{b}|c|{cn}"]][0]
            for (kind, key), v in anchorlib.registrations(J, cn).items():
                if v[0] == "F":
                    f = v[1]
                    table[(owner, kind, key, "f")].setdefault(b, f"{b}|f|{f[0]}.{f[1]}:{f[2]}")
                if v[-1] in J.classes:
                    table[(owner, kind, key, "c")].setdefault(b, f"{b}|c|{v[-1]}")
            if owner == BIOME:
                for key, kind, mem in biomes(J, cn):
                    node = f"{b}|c|{mem}" if kind == "c" else f"{b}|f|{mem[0]}.{mem[1]}:{mem[2]}"
                    table[(owner, "setName", key, kind)].setdefault(b, node)
    return table


def main():
    L = json.load(open(os.path.join(ROOT, "work", "lineage.json")))
    N = json.load(open(os.path.join(ROOT, "work", "names.json")))
    table = collect(L, N)
    out = []
    split = 0
    for (owner, reg, key, kind), by_b in sorted(table.items(), key=str):
        groups = defaultdict(list)
        for b, node in by_b.items():
            groups[L.get(node)].append(b)
        if len(groups) > 1:
            # a tile/item/... may really get another class later; the field and registered classes may not change
            soft = reg in ("field", "setName") and kind == "c"
            split += not soft
            out.append(f"{'note ' if soft else 'SPLIT'} {owner} {reg} {key!r} {kind}")
            for l, bs in groups.items():
                out.append(f"    {N[l][0] if l in N else l} [{N[l][1] if l in N else '-'}]  {bs[0]} .. {bs[-1]} ({len(bs)})")
    with open(os.path.join(ROOT, "work", "anchor_report.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    cnt = defaultdict(int)
    for owner, _, _, kind in table:
        cnt[owner.rsplit("/", 1)[-1] + "/" + kind] += 1
    print("anchor keys:", len(table), dict(cnt), "split keys:", split)
    if "-v" in sys.argv:
        print("\n".join(out))
    sys.exit(1 if split else 0)


if __name__ == "__main__":
    main()
