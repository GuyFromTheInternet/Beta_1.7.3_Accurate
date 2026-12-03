"""Record names chosen while reading the decompiled source.

usage: add_names.py <pe|inferred> <file>

Input lines (one per member/class; '#' starts a note):
    m_441               getMobs                 # note
    f_189               cache
    Class_10            net/minecraft/world/level/storage/RegionFile
    Class_10$Inner_11   $ChunkBuffer            # inner class: simple name, composed with the outer's final name
    Level.m_23          tickPendingTicks        # Owner.member form (owner = current class name, simple or full)

The left side is the name in the current snapshot (work/names.json, i.e. the source that was just read).
Each entry is stored under a stable node key (build|kind|obfkey) in names/<tag>.tsv, so later renumbering of
placeholders does not affect it.
"""
import json, os, sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import names as namesmod, matcher

ORDER = namesmod.builds()


def main():
    tag, path = sys.argv[1], sys.argv[2]
    assert tag in ("pe", "inferred")
    L = json.load(open(os.path.join(ROOT, "work", "lineage.json")))
    N = json.load(open(os.path.join(ROOT, "work", "names.json")))
    nodes = defaultdict(list)
    for k, v in L.items():
        nodes[v].append(k)
    by_name = defaultdict(set)      # current name -> lineage ids
    for lid, v in N.items():
        by_name[(lid.split("|")[1], v[0])].add(lid)
    cls_simple = defaultdict(set)
    for lid, v in N.items():
        if lid.split("|")[1] == "c":
            cls_simple[v[0].rsplit("/", 1)[-1]].add(v[0])
            cls_simple[v[0].replace("net/minecraft/", "")].add(v[0])
            cls_simple[v[0]].add(v[0])

    def owner_of(lid):
        b, k, key = nodes[lid][0].split("|", 2)
        o = matcher.parse_mkey(key)[0] if k == "m" else matcher.parse_fkey(key)[0]
        ol = L.get(f"{b}|c|{o}")
        return N[ol][0] if ol else o

    def resolve(left):
        if left.startswith(("m_", "f_")) and "." not in left:
            return by_name.get(("m" if left[0] == "m" else "f", left), set())
        if "." in left:
            on, mn = left.rsplit(".", 1)
            full = cls_simple.get(on, set())
            if len(full) != 1:
                raise SystemExit(f"ambiguous or unknown owner {on}: {sorted(full)}")
            full = next(iter(full))
            return {lid for kind in "mf" for lid in by_name.get((kind, mn), ()) if owner_of(lid) == full}
        full = cls_simple.get(left, set())
        if len(full) != 1:
            raise SystemExit(f"ambiguous or unknown class {left}: {sorted(full)}")
        return by_name.get(("c", next(iter(full))), set())

    def rep(lid):
        ns = [n for n in nodes[lid] if not n.startswith("dev:")]
        ns.sort(key=lambda n: (n.startswith("server"), -ORDER.index(n.split("|")[0])))
        return ns[0]

    out_path = os.path.join(ROOT, "names", tag + ".tsv")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    existing = namesmod.load_name_file(out_path)
    new = {}
    groups_done = set()
    errors = 0
    for ln, line in enumerate(open(path, encoding="utf-8"), 1):
        note = ""
        if "#" in line:
            line, note = line.split("#", 1)
            note = note.strip()
        parts = line.split()
        if not parts:
            continue
        if len(parts) != 2:
            print(f"{path}:{ln}: expected '<current> <new>'")
            errors += 1
            continue
        left, name = parts
        lids = resolve(left)
        if not lids:
            print(f"{path}:{ln}: nothing named {left}")
            errors += 1
            continue
        groups = {N[l][3] for l in lids}
        if len(groups) > 1 and not left.startswith(("m_", "f_")):
            print(f"{path}:{ln}: {left} matches {len(groups)} groups; use a placeholder id")
            errors += 1
            continue
        for g in groups:
            if g in groups_done:
                print(f"{path}:{ln}: {left} named twice")
                errors += 1
            groups_done.add(g)
        # one node per group is enough: names.py applies a name to the whole group
        for g in groups:
            lid = next(l for l in sorted(lids) if N[l][3] == g)
            new[rep(lid)] = (name, note)
    if errors:
        raise SystemExit(f"{errors} errors; nothing written")
    # drop older entries for the same groups (any node of the group)
    group_of_node = {}
    for lid, ns in nodes.items():
        for n in ns:
            group_of_node[n] = N[lid][3] if lid in N else None
    new_groups = {group_of_node.get(n) for n in new}
    kept = {n: v for n, v in existing.items() if group_of_node.get(n) not in new_groups}
    kept.update(new)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(f"# {tag} names: node key (build|kind|obfkey) <TAB> name <TAB> note. Written by scripts/add_names.py.\n")
        for n in sorted(kept):
            nm, nt = kept[n]
            f.write(f"{n}\t{nm}\t{nt}\n" if nt else f"{n}\t{nm}\n")
    print(f"{len(new)} names recorded in names/{tag}.tsv ({len(kept)} total)")


if __name__ == "__main__":
    main()
