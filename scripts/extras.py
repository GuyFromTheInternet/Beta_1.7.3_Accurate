"""Decompile metadata for one build, derived from its mappings: nesting (InnerClasses/EnclosingMethod)
and generic signatures carried over from the dev jar.

work/extras/<side>-<build>.tsv rows (all names in the named namespace):
  INNER  <inner> <outer or ""> <simple name or ""> <flags>
  ENCL   <inner> <owner> <method name or ""> <method desc or "">
  SIG    c|f|m <owner> <name> <desc> <signature>
  EXC    <owner> <name> <desc> <exceptions>
  PAR    <owner> <name> <desc> <parameter names>
"""
import json, os, re, sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import classfile, matcher, match_pair, names, generics, params, throws
from classfile import ACC_BRIDGE
from classfile import ACC_STATIC, ACC_SYNTHETIC, ACC_ENUM, ACC_INTERFACE, ACC_PUBLIC, ACC_FINAL, ACC_ABSTRACT

ROOT = match_pair.ROOT
SIG_CLS = re.compile(r"L([^;<]+)")


def read_mapping(b):
    side, bid = b.split(":", 1)
    cls, fld, mth = {}, {}, {}
    for line in open(os.path.join(ROOT, "mappings", side, bid + ".tsv"), encoding="utf-8"):
        if line.startswith("#"):
            continue
        p = line.rstrip("\n").split("\t")
        if p[0] == "CLASS":
            cls[p[1]] = (p[4], p[5], p[7])
        elif p[0] == "FIELD":
            fld[(p[1], p[2], p[3])] = (p[4], p[5], p[7])
        elif p[0] == "METHOD":
            mth[(p[1], p[2], p[3])] = (p[4], p[5], p[7])
    return cls, fld, mth


def erase(sig, is_method):
    """Erase a generic signature to a descriptor (type variables -> their first bound is unknown; skip those)."""
    out, i, depth = [], 0, 0
    s = sig
    if s.startswith("<"):
        # method/class type params: skip
        d = 0
        for j, ch in enumerate(s):
            d += ch == "<"
            d -= ch == ">"
            if d == 0:
                s = s[j + 1:]
                break
    res = []
    depth = 0
    for ch in s:
        if ch == "<":
            depth += 1
            continue
        if ch == ">":
            depth -= 1
            continue
        if depth == 0:
            res.append(ch)
    s = "".join(res)
    s = re.sub(r"\^L[^;]+;", "", s)  # throws
    return s


