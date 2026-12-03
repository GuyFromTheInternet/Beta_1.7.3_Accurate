"""Write per-build mappings from work/names.json, enforcing Java-level uniqueness inside each build.

mappings/<side>/<build>.tsv   (CLASS/FIELD/METHOD rows: obfuscated -> named, tag, lineage)
mappings/<side>/<build>.tiny  (Tiny v2, namespaces obf -> named, tag in a comment)
work/emit_report.txt          (renames forced by collisions, javac synthetics)
"""
import json, os, re, sys
from collections import defaultdict, Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import matcher, match_pair, names as namesmod, params
from classfile import ACC_STATIC, ACC_PRIVATE, ACC_SYNTHETIC, ACC_BRIDGE, ACC_INTERFACE

ROOT = match_pair.ROOT
JAVA_KW = set("""abstract assert boolean break byte case catch char class const continue default do double else enum extends
final finally float for goto if implements import instanceof int interface long native new package private protected public
return short static strictfp super switch synchronized this throw throws transient try void volatile while true false null""".split())


def emit_build(b, J, L, N, report):
    def nm(kind, key):
        lid = L[f"{b}|{kind}|{key}"]
        return N[lid], lid

    cls_map, cls_tag = {}, {}
    used = Counter()
    for c in sorted(J.classes):
        (name, tag, note), lid = nm("c", c)
        cls_map[c], cls_tag[c] = name, (tag, note, lid)
        used[name] += 1
    # class collisions
    seen = Counter()
    for c in sorted(J.classes, key=lambda c: (TAGR[cls_tag[c][0]], c)):
        name = cls_map[c]
        if used[name] > 1:
            seen[name] += 1
            if seen[name] > 1:
                cls_map[c] = f"{name}_{seen[name]}"
                report.append(f"{b}\tclass collision\t{c}\t{name} -> {cls_map[c]}")

    switch_map_classes(J, cls_map, cls_tag, report, b)

    # members
    meth_map, fld_map = {}, {}
    for c in J.classes.values():
        for f in c.fields:
            (name, tag, note), lid = nm("f", matcher.fkey((c.name, f.name, f.desc)))
            fld_map[(c.name, f.name, f.desc)] = [name, tag, note, lid]
        for m in c.methods:
            (name, tag, note), lid = nm("m", matcher.mkey((c.name, m.name, m.desc)))
            meth_map[(c.name, m.name, m.desc)] = [name, tag, note, lid]

    synthetic_names(J, meth_map, fld_map, cls_map)
    inner_synthetic_fields(J, cls_map, fld_map)

    # field uniqueness per class
    for c in J.classes.values():
        taken = defaultdict(list)
        for f in c.fields:
            taken[fld_map[(c.name, f.name, f.desc)][0]].append(f)
        for name, fs in taken.items():
            if len(fs) > 1 or name in JAVA_KW:
                fs.sort(key=lambda f: TAGR[fld_map[(c.name, f.name, f.desc)][1]])
                for i, f in enumerate(fs[1:] if name not in JAVA_KW else fs, 2):
                    e = fld_map[(c.name, f.name, f.desc)]
                    e[0] = f"{name}{i}" if name not in JAVA_KW else f"{name}_"
                    report.append(f"{b}\tfield collision\t{c.name}.{f.name}\t{name} -> {e[0]}")

    # method uniqueness: within each class, visible (name, erased desc) must map to one family
    fam = namesmod.method_families(J)
    for c in J.classes.values():
        vis = {}
        chain = [c.name] + J.supers(c.name)
        for cn in chain:
            cc = J.classes.get(cn)
            if not cc:
                continue
            for m in cc.methods:
                if m.name.startswith("<") or m.access & (ACC_BRIDGE | ACC_SYNTHETIC) or cn in J.lib:
                    continue
                k = (cn, m.name, m.desc)
                if cn != c.name and m.access & ACC_PRIVATE:
                    continue
                e = meth_map[k]
                rd = remap_desc(m.desc, cls_map)
                sig = (e[0], rd[:rd.index(")") + 1])
                fid = GROUP.get(e[3], e[3]) if not m.access & (ACC_STATIC | ACC_PRIVATE) else k
                if sig in vis and vis[sig][0] != fid and not (m.access & ACC_STATIC and J.methods[vis[sig][1]].access & ACC_STATIC):
                    other = vis[sig]
                    # rename the weaker one; only the declaring class's own method can be renamed safely here
                    victim = k if TAGR[e[1]] >= TAGR[meth_map[other[1]][1]] else other[1]
                    ve = meth_map[victim]
                    if ve[1] in ("official",) and meth_map[other[1] if victim == k else k][1] == "official":
                        report.append(f"{b}\tOFFICIAL method clash\t{matcher.mkey(k)} vs {matcher.mkey(other[1])}\t{e[0]}")
                    new = ve[0] + "_"
                    vm = J.methods[victim]
                    if vm.access & (ACC_STATIC | ACC_PRIVATE):
                        meth_map[victim][0] = new
                    else:
                        vg = GROUP.get(ve[3], ve[3])
                        for kk, ee in meth_map.items():
                            if not kk[1].startswith("<") and not J.methods[kk].access & (ACC_STATIC | ACC_PRIVATE) and GROUP.get(ee[3], ee[3]) == vg:
                                ee[0] = new
                    report.append(f"{b}\tmethod clash\t{matcher.mkey(victim)}\t-> {new}")
                    vis[sig] = (fid, k)
                else:
                    vis.setdefault(sig, (fid, k))
    return cls_map, cls_tag, meth_map, fld_map


