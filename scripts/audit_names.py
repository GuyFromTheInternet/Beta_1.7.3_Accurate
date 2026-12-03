"""Evidence audit of hand-chosen names (names/pe.tsv, names/inferred.tsv, names/quarantine.tsv).

For each name: is the exact identifier in the PE source file of its own class ("pe-owner"), elsewhere in PE
("pe-any"), an official dev-jar identifier ("dev"), or a whole string / string part in the jars ("string")?
Writes work/name_audit.tsv. `--check` exits 1 if a pe name is absent from PE or an inferred name has no note.
"""
import json, os, re, sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import match_pair, matcher

PE = r"D:\Downoloads\Pocket\reference\Original-Pe"
IDENT = re.compile(r"[A-Za-z_]\w*")


def rows(tag):
    p = os.path.join(ROOT, "names", tag + ".tsv")
    if not os.path.exists(p):
        return
    for line in open(p, encoding="utf-8"):
        if line.strip() and not line.startswith("#"):
            r = line.rstrip("\n").split("\t")
            yield r[0], r[1], r[2] if len(r) > 2 else ""


def main():
    by_file, anywhere = defaultdict(set), set()
    for dp, _, fn in os.walk(PE):
        for f in fn:
            if f.lower().endswith((".h", ".hpp", ".cpp", ".inl")):
                w = set(IDENT.findall(open(os.path.join(dp, f), encoding="latin-1").read()))
                w |= {x[1:] for x in w if x.startswith("_") and len(x) > 1}     # PE marks some fields with a leading _
                by_file[f.rsplit(".", 1)[0]] |= w
                anywhere |= w
    L = json.load(open(os.path.join(ROOT, "work", "lineage.json")))
    N = json.load(open(os.path.join(ROOT, "work", "names.json")))
    dev = defaultdict(set)
    for lid, v in N.items():
        if v[1] == "official":
            dev[re.split(r"[/$]", v[0])[-1]].add(lid.split("|")[1])
    strs = defaultdict(set)
    for b in ("client:b1.7.3", "server:b1.7.3"):
        J = match_pair.load(b)
        for c in J.classes.values():
            for m in c.methods:
                for op, a in (m.code or ()):
                    if op.startswith("ldc") and a[0] == "s":
                        for w in IDENT.findall(a[1]):
                            strs[w.lower()].add(a[1])

    def supers(b, cn):
        J = match_pair.load(b)
        while cn in J.classes:
            l = L.get(f"{b}|c|{cn}")
            if l in N:
                yield re.split(r"[/$]", N[l][0])[-1]
            cn = J.classes[cn].super

    out, bad = [], 0
    for tag in ("pe", "inferred", "quarantine"):
        for node, name, note in rows(tag):
            b, k, key = node.split("|", 2)
            cn = key if k == "c" else (matcher.parse_mkey(key) if k == "m" else matcher.parse_fkey(key))[0]
            chain = list(supers(b, cn))
            last = re.split(r"[/$]", name)[-1]
            ev = []
            if k == "c":
                if last in by_file:
                    ev.append("pe-owner")
            elif any(last in by_file.get(o, ()) for o in chain):
                ev.append("pe-owner")
            if last in anywhere and "pe-owner" not in ev:
                ev.append("pe-any")
            if last in dev:
                ev.append("dev")
            if last.lower() in strs:
                ev.append("string=" + sorted(strs[last.lower()], key=len)[0][:40].replace("\t", " ").replace("\n", " "))
            if (tag == "pe" and not any(e.startswith("pe") for e in ev)) or (tag == "inferred" and not note):
                bad += 1
            out.append((tag, chain[0] if chain else cn, name, ",".join(ev) or "-", note, node))
    with open(os.path.join(ROOT, "work", "name_audit.tsv"), "w", encoding="utf-8") as f:
        for r in sorted(out):
            f.write("\t".join(r) + "\n")
    print("audited", len(out), "failing --check:", bad)
    if "--check" in sys.argv and bad:
        sys.exit(1)


if __name__ == "__main__":
    main()