def main(b):
    J = match_pair.load(b)
    dev = match_pair.load("dev:dev")
    cls, fld, mth = read_mapping(b)
    named_set = {v[0] for v in cls.values()}
    rev = {v[0]: k for k, v in cls.items()}
    rows = []

    def rd(desc):
        return matcher.DESC_CLS.sub(lambda mo: "L" + cls.get(mo.group(1), (mo.group(1),))[0] + ";", desc)

    # ---- nesting ----
    dev_inner = {}
    for dc in dev.classes.values():
        for (i, o, n, fl) in dc.inner:
            if i == dc.name:
                dev_inner[i] = (o, n, fl)
    for obf, (named, tag, lid) in sorted(cls.items()):
        if obf in J.lib:
            continue
        simple = named.rsplit("/", 1)[-1]
        if "$" not in simple:
            continue
        outer_named, inner_simple = named.rsplit("$", 1)
        if outer_named not in rev:
            continue
        c = J.classes[obf]
        anonymous = inner_simple.isdigit()
        dn = lid.split("|", 2)[2] if lid.startswith("dev:dev|c|") else None
        if dn and dn == named and dn in dev_inner:
            o, n, fl = dev_inner[dn]
        else:
            o, n = (None, None) if anonymous else (outer_named, inner_simple)
            fl = c.access & (ACC_PUBLIC | ACC_FINAL | ACC_INTERFACE | ACC_ABSTRACT | ACC_SYNTHETIC | ACC_ENUM)
            outer_obf = rev[outer_named]
            t0 = names.this0_field(c)
            has_this = t0 is not None and t0.desc == f"L{outer_obf};"
            if (not has_this and not anonymous) or c.access & (ACC_ENUM | ACC_INTERFACE):
                fl |= ACC_STATIC
            if anonymous:
                fl &= ~ACC_PUBLIC
        switch_map = c.fields and all(f.access & ACC_SYNTHETIC and f.access & ACC_STATIC and f.desc == "[I" for f in c.fields)
        token = c.access & ACC_SYNTHETIC and not c.fields and all(m.name == "<init>" for m in c.methods)
        if switch_map or token:
            fl = ACC_STATIC | ACC_SYNTHETIC
        rows.append(["INNER", named, o or "", n or "", str(fl)])
        if switch_map or token:
            rows.append(["ENCL", named, outer_named, "", ""])
        elif anonymous:
            # enclosing method: the method that instantiates it
            encl = None
            for cc in [J.classes[rev[outer_named]]] + list(J.classes.values()):
                for m in cc.methods:
                    if any(op == "new" and arg == obf for op, arg in (m.code or ())):
                        encl = (cc.name, m)
                        break
                if encl:
                    break
            if encl:
                owner = cls[encl[0]][0]
                m = encl[1]
                if m.name == "<clinit>":
                    rows.append(["ENCL", named, owner, "", ""])
                else:
                    mn = mth[(encl[0], m.name, m.desc)][0]
                    rows.append(["ENCL", named, owner, mn, rd(m.desc)])

    # ---- generic signatures from the dev jar ----
    def sig_ok(sig, desc_named):
        for x in SIG_CLS.findall(sig):
            if x.startswith(("java/", "javax/")):
                continue
            if x not in named_set:
                return False
        e = erase(sig, desc_named.startswith("("))
        return "T" not in re.sub(r"L[^;]+;", "", e) and e == desc_named if not desc_named.startswith("(") else True

    for obf, (named, tag, lid) in cls.items():
        if lid.startswith("dev:dev|c|") and tag == "official":
            dc = dev.classes.get(lid.split("|", 2)[2])
            if dc is not None and dc.signature and dc.name == named:
                if all(x in named_set or x.startswith(("java/", "javax/")) for x in SIG_CLS.findall(dc.signature)):
                    c = J.classes[obf]
                    # superclass/interfaces in the signature must match the build's
                    rows.append(["SIG", "c", named, "", "", dc.signature])
    for (o, n, d), (named, tag, lid) in fld.items():
        if not lid.startswith("dev:dev|f|") or tag != "official":
            continue
        dk = matcher.parse_fkey(lid.split("|", 2)[2])
        df = dev.fields.get(dk)
        if df is None or not df.signature:
            continue
        nd = rd(d)
        if dk[2] != nd:
            continue
        if sig_ok(df.signature, nd):
            rows.append(["SIG", "f", cls[o][0], named, nd, df.signature])
    for (o, n, d), (named, tag, lid) in mth.items():
        if not lid.startswith("dev:dev|m|") or tag != "official":
            continue
        dk = matcher.parse_mkey(lid.split("|", 2)[2])
        dm = dev.methods.get(dk)
        if dm is None or not dm.signature:
            continue
        nd = rd(d)
        if dk[2] != nd:
            continue
        if all(x in named_set or x.startswith(("java/", "javax/")) for x in SIG_CLS.findall(dm.signature)):
            rows.append(["SIG", "m", cls[o][0], named, nd, dm.signature])

    rows += library_signatures(J, cls, fld, mth, named_set, rd)
    rows += new_members_of_generic_classes(J, dev, cls, mth, rows, rd)
    rows += inferred_generics(J, dev, cls, fld, mth, rows, rd)

    # throws clauses (stripped by ProGuard): dev jar + inference; bundled libraries get the dev copy's clauses
    for c in J.classes.values():
        if c.name in J.lib and c.name in dev.classes:
            dm = {(m.name, m.desc): m for m in dev.classes[c.name].methods}
            for m in c.methods:
                o = dm.get((m.name, m.desc))
                if o is not None and o.exceptions:
                    rows.append(["EXC", c.name, m.name, m.desc, ",".join(o.exceptions)])
    for (o, n, d), ex in throws.infer(J, throws.dev_throws_for(b, J)).items():
        if (o, n, d) in mth and o not in J.lib:
            rows.append(["EXC", cls[o][0], mth[(o, n, d)][0], rd(d), ",".join(sorted(cls.get(x, (x,))[0] for x in ex))])

    # parameter names from PE headers (names/pe_params.tsv)
    pn = params.load()
    for c in J.classes.values():
        for m in c.methods:
            if m.access & ACC_SYNTHETIC or (m.name != "<init>" and (c.name, m.name, m.desc) not in mth):
                continue
            name = m.name if m.name == "<init>" else mth[(c.name, m.name, m.desc)][0]
            ns = pn.get((cls[c.name][0], name, rd(m.desc)))
            if ns:
                rows.append(["PAR", cls[c.name][0], name, rd(m.desc), ",".join(ns)])

    os.makedirs(os.path.join(ROOT, "work", "extras"), exist_ok=True)
    out = os.path.join(ROOT, "work", "extras", b.replace(":", "-") + ".tsv")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write("\t".join(r) + "\n")
    print(f"extras {b}: {sum(r[0]=='INNER' for r in rows)} inner, {sum(r[0]=='ENCL' for r in rows)} enclosing, {sum(r[0]=='SIG' for r in rows)} signatures")