GROUP = {}
TAGR = {"official": 0, "pe": 1, "inferred": 2, "placeholder": 3}


def remap_desc(d, cls_map):
    return matcher.DESC_CLS.sub(lambda mo: "L" + cls_map.get(mo.group(1), mo.group(1)) + ";", d)


def synthetic_names(J, meth_map, fld_map, cls_map):
    """javac-style names for compiler-generated members (accessors, switch maps); bridges follow overrides."""
    for c in J.classes.values():
        n = 0
        taken = {meth_map[(c.name, m.name, m.desc)][0] for m in c.methods}    # accessors known from the dev jar
        for m in c.methods:
            e = meth_map[(c.name, m.name, m.desc)]
            if m.access & ACC_SYNTHETIC and m.access & ACC_STATIC and not m.access & ACC_BRIDGE and e[1] == "placeholder":
                while f"access${n}00" in taken:                               # javac counts access$000, access$100, ...
                    n += 1
                e[0], e[1], e[2] = f"access${n}00", "inferred", "javac synthetic accessor"
                n += 1
        for f in c.fields:
            e = fld_map[(c.name, f.name, f.desc)]
            if f.access & ACC_SYNTHETIC and f.desc == "[I" and e[1] == "placeholder":
                # switch map: find the enum it indexes in <clinit>
                cl = next((m for m in c.methods if m.name == "<clinit>"), None)
                enum = None
                for op, arg in (cl.code if cl else ()):
                    if op == "invokestatic" and arg[1] == "values":
                        enum = cls_map.get(arg[0], arg[0])
                        break
                e[0] = "$SwitchMap$" + (enum or "unknown").replace("/", "$")
                e[1], e[2] = "inferred", "javac switch map"
            elif f.access & ACC_SYNTHETIC and f.name.startswith("this$") is False and e[1] == "placeholder" and f.access & 0x10:
                pass


def switch_map_classes(J, cls_map, cls_tag, report, b):
    """javac puts enum switch maps in a synthetic class named <Outer>$<n> (Outer = the class that switches)."""
    used = set(cls_map.values())
    for c in sorted(J.classes.values(), key=lambda c: c.name):
        if (cls_tag[c.name][0] != "placeholder" and cls_map[c.name] != "<switchmap>") or not c.access & ACC_SYNTHETIC or not c.fields:
            continue
        if not all(f.access & ACC_SYNTHETIC and f.desc == "[I" for f in c.fields):
            continue
        users = set()
        for cc in J.classes.values():
            if cc.name == c.name:
                continue
            for m in cc.methods:
                for op, arg in (m.code or ()):
                    if op == "getstatic" and arg[0] == c.name:
                        users.add(cc.name)
        if len(users) != 1:
            report.append(f"{b}\tswitch map without single user\t{c.name}\t{sorted(users)}")
            continue
        outer = cls_map[users.pop()]
        n = 1
        while f"{outer}${n}" in used:
            n += 1
        cls_map[c.name] = f"{outer}${n}"
        used.add(cls_map[c.name])
        cls_tag[c.name] = ("inferred", "javac switch-map class", cls_tag[c.name][2])


