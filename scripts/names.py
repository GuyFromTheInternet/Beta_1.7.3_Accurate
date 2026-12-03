"""Assign one name (+ provenance tag) to every class/method/field lineage, then emit per-build mappings.

Name groups: lineages that must share a name. Methods in one override family (in any build) are one group.
Sources, highest priority first:
  kept      name is not obfuscated in the jar (library overrides, entry points)   -> tag official
  official  dev jar name                                                         -> tag official
  pe        names/pe.tsv (Pocket Edition source, matched by behaviour)           -> tag pe
  manual    names/inferred.tsv                                                   -> tag inferred
  auto      heuristics (getters/setters, synthetic accessors, ...)               -> tag inferred
Output: work/names.json and mappings/<side>/<build>.tsv
"""
import json, keyword, os, re, sys
from collections import defaultdict, Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import classfile, matcher, match_pair
from classfile import ACC_STATIC, ACC_PRIVATE, ACC_SYNTHETIC, ACC_BRIDGE, ACC_INTERFACE

ROOT = match_pair.ROOT
TAG_RANK = {"official": 0, "pe": 1, "inferred": 2, "placeholder": 3}


class UF:
    def __init__(self):
        self.p = {}

    def find(self, x):
        p = self.p
        p.setdefault(x, x)
        while p[x] != x:
            p[x] = p[p[x]]
            x = p[x]
        return x

    def union(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.p[b] = a


def builds():
    b = json.load(open(os.path.join(ROOT, "builds.json")))
    return [f"client:{e['id']}" for e in b["client"]] + [f"server:{e['id']}" for e in b["server"]]


def node(build, kind, key):
    return f"{build}|{kind}|{key}"


def load_name_file(path):
    """lines: <node key> <TAB> <name> [<TAB> note]. Node key = build|kind|obfkey (any build of the lineage)."""
    out = {}
    if not os.path.exists(path):
        return out
    for ln, line in enumerate(open(path, encoding="utf-8"), 1):
        line = line.rstrip("\n")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            raise SystemExit(f"{path}:{ln}: bad line")
        out[parts[0]] = (parts[1], parts[2] if len(parts) > 2 else "")
    return out


def method_families(J):
    """Union-find over (cls,name,desc) of one build: overriding/implementing methods share a family."""
    uf = UF()
    for c in J.classes.values():
        for m in c.methods:
            if m.name.startswith("<") or m.access & (ACC_STATIC | ACC_PRIVATE):
                continue
            k = (c.name, m.name, m.desc)
            uf.find(k)
            for s in J.supers(c.name):
                sk = (s, m.name, m.desc)
                sm = J.methods.get(sk)
                if sm is not None and not sm.access & (ACC_STATIC | ACC_PRIVATE):
                    uf.union(sk, k)
        # interface methods implemented by an inherited superclass method
        if not c.access & ACC_INTERFACE:
            itf_methods = []
            for s in J.supers(c.name):
                sc = J.classes.get(s)
                if sc and sc.access & ACC_INTERFACE:
                    itf_methods += [(s, m.name, m.desc) for m in sc.methods if not m.name.startswith("<")]
            for ik in itf_methods:
                impl = J.resolve_method(c.name, ik[1], ik[2])
                if impl and impl != ik and not J.methods[impl].access & ACC_STATIC:
                    uf.union(ik, impl)
    return uf


def external_override(J, k):
    """Name of a library method that (cls,name,desc) overrides, if any (walks to classes outside the jar)."""
    cname, name, desc = k
    todo, seen = [cname], set()
    while todo:
        n = todo.pop()
        c = J.classes.get(n)
        if c is None:
            continue
        for s in ([c.super] if c.super else []) + c.interfaces:
            if s in seen:
                continue
            seen.add(s)
            if s not in J.classes or s in J.lib:
                return True  # some external ancestor; caller checks the name is not obfuscated
            todo.append(s)
    return False


def main():
    L = json.load(open(os.path.join(ROOT, "work", "lineage.json")))
    dev = match_pair.load("dev:dev")
    names_pe = load_name_file(os.path.join(ROOT, "names", "pe.tsv"))
    names_inf = load_name_file(os.path.join(ROOT, "names", "inferred.tsv"))
    names_lib = load_name_file(os.path.join(ROOT, "work", "library_names.tsv"))  # scripts/libnames.py

    # ---- name groups ----
    G = UF()
    jars = {}
    for b in builds():
        J = match_pair.load(b)
        jars[b] = J
        fam = method_families(J)
        roots = defaultdict(list)
        for k in list(fam.p):
            roots[fam.find(k)].append(k)
        for members in roots.values():
            lids = [L[node(b, "m", matcher.mkey(k))] for k in members]
            for x in lids[1:]:
                G.union(lids[0], x)
        # a bridge method and the method it forwards to have the same source name
        for c in J.classes.values():
            for m in c.methods:
                if m.access & ACC_BRIDGE and m.code:
                    tgt = next((a for op, a in m.code if op.startswith("invoke") and a[0] == c.name and not a[1].startswith("<")), None)
                    if tgt and tgt in J.methods:
                        G.union(L[node(b, "m", matcher.mkey((c.name, m.name, m.desc)))], L[node(b, "m", matcher.mkey(tgt))])

    # ---- collect candidate names per group ----
    cand = defaultdict(list)   # group -> [(rank, name, tag, note)]
    lineage_nodes = defaultdict(list)
    for n, lid in L.items():
        lineage_nodes[lid].append(n)
    for lid, nodes in lineage_nodes.items():
        g = G.find(lid)
        kind = lid.split("|")[1]
        for n in nodes:
            b, k, key = n.split("|", 2)
            if b == "dev:dev":
                if k == "c":
                    cand[g].append((1, key, "official", "dev"))
                elif k == "m":
                    cand[g].append((1, matcher.parse_mkey(key)[1], "official", "dev"))
                else:
                    cand[g].append((1, matcher.parse_fkey(key)[1], "official", "dev"))
                continue
            J = jars[b]
            if k == "c":
                if "/" in key:
                    cand[g].append((0, key, "official", "kept"))
            elif k == "m":
                mk = matcher.parse_mkey(key)
                if mk[0] in J.lib or (not matcher.is_obf_name(mk[1]) and not mk[1].startswith("<")):
                    cand[g].append((0, mk[1], "official", "kept"))
                elif mk[1].startswith("<"):
                    cand[g].append((0, mk[1], "official", "kept"))
            else:
                fk = matcher.parse_fkey(key)
                if fk[0] in J.lib or not matcher.is_obf_name(fk[1]):
                    cand[g].append((0, fk[1], "official", "kept"))
            if n in names_lib:
                cand[g].append((1, names_lib[n][0], "inferred", "name in the library's own jar: " + names_lib[n][1]))
            if n in names_pe:
                cand[g].append((2, names_pe[n][0], "pe", names_pe[n][1]))
            if n in names_inf:
                cand[g].append((3, names_inf[n][0], "inferred", names_inf[n][1]))

    # ---- resolve ----
    group_name = {}
    conflicts = []
    for g, cs in cand.items():
        cs.sort(key=lambda x: x[0])
        best = cs[0]
        rivals = {c[1] for c in cs if c[0] == best[0] and c[2] == best[2]}
        if len(rivals) > 1:
            cnt = Counter(c[1] for c in cs if c[0] == best[0])
            name = cnt.most_common(1)[0][0]
            conflicts.append((g, sorted(rivals)))
            best = (best[0], name, best[2], best[3] + " (conflict: " + "/".join(sorted(rivals)) + ")")
        group_name[g] = (best[1], best[2], best[3])

    # ---- placeholders / heuristics for the rest ----
    inner_simple = {g: v for g, v in group_name.items() if g.split("|")[1] == "c" and v[0].startswith("$")}
    for g in inner_simple:
        del group_name[g]
    PKG.update(package_groups(L, jars, G))
    auto_class_names(L, lineage_nodes, G, group_name, jars, inner_simple)
    check_packages(group_name, G)
    auto_heuristics(L, lineage_nodes, G, group_name, jars)
    counter = Counter()
    for lid, nodes in lineage_nodes.items():
        g = G.find(lid)
        if g in group_name:
            continue
        kind = lid.split("|")[1]
        if kind == "c":
            continue  # handled by auto_class_names
        name = auto_member_name(lid, nodes, jars, L, G, group_name)
        if name:
            group_name[g] = name
            continue
        counter[kind] += 1
        group_name[g] = (("m_" if kind == "m" else "f_") + str(counter[kind]), "placeholder", "")

    out = {lid: tuple(group_name[G.find(lid)][:3]) + (G.find(lid),) for lid in lineage_nodes}
    json.dump(out, open(os.path.join(ROOT, "work", "names.json"), "w"))
    with open(os.path.join(ROOT, "work", "name_conflicts.txt"), "w") as f:
        for g, r in conflicts:
            f.write(f"{g}\t{' '.join(r)}\n")
    tags = Counter((lid.split("|")[1], v[1]) for lid, v in out.items())
    print("names by kind/tag:", dict(sorted(tags.items())), "conflicts:", len(conflicts))


def simple(n):
    return n.rsplit("/", 1)[-1]


PKG = {}   # class name-group root -> package-group root


def package_groups(L, jars, G):
    """Classes that must share a package (package-private access, protected access from non-subclasses)."""
    U = UF()
    for b, J in jars.items():
        def croot(n):
            return G.find(L[node(b, "c", n)])
        for c in J.classes.values():
            if c.name in J.lib:
                continue
            U.find(croot(c.name))
            supers = set(J.supers(c.name))
            for m in c.methods:
                for op, arg in (m.code or ()):
                    tgt_cls, member = None, None
                    if op in ("new", "checkcast", "instanceof", "anewarray") and isinstance(arg, str):
                        tgt_cls = arg.lstrip("[")
                        if tgt_cls.startswith("L"):
                            tgt_cls = tgt_cls[1:-1]
                    elif isinstance(arg, tuple) and len(arg) == 3 and isinstance(arg[0], str) and op.startswith(("get", "put", "invoke")):
                        r = J.resolve_field(*arg) if op.startswith(("get", "put")) else J.resolve_method(*arg)
                        if r is not None:
                            member = J.fields.get(r) if op.startswith(("get", "put")) else J.methods.get(r)
                            tgt_cls = r[0]
                        elif arg[0] in J.classes:
                            tgt_cls = arg[0]
                    if not tgt_cls or tgt_cls not in J.classes or tgt_cls in J.lib or tgt_cls == c.name:
                        continue
                    tc = J.classes[tgt_cls]
                    need = not tc.access & 1
                    if member is not None:
                        acc = member.access
                        if not acc & (1 | 2 | 4):
                            need = True
                        elif acc & 4 and tgt_cls not in supers:
                            need = True
                    if need:
                        U.union(croot(c.name), croot(tgt_cls))
    return {x: U.find(x) for x in list(U.p)}


def check_packages(group_name, G):
    """Report package-group members whose (official or manual) names disagree on the package."""
    by_pg = defaultdict(set)
    for g, pg in PKG.items():
        if g in group_name and group_name[g][1] != "placeholder" and "/" in group_name[g][0]:
            by_pg[pg].add(group_name[g][0].rsplit("/", 1)[0])
    bad = {pg: p for pg, p in by_pg.items() if len(p) > 1}
    with open(os.path.join(ROOT, "work", "package_conflicts.txt"), "w") as f:
        for pg, p in bad.items():
            mem = sorted(group_name[g][0] for g, x in PKG.items() if x == pg and g in group_name)
            f.write(" | ".join(sorted(p)) + "\t" + " ".join(mem) + "\n")
    print("package groups:", len(set(PKG.values())), "conflicting:", len(bad))


def group_package(G, lid, group_name):
    """Package already fixed for this class's package group by a named member, if any."""
    pg = PKG.get(G.find(lid))
    if pg is None:
        return None
    for g, x in PKG.items():
        if x == pg and g in group_name and group_name[g][1] != "placeholder" or (x == pg and g in group_name and "pkgfixed" in group_name[g][2]):
            n = group_name[g][0]
            if "$" not in n.rsplit("/", 1)[-1] or True:
                return n.rsplit("/", 1)[0]
    return None


def auto_class_names(L, lineage_nodes, G, group_name, jars, inner_simple=None):
    """Placeholder names for unnamed classes: <package of nearest named super>/<SuperSimple>_<n>.
    Inner classes named by simple name (inner_simple: group -> ("$Simple", tag, note)) get <Outer>$Simple."""
    inner_simple = inner_simple or {}
    pending_inner = set(inner_simple)
    order = {b: i for i, b in enumerate(builds())}
    pending = [lid for lid in lineage_nodes if lid.split("|")[1] == "c" and G.find(lid) not in group_name]
    counter = Counter()
    for _ in range(5):
        left = []
        for lid in pending:
            # latest client build first (server copies are stripped of client-only code), then servers
            nodes = sorted((n for n in lineage_nodes[lid] if not n.startswith("dev:")),
                           key=lambda n: (n.startswith("server"), -order[n.split("|")[0]]))
            b, _, key = nodes[0].split("|", 2)
            outer = None
            for nd in nodes:
                bb, _, kk = nd.split("|", 2)
                o = inner_outer(jars[bb], jars[bb].classes[kk])
                if o:
                    b, key, outer = bb, kk, o
                    break
            c = jars[b].classes[key]
            if c.access & ACC_SYNTHETIC and c.fields and all(f.access & ACC_SYNTHETIC and f.desc == "[I" for f in c.fields):
                # javac enum switch map: named <Outer>$<n> per build by emit.py
                group_name[G.find(lid)] = ("<switchmap>", "inferred", "javac switch-map class")
                continue
            if outer:
                ol = L.get(node(b, "c", outer))
                og = group_name.get(G.find(ol)) if ol else None
                if og is None:
                    left.append(lid)
                    continue
                on = og[0]
                if G.find(lid) in inner_simple:
                    nm, tg, nt = inner_simple[G.find(lid)][:3]
                    group_name[G.find(lid)] = (on + nm, tg, nt)
                    pending_inner.discard(G.find(lid))
                    continue
                taken = {v[0] for v in group_name.values()}
                anon = is_anonymous(jars[b], c, outer)
                if anon:
                    k = 1
                    while f"{on}${k}" in taken:
                        k += 1
                    group_name[G.find(lid)] = (f"{on}${k}", "inferred", "anonymous inner class (javac numbering)")
                else:
                    counter["Inner"] += 1
                    group_name[G.find(lid)] = (f"{on}$Inner_{counter['Inner']}", "placeholder", "inner class")
                continue
            sup = c.super
            sname = None
            if sup and sup in jars[b].classes:
                sl = L.get(node(b, "c", sup))
                sg = group_name.get(G.find(sl)) if sl else None
                if sg is None:
                    left.append(lid)
                    continue
                sname = sg[0]
            elif sup:
                sname = "java/lang/Object" if sup == "java/lang/Object" else sup
            if sname == "java/lang/Object" or sname is None or sname.startswith(("java/", "javax/")):
                pkg = "net/minecraft/server" if b.startswith("server") and not any(n.startswith("client") for n in lineage_nodes[lid]) else "net/minecraft/unnamed"
                base = "Interface" if c.access & ACC_INTERFACE else "Class"
            else:
                pkg, base = sname.rsplit("/", 1) if "/" in sname else ("net/minecraft/unnamed", sname)
                base = base.split("$")[0].split("_")[0]
            fixed = group_package(G, lid, group_name)
            note = ""
            if fixed:
                pkg, note = fixed, "pkgfixed"
            counter[base] += 1
            group_name[G.find(lid)] = (f"{pkg}/{base}_{counter[base]}", "placeholder", note)
        if not left:
            break
        pending = left
    for lid in pending:
        if G.find(lid) not in group_name:
            counter["Class"] += 1
            group_name[G.find(lid)] = (f"net/minecraft/unnamed/Class_{counter['Class']}", "placeholder", "")
    for g in pending_inner:
        print("WARNING: simple inner name without an outer class:", g, inner_simple[g][0])


NBT_GET = {"getByte", "getShort", "getInt", "getLong", "getFloat", "getDouble", "getString", "getByteArray",
           "getCompound", "getList", "getBoolean"}
NBT_PUT = {"putByte", "putShort", "putInt", "putLong", "putFloat", "putDouble", "putString", "putByteArray",
           "putCompound", "put", "putBoolean"}


def lower_camel(key):
    k = re.sub(r"[^A-Za-z0-9]", "", key)
    if not k:
        return None
    if k.isupper():
        return k.lower()
    i = 0
    while i < len(k) and k[i].isupper():
        i += 1
    if i > 1 and i < len(k):
        i -= 1  # "XPLevel" -> "xpLevel"
    return k[:i].lower() + k[i:] if i else k


def auto_heuristics(L, lineage_nodes, G, group_name, jars):
    """Inferred names that follow mechanically from named things:
    fields saved/loaded under an NBT key ("SpawnX" -> spawnX), then trivial getters/setters of named fields.
    Only for groups that have no name yet; a name is used only if all evidence agrees and it does not clash."""
    def gname(b, kind, key):
        l = L.get(node(b, kind, key))
        return group_name.get(G.find(l)) if l else None

    def cname(b, c):
        v = gname(b, "c", c)
        return v[0] if v else c

    # enum constants keep their names as the strings passed to Enum(String, int)
    n_e = 0
    for b, J in jars.items():
        if b == "dev:dev":
            continue
        for c in J.classes.values():
            if c.super != "java/lang/Enum" or c.name in J.lib:
                continue
            for m in c.methods:
                if m.name != "<clinit>":
                    continue
                code = [x for x in (m.code or ()) if x[0] not in ("label", "line")]
                for i, (op, a) in enumerate(code):
                    if op == "new" and a == c.name and i + 2 < len(code) and code[i + 2][0].startswith("ldc") and code[i + 2][1][0] == "s":
                        nm = code[i + 2][1][1]
                        for j in range(i + 3, min(i + 40, len(code))):
                            if code[j][0] == "putstatic" and code[j][1][0] == c.name:
                                fl = L.get(node(b, "f", matcher.fkey(code[j][1])))
                                if fl is not None and G.find(fl) not in group_name:
                                    group_name[G.find(fl)] = (nm, "inferred", "enum constant name string in the jar")
                                    n_e += 1
                                break
                    if op == "putstatic" and a[0] == c.name and a[2] == f"[L{c.name};":
                        fl = L.get(node(b, "f", matcher.fkey(a)))
                        if fl is not None and G.find(fl) not in group_name:
                            group_name[G.find(fl)] = ("$VALUES", "inferred", "javac enum values array")
    print(f"auto heuristics: {n_e} enum constants")

    votes = defaultdict(Counter)
    for b, J in jars.items():
        if b == "dev:dev":
            continue
        for c in J.classes.values():
            if c.name in J.lib:
                continue
            for m in c.methods:
                code = m.code or ()
                for i, (op, a) in enumerate(code):
                    if not op.startswith("invoke") or cname(b, a[0]) != "com/mojang/nbt/CompoundTag":
                        continue
                    an = gname(b, "m", matcher.mkey(a)) if a in J.methods else None
                    mname = an[0] if an else a[1]
                    # find the key string: the most recent ldc string before the call
                    key = None
                    for j in range(i - 1, max(i - 8, -1), -1):
                        if code[j][0].startswith("ldc") and code[j][1][0] == "s":
                            key = code[j][1][1]
                            break
                    if not key:
                        continue
                    fld = None
                    if mname in NBT_GET and i + 1 < len(code):
                        nxt = code[i + 1]
                        k2 = i + 1
                        if nxt[0] == "checkcast":
                            k2 += 1
                        if k2 < len(code) and code[k2][0] == "putfield" and code[k2][1][0] == c.name:
                            fld = code[k2][1]
                    elif mname in NBT_PUT and code[i - 1][0] == "getfield" and code[i - 1][1][0] == c.name and code[i - 2][0] == "aload_0":
                        fld = code[i - 1][1]
                    if fld is None or fld not in J.fields:
                        continue
                    fl = L.get(node(b, "f", matcher.fkey(fld)))
                    if fl is None or G.find(fl) in group_name:
                        continue
                    nm = lower_camel(key)
                    if nm:
                        votes[G.find(fl)][nm] += 1
    # field names must be unique within a class: drop names already used by the owner's other fields
    owner_names = defaultdict(set)
    for lid, nodes in lineage_nodes.items():
        if lid.split("|")[1] != "f" or G.find(lid) not in group_name:
            continue
        b, _, key = nodes[0].split("|", 2)
        owner_names[gname(b, "c", matcher.parse_fkey(key)[0])].add(group_name[G.find(lid)][0])
    n_f = 0
    for lid, nodes in lineage_nodes.items():
        g = G.find(lid)
        if g not in votes or g in group_name:
            continue
        (nm, k), = votes[g].most_common(1)
        if len(votes[g]) > 1:
            continue
        b, _, key = nodes[0].split("|", 2)
        on = gname(b, "c", matcher.parse_fkey(key)[0])
        if nm in owner_names[on] or keyword.iskeyword(nm):
            continue
        owner_names[on].add(nm)
        group_name[g] = (nm, "inferred", "auto: NBT key")
        n_f += 1

    # trivial getters/setters of named fields
    acc = defaultdict(Counter)
    for b, J in jars.items():
        if b == "dev:dev":
            continue
        for c in J.classes.values():
            if c.name in J.lib:
                continue
            for m in c.methods:
                code = [x for x in (m.code or ()) if x[0] not in ("label", "line")]
                if m.name.startswith("<") or m.access & 0x1000:
                    continue
                f = None
                if len(code) == 3 and code[0][0] == "aload_0" and code[1][0] == "getfield" and code[2][0].endswith("return") and code[1][1][0] == c.name:
                    f, kind = code[1][1], "get"
                elif len(code) == 4 and code[0][0] == "aload_0" and code[1][0].endswith("load_1") and code[2][0] == "putfield" and code[3][0] == "return" and code[2][1][0] == c.name:
                    f, kind = code[2][1], "set"
                if f is None or f not in J.fields:
                    continue
                fv = gname(b, "f", matcher.fkey(f))
                if not fv or fv[1] == "placeholder" or fv[0].startswith(("this$", "val$")):
                    continue
                fn = fv[0]
                base = fn[0].upper() + fn[1:]
                if kind == "get":
                    nm = fn if f[2] == "Z" and re.match(r"(is|has|can|should)[A-Z]", fn) else ("is" + base if f[2] == "Z" else "get" + base)
                else:
                    nm = "set" + (base[2:] if f[2] == "Z" and re.match(r"Is[A-Z]", base) else base)
                ml = L.get(node(b, "m", matcher.mkey((c.name, m.name, m.desc))))
                if ml is not None:
                    acc[G.find(ml)][nm] += 1
    # method names: must not clash with another named method of the same descriptor arity in the owner
    owner_m = defaultdict(set)
    for lid, nodes in lineage_nodes.items():
        if lid.split("|")[1] != "m" or G.find(lid) not in group_name:
            continue
        for nd in nodes[:1]:
            b, _, key = nd.split("|", 2)
            mk = matcher.parse_mkey(key)
            owner_m[gname(b, "c", mk[0])].add(group_name[G.find(lid)][0])
    n_m = 0
    for lid, nodes in lineage_nodes.items():
        g = G.find(lid)
        if g not in acc or g in group_name or len(acc[g]) > 1:
            continue
        nm = next(iter(acc[g]))
        b, _, key = nodes[0].split("|", 2)
        on = gname(b, "c", matcher.parse_mkey(key)[0])
        if nm in owner_m[on]:
            continue
        owner_m[on].add(nm)
        group_name[g] = (nm, "inferred", "auto: accessor")
        n_m += 1
    print(f"auto heuristics: {n_f} fields from NBT keys, {n_m} accessors")


def this0_field(c):
    """The synthetic field javac assigns from the first constructor parameter (the enclosing instance)."""
    syn = {f.name: f for f in c.fields if f.access & ACC_SYNTHETIC and not f.access & ACC_STATIC}
    if not syn:
        return None
    for m in c.methods:
        if m.name != "<init>" or not m.code:
            continue
        code = m.code
        for i in range(len(code) - 2):
            if code[i][0] == "aload_0" and code[i + 1][0] == "aload_1" and code[i + 2][0] == "putfield"                     and code[i + 2][1][0] == c.name and code[i + 2][1][1] in syn:
                return syn[code[i + 2][1][1]]
    return None


def synthetic_ctor_users(J, c):
    """Classes calling c's synthetic constructor (javac's access path to a private nested class's constructor)."""
    syn = [m for m in c.methods if m.name == "<init>" and m.access & ACC_SYNTHETIC]
    if not syn:
        return set()
    keys = {(c.name, m.name, m.desc) for m in syn}
    return {cc.name for cc in J.classes.values() if cc.name != c.name
            for m in cc.methods for op, arg in (m.code or ()) if op == "invokespecial" and arg in keys}


def inner_outer(J, c):
    """If c is (by bytecode evidence) an inner/anonymous class, return its outer class (obf name)."""
    users = synthetic_ctor_users(J, c)
    if len(users) == 1:
        return users.pop()
    # javac's empty synthetic "access token" class (parameter of a synthetic constructor): Outer$N
    if c.access & ACC_SYNTHETIC and not c.fields and all(m.name == "<init>" for m in c.methods):
        for cc in J.classes.values():
            for m in cc.methods:
                if m.name == "<init>" and m.access & ACC_SYNTHETIC and f"L{c.name};" in m.desc:
                    o = inner_outer(J, cc)
                    return o or cc.name
    f = this0_field(c)
    if f is not None and f.desc.startswith("L"):
        t = f.desc[1:-1]
        if t in J.classes and t != c.name and t not in J.lib:
            return t
    syn = [f for f in c.fields if f.access & ACC_SYNTHETIC and not f.access & ACC_STATIC]
    # calls to another class's synthetic accessors (access$NNN) only happen from classes nested in it
    acc_owner = set()
    for m in c.methods:
        for op, arg in (m.code or ()):
            if op == "invokestatic" and arg[0] != c.name and arg[0] in J.classes:
                tm = J.methods.get(arg)
                if tm is not None and tm.access & ACC_SYNTHETIC:
                    acc_owner.add(arg[0])
    if len(acc_owner) == 1:
        return acc_owner.pop()
    if not syn:
        return None
    # captured variables only (static context): outer = the single class instantiating it
    users = {cc.name for cc in J.classes.values() if cc.name != c.name
             for m in cc.methods for op, arg in (m.code or ()) if op == "new" and arg == c.name}
    return users.pop() if len(users) == 1 else None


def is_anonymous(J, c, outer):
    """Anonymous if instantiated at exactly one site (in the outer class), never named elsewhere as a type,
    and its constructor only stores synthetic fields (anonymous classes cannot declare constructors)."""
    if c.access & ACC_SYNTHETIC and not c.fields:
        return True   # javac access-token class
    inits = [m for m in c.methods if m.name == "<init>"]
    if len(inits) != 1 or inits[0].access & ACC_SYNTHETIC:
        return False
    synth = {f.name for f in c.fields if f.access & ACC_SYNTHETIC}
    for op, arg in (inits[0].code or ()):
        if op == "putfield" and arg[0] == c.name and arg[1] not in synth:
            return False
    sites = 0
    for cc in J.classes.values():
        for m in cc.methods:
            for op, arg in (m.code or ()):
                if op == "new" and arg == c.name:
                    sites += 1 if cc.name == outer else 100
                elif op in ("checkcast", "instanceof", "anewarray") and arg == c.name:
                    sites += 100
        for f in cc.fields:
            if f.desc == f"L{c.name};":
                sites += 100
    return sites == 1


def auto_member_name(lid, nodes, jars, L, G, group_name):
    """Heuristic inferred names that need no judgement (javac synthetics)."""
    kind = lid.split("|")[1]
    for n in nodes:
        b, k, key = n.split("|", 2)
        if b == "dev:dev":
            continue
        J = jars[b]
        if kind == "m":
            mk = matcher.parse_mkey(key)
            m = J.methods[mk]
            if m.access & ACC_SYNTHETIC and m.access & ACC_STATIC and not m.access & ACC_BRIDGE:
                return None  # access$NNN numbered per class later
        else:
            fk = matcher.parse_fkey(key)
            f = J.fields[fk]
            if f.access & ACC_SYNTHETIC and fk[2] == "[I":
                return None
    return None


if __name__ == "__main__":
    main()