def library_signatures(J, cls, fld, mth, named_set, rd):
    """Signatures of obfuscated bundled libraries (builds.json "libraries"), taken from the library's own jar for
    classes and members that have the same name and descriptor there."""
    rows = []
    for lib in json.load(open(os.path.join(ROOT, "builds.json"), encoding="utf-8")).get("libraries", []):
        path = os.path.join(ROOT, lib["path"])
        if not os.path.exists(path):
            continue
        A, _ = classfile.read_jar(path)
        A = {c.name: c for c in (A.values() if isinstance(A, dict) else A)}
        known = lambda sig: all(x in named_set or x.startswith(("java/", "javax/")) for x in SIG_CLS.findall(sig))
        skip = set()            # classes whose own signature could not be carried: their members may use its type variables
        for c in J.classes.values():
            named = cls[c.name][0]
            a = A.get(named)
            if a is None or not a.signature:
                continue
            if a.super == rd(f"L{c.super};")[1:-1] and list(a.interfaces) == [rd(f"L{i};")[1:-1] for i in c.interfaces] and known(a.signature):
                rows.append(["SIG", "c", named, "", "", a.signature])
            else:
                skip.add(named)
        for kind, table in (("f", fld), ("m", mth)):
            for (o, n, d), (named, tag, lid) in table.items():
                a = A.get(cls[o][0])
                if a is None or cls[o][0] in skip:
                    continue
                nd = rd(d)
                for m in (a.fields if kind == "f" else a.methods):
                    if m.name == named and m.desc == nd and m.signature and known(m.signature):
                        rows.append(["SIG", kind, cls[o][0], named, nd, m.signature])
    return rows


JDK_GENERIC = {
    # supertype -> (type params, {method name + erased desc: signature using the params})
    "java/lang/Comparable": (["T"], {"compareTo(Ljava/lang/Object;)I": "(TT;)I"}),
    "java/util/Comparator": (["T"], {"compare(Ljava/lang/Object;Ljava/lang/Object;)I": "(TT;TT;)I"}),
}


def class_tparams(sig):
    """Type parameter names of a class signature like <T:Lx;U::Ly;>Lsuper;"""
    if not sig or not sig.startswith("<"):
        return []
    names, i, depth, tok = [], 1, 0, ""
    expecting_name = True
    while i < len(sig):
        ch = sig[i]
        if depth == 0 and ch == ">":
            break
        if expecting_name:
            if ch == ":":
                names.append(tok)
                tok = ""
                expecting_name = False
            else:
                tok += ch
            i += 1
            continue
        # inside bounds: skip types until the next identifier at depth 0
        if ch == ":":
            i += 1
            continue
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth -= 1
        elif ch == ";" and depth == 0:
            # end of one bound; next char is ':' (another bound) or a new name or '>'
            if i + 1 < len(sig) and sig[i + 1] not in ":>":
                expecting_name = True
        i += 1
    return names


def sig_args(msig):
    """Top-level parameter type strings of a method signature."""
    s = msig[msig.index("(") + 1:msig.index(")")]
    out, i = [], 0
    while i < len(s):
        j = i
        while s[j] == "[":
            j += 1
        if s[j] in "LT":
            d = 0
            while True:
                if s[j] == "<":
                    d += 1
                elif s[j] == ">":
                    d -= 1
                elif s[j] == ";" and d == 0:
                    break
                j += 1
        out.append(s[i:j + 1])
        i = j + 1
    return out