def inner_synthetic_fields(J, cls_map, fld_map):
    """this$0 / val$x names for synthetic fields of inner classes."""
    rev = {v: k for k, v in cls_map.items()}
    for c in J.classes.values():
        named = cls_map[c.name]
        if "$" not in named.rsplit("/", 1)[-1]:
            continue
        outer_obf = rev.get(named.rsplit("$", 1)[0])
        t0 = namesmod.this0_field(c)
        for f in c.fields:
            e = fld_map[(c.name, f.name, f.desc)]
            if e[1] != "placeholder" or not f.access & ACC_SYNTHETIC or f.access & ACC_STATIC:
                continue
            if (t0 is not None and f is t0) or (t0 is None and outer_obf and f.desc == f"L{outer_obf};"):
                e[0], e[1], e[2] = "this$0", "inferred", "javac outer instance"
            else:
                t = remap_desc(f.desc, cls_map).lstrip("[")
                t = (t[1:-1] if t[0] == "L" else t).split("/")[-1]
                t = t.split("$")[-1]
                e[0], e[1], e[2] = "val$" + (t[:1].lower() + t[1:] if t else "value"), "inferred", "javac captured variable (name guessed from type)"


def write(b, J, cls_map, cls_tag, meth_map, fld_map):
    side, bid = b.split(":", 1)
    d = os.path.join(ROOT, "mappings", side)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, bid + ".tsv"), "w", encoding="utf-8", newline="\n") as f:
        f.write("# kind\tobf owner\tobf name\tobf desc\tnamed\ttag\tnote\tlineage\n")
        for c in sorted(J.classes):
            tag, note, lid = cls_tag[c]
            f.write(f"CLASS\t{c}\t\t\t{cls_map[c]}\t{tag}\t{note}\t{lid}\n")
            for fl in J.classes[c].fields:
                e = fld_map[(c, fl.name, fl.desc)]
                f.write(f"FIELD\t{c}\t{fl.name}\t{fl.desc}\t{e[0]}\t{e[1]}\t{e[2]}\t{e[3]}\n")
            for m in J.classes[c].methods:
                e = meth_map[(c, m.name, m.desc)]
                f.write(f"METHOD\t{c}\t{m.name}\t{m.desc}\t{e[0]}\t{e[1]}\t{e[2]}\t{e[3]}\n")
    with open(os.path.join(d, bid + ".tiny"), "w", encoding="utf-8", newline="\n") as f:
        f.write("tiny\t2\t0\tobf\tnamed\n")
        for c in sorted(J.classes):
            f.write(f"c\t{c}\t{cls_map[c]}\n\tc\ttag={cls_tag[c][0]}\n")
            for fl in J.classes[c].fields:
                e = fld_map[(c, fl.name, fl.desc)]
                f.write(f"\tf\t{fl.desc}\t{fl.name}\t{e[0]}\n\t\tc\ttag={e[1]}\n")
            for m in J.classes[c].methods:
                e = meth_map[(c, m.name, m.desc)]
                f.write(f"\tm\t{m.desc}\t{m.name}\t{e[0]}\n\t\tc\ttag={e[1]}\n")
                for (n, t), lv in param_names(c, m, e[0], cls_map):
                    f.write(f"\t\tp\t{lv}\t\t{n}\n\t\t\tc\ttag={t}\n")
    with open(os.path.join(d, bid + ".params.tsv"), "w", encoding="utf-8", newline="\n") as f:
        f.write("# obf owner\tobf name\tobf desc\tparameter names\ttags\n")
        for c in sorted(J.classes):
            for m in J.classes[c].methods:
                ns = param_names(c, m, meth_map[(c, m.name, m.desc)][0], cls_map)
                if ns:
                    f.write(f"{c}\t{m.name}\t{m.desc}\t{','.join(p[0] for p, _ in ns)}\t{','.join(p[1] for p, _ in ns)}\n")


PARAMS = params.load_all()


def param_names(c, m, name, cls_map):
    """[((parameter name, tag), local variable number), ...] (dev jar, PE headers, names/locals), or []."""
    if m.access & ACC_SYNTHETIC:
        return []
    nd = matcher.DESC_CLS.sub(lambda x: "L" + cls_map.get(x.group(1), x.group(1)) + ";", m.desc)
    ns = PARAMS.get((cls_map[c], m.name if m.name == "<init>" else name, nd))
    return list(zip(ns, params.slots(m.desc, m.access & ACC_STATIC))) if ns else []


def main():
    L = json.load(open(os.path.join(ROOT, "work", "lineage.json")))
    raw = json.load(open(os.path.join(ROOT, "work", "names.json")))
    N = {k: tuple(v[:3]) for k, v in raw.items()}
    GROUP.update({k: v[3] for k, v in raw.items()})
    report = []
    only = sys.argv[1:]
    for b in namesmod.builds():
        if only and b not in only:
            continue
        J = match_pair.load(b)
        r = emit_build(b, J, L, N, report)
        write(b, J, *r)
    with open(os.path.join(ROOT, "work", "emit_report.txt"), "w") as f:
        f.write("\n".join(report) + "\n")
    print("emitted;", Counter(x.split("\t")[1] for x in report))


if __name__ == "__main__":
    main()