def new_members_of_generic_classes(J, dev, cls, mth, rows, rd):
    """Methods added after the dev jar to a class that is generic in the dev jar (MobRenderer<T extends Mob>).

    Evidence is the bridge method of a subclass: it narrows a parameter or the result whose type is the bound of one of
    the class's type variables, so the superclass method is declared with that variable. Without this the subclass method
    would be an overload instead of an override."""
    have = {(r[1], r[2], r[3], r[4]) for r in rows if r[0] == "SIG"}
    rev = {v[0]: k for k, v in cls.items()}
    bounds = {}
    for o, (named, tag, lid) in cls.items():
        dc = dev.classes.get(lid.split("|", 2)[2]) if lid.startswith("dev:dev|c|") else None
        if dc is not None and dc.signature and dc.signature.startswith("<") and ("c", named, "", "") in have:
            head = dc.signature[:dc.signature.index(">L") + 1] if ">L" in dc.signature else dc.signature
            bounds[o] = {"L" + rev.get(b, b) + ";": v for v, b in re.findall(r"(\w+)::?L([\w/$]+)", head)}
    out, args = {}, generics.args_of
    for c in J.classes.values():
        for m in c.methods:
            if not m.access & ACC_BRIDGE or not m.code:
                continue
            t = next((a for op, a in m.code if op.startswith("invoke") and a[0] == c.name and a[1] == m.name or
                      op.startswith("invoke") and a[0] == c.name and not a[1].startswith("<")), None)
            if t is None or len(args(t[2])) != len(args(m.desc)):
                continue
            p = c.super
            while p in J.classes:
                k = (p, m.name, m.desc)
                if p in bounds and k in J.methods and k in mth:
                    key = ("m", cls[p][0], mth[k][0], rd(m.desc))
                    if key not in have:
                        ps = [f"T{bounds[p][e]};" if e != x and e in bounds[p] else rd(e) for e, x in zip(args(m.desc), args(t[2]))]
                        re_, rt = generics.ret_of(m.desc), generics.ret_of(t[2])
                        ret = f"T{bounds[p][re_]};" if re_ != rt and re_ in bounds[p] else rd(re_)
                        sig = "(" + "".join(ps) + ")" + ret
                        if sig != rd(m.desc):
                            out[key] = sig
                p = J.classes[p].super
    return [["SIG", *k, s] for k, s in out.items()]


def inferred_generics(J, dev, cls, fld, mth, rows, rd):
    have = {(r[1], r[2], r[3], r[4]) for r in rows if r[0] == "SIG"}
    out = []
    info = generics.collect(J, dev_seeds(J, cls, fld, mth, rows))

    def gtype(desc, parts):
        if not desc.startswith("L"):
            return None
        n = desc[1:-1]
        if n in generics.MAPS:
            if "K" not in parts and "V" not in parts:
                return None
            return f"L{n}<{rd(parts.get('K', 'Ljava/lang/Object;'))}{rd(parts.get('V', 'Ljava/lang/Object;'))}>;"
        if n in generics.COLL and "E" in parts:
            return f"L{n}<{rd(parts['E'])}>;"
        return None

    meth_parts = defaultdict(dict)
    for o, parts in info.items():
        if o[0] == "f":
            k = o[1]
            if k not in fld or k[0] in J.lib:
                continue
            g = gtype(k[2], parts)
            key = ("f", cls[k[0]][0], fld[k][0], rd(k[2]))
            if g and key not in have:
                out.append(["SIG", *key, g])
        elif o[0] == "r":
            meth_parts[o[1]]["r"] = parts
        elif o[0] == "p":
            meth_parts[o[1]][o[2]] = parts
    bridge_targets = set()
    for c in J.classes.values():
        for m in c.methods:
            if m.access & ACC_BRIDGE:
                for op, t in (m.code or ()):
                    if op.startswith("invoke") and t[0] == c.name and not t[1].startswith("<"):
                        bridge_targets.add(t)
    for mk, d in meth_parts.items():
        if mk not in mth or mk[0] in J.lib or mk in bridge_targets:
            continue
        m = J.methods[mk]
        if m.access & 0x1000:
            continue
        key = ("m", cls[mk[0]][0], mth[mk][0], rd(mk[2]))
        if key in have:
            continue
        args = generics.args_of(mk[2])
        parts_s, any_g = [], False
        for i, a in enumerate(args):
            g = gtype(a, d[i]) if i in d else None
            any_g |= g is not None
            parts_s.append(g or rd(a))
        r = generics.ret_of(mk[2])
        g = gtype(r, d["r"]) if "r" in d else None
        any_g |= g is not None
        if any_g:
            out.append(["SIG", *key, "(" + "".join(parts_s) + ")" + (g or rd(r))])

    # new generic supertypes (no dev signature): a single type parameter T where subclasses bridge Object -> X
    synth = synthesize_type_params(J, cls, mth, have, rd)
    out += synth["rows"]
    have |= {(r[1], r[2], r[3], r[4]) for r in synth["rows"]}
    synth_params = synth["params"]
    synth_done = set(synth_params) | synth.get("bound", set())

    # generic supertypes, from bridge methods
    dev_cls = {}
    for o, (named, tag, lid) in cls.items():
        if lid.startswith("dev:dev|c|"):
            dc = dev.classes.get(lid.split("|", 2)[2])
            if dc is not None:
                dev_cls[o] = dc
    for c in J.classes.values():
        if c.name in J.lib or ("c", cls[c.name][0], "", "") in have:
            continue
        binds = defaultdict(dict)
        for m in c.methods:
            if not m.access & ACC_BRIDGE or not m.code:
                continue
            tgt = next((a for op, a in m.code if op.startswith("invoke") and a[0] == c.name and not a[1].startswith("<")), None)
            if tgt is None:
                continue
            targs = generics.args_of(tgt[2])
            for st in [c.super] + list(c.interfaces):
                if st in JDK_GENERIC:
                    tps, ms = JDK_GENERIC[st]
                    msig = ms.get(m.name + m.desc)
                elif st in synth_params:
                    tps, ms = ["T"], synth_params[st]
                    msig = ms.get(m.name + m.desc)
                elif st in dev_cls and dev_cls[st].signature:
                    tps = class_tparams(dev_cls[st].signature)
                    if (st, m.name, m.desc) not in J.methods:
                        continue
                    lid = mth.get((st, m.name, m.desc), (None, None, ""))[2]
                    dm = dev.methods.get(matcher.parse_mkey(lid.split("|", 2)[2])) if lid.startswith("dev:dev|m|") else None
                    msig = dm.signature if dm is not None else None
                else:
                    continue
                if not msig or not tps:
                    continue
                for i, sa in enumerate(sig_args(msig)):
                    if sa.startswith("T") and i < len(targs):
                        binds[st][sa[1:-1]] = targs[i]
        if not binds:
            continue

        def stype(t):
            nm = cls.get(t, (t,))[0]
            if t in binds:
                tps = JDK_GENERIC[t][0] if t in JDK_GENERIC else (["T"] if t in synth_params else class_tparams(dev_cls[t].signature))
                if all(tp in binds[t] for tp in tps):
                    return "L" + nm + "<" + "".join(rd(binds[t][tp]) for tp in tps) + ">;"
            return "L" + nm + ";"
        sig = stype(c.super) + "".join(stype(i) for i in c.interfaces)
        if c.name in synth_done:
            continue  # signature already written by synthesize_type_params
        out.append(["SIG", "c", cls[c.name][0], "", "", sig])
    return out


SIMPLE_ARGS = re.compile(r"^L([\w/$]+)<((?:L[\w/$]+;)+)>;$")


def dev_seeds(J, cls, fld, mth, rows):
    """Element types known from dev-jar signatures (named) -> evidence for the obfuscated origins."""
    rev = {v[0]: k for k, v in cls.items()}

    def parts_of(sig):
        mo = SIMPLE_ARGS.match(sig)
        if not mo:
            return None
        base = mo.group(1)
        args = re.findall(r"L([\w/$]+);", mo.group(2))
        conv = ["L" + rev.get(a, a) + ";" for a in args]
        if base in generics.MAPS and len(conv) == 2:
            return {"K": conv[0], "V": conv[1]}
        if base in generics.COLL and len(conv) == 1:
            return {"E": conv[0]}
        return None

    fidx = {(cls[o][0], v[0], ): (o, n, d) for (o, n, d), v in fld.items()}
    seeds = {}
    for r in rows:
        if r[0] != "SIG" or r[1] != "f":
            continue
        k = fidx.get((r[2], r[3]))
        p = parts_of(r[5]) if k else None
        if p:
            seeds[("f", k)] = p
    midx = {(cls[o][0], v[0], ): None for (o, n, d), v in mth.items()}
    for r in rows:
        if r[0] != "SIG" or r[1] != "m":
            continue
        ret = r[5][r[5].rindex(")") + 1:]
        p = parts_of(ret)
        if not p:
            continue
        for (o, n, d), v in mth.items():
            if cls[o][0] == r[2] and v[0] == r[3]:
                seeds[("r", (o, n, d))] = p
    return seeds


def synthesize_type_params(J, cls, mth, have, rd):
    """Non-dev generic hierarchies, reconstructed from bridge methods.

    roots: types declaring methods with Object parameters that descendants implement via bridges (Object -> X)
    bound classes: descendants whose bridges fix X (one consistent X per class)
    pass-through classes: types between a root and a bound class without their own binding
    Each root and pass-through gets one type parameter T; supertypes inside the hierarchy get <T> or <X>.
    """
    subs = defaultdict(list)
    for c in J.classes.values():
        for st in [c.super] + list(c.interfaces):
            if st in J.classes and st not in J.lib:
                subs[st].append(c.name)

    def descendants(a):
        out, todo = [], list(subs.get(a, ()))
        while todo:
            x = todo.pop()
            if x not in out:
                out.append(x)
                todo.extend(subs.get(x, ()))
        return out

    def ancestors(x):
        return [s for s in J.supers(x) if s in J.classes and s not in J.lib]

    # candidate roots and their Object-taking methods
    roots = {}
    for a, A in J.classes.items():
        if a in J.lib or A.signature or ("c", cls[a][0], "", "") in have:
            continue
        om = [m for m in A.methods if not m.name.startswith("<") and "Ljava/lang/Object;" in m.desc and not m.access & 0x0A]
        if om:
            roots[a] = om
    binding, used = {}, defaultdict(lambda: defaultdict(set))
    bad = set()
    for a, om in roots.items():
        for x in descendants(a):
            X = J.classes[x]
            for m in om:
                br = J.methods.get((x, m.name, m.desc))
                if br is None or not br.access & ACC_BRIDGE:
                    continue
                tgt = next((t for op, t in (br.code or ()) if op.startswith("invoke") and t[0] == x and not t[1].startswith("<")), None)
                if tgt is None:
                    continue
                ea, ta = generics.args_of(m.desc), generics.args_of(tgt[2])
                for i, e in enumerate(ea):
                    if e == "Ljava/lang/Object;" and i < len(ta) and ta[i] != e:
                        if binding.get(x, ta[i]) != ta[i]:
                            bad.add(x)
                        binding[x] = ta[i]
                        used[a][m.name + m.desc].add(i)
    real_roots = {a for a in used}
    if not real_roots:
        return {"rows": [], "params": {}}
    generic = set(real_roots)          # classes with a type parameter T
    for x in binding:
        if x in bad:
            continue
        for anc in ancestors(x):
            if any(anc == r or r in ancestors(anc) for r in real_roots) and anc not in binding:
                generic.add(anc)
    # a bound class that is itself generic (root with its own bridges) is not supported: drop it
    generic -= set(binding)
    rows, params = [], {}

    def in_hier(t):
        return t in generic

    for x in sorted(generic | {b for b in binding if b not in bad}):
        X = J.classes[x]
        is_gen = x in generic
        arg = "TT;" if is_gen else rd(binding[x])

        def st(t):
            nm = "L" + cls.get(t, (t,))[0]
            return nm + ("<" + arg + ">;" if in_hier(t) else ";")
        sig = ("<T:Ljava/lang/Object;>" if is_gen else "") + (st(X.super) if X.super else "Ljava/lang/Object;") + "".join(st(i) for i in X.interfaces)
        rows.append(["SIG", "c", cls[x][0], "", "", sig])
        if x in used:
            ms = {}
            for m in roots[x]:
                key = m.name + m.desc
                if key not in used[x]:
                    continue
                ea = generics.args_of(m.desc)
                parts = ["TT;" if i in used[x][key] else rd(e) for i, e in enumerate(ea)]
                msig = "(" + "".join(parts) + ")" + rd(generics.ret_of(m.desc))
                ms[key] = msig
                rows.append(["SIG", "m", cls[x][0], mth[(x, m.name, m.desc)][0], rd(m.desc), msig])
            params[x] = ms
    for x in generic:
        params.setdefault(x, {})
    return {"rows": rows, "params": params, "bound": {b for b in binding if b not in bad}}


if __name__ == "__main__":
    main(sys.argv[1])
