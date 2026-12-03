"""Parameter names from the Pocket Edition headers.

usage: params.py            read the PE headers, write names/pe_params.tsv (needs the PE source and work/ + mappings/)

A PE declaration gives its parameter names to a method when class name, method name and number of parameters are equal and every
parameter type agrees (int/short/byte/boolean/long, float or double, String, or the same class name). Declarations that agree
but use different names are skipped, and so are names that would hide a static field of the class or its supertypes in the
decompiled source. The file names/pe_params.tsv is an input of emit.py and extras.py, so regenerating needs no PE source.

names/pe_params.tsv: owner, method, descriptor (all named), parameter names separated by commas, PE file
"""
import os, re, sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PE = r"D:\Downoloads\Pocket\reference\Original-Pe\handheld\src"
TSV = os.path.join(ROOT, "names", "pe_params.tsv")
SKIP_DIRS = ("raknet", "app", "SDL", "network\\raknet")
KEYWORDS = set("""abstract assert boolean break byte case catch char class const continue default do double else enum extends final
finally float for goto if implements import instanceof int interface long native new package private protected public return short
static strictfp super switch synchronized this throw throws transient try void volatile while true false null""".split())
ARG = re.compile(r"\[*(?:L[^;]+;|[ZBCSIJFD])")
ALIAS = {"ModelPart": "Cube"}      # PE keeps the Java class Cube as ModelPart (renderRollable and others match)


def args_of(desc):
    return ARG.findall(desc[1:desc.index(")")])


def strip(src):
    src = re.sub(r"/\*.*?\*/", " ", src, flags=re.S)
    src = re.sub(r"//[^\n]*", " ", src)
    src = re.sub(r"^[ \t]*#[^\n]*(?:\\\n[^\n]*)*", " ", src, flags=re.M)
    return re.sub(r'"(?:[^"\\]|\\.)*"', '""', src)


def split_args(s):
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch in "<(":
            depth += 1
        elif ch in ">)":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    return out + [cur] if cur.strip() else out


def declarations(path):
    """(class, method, [(type, name), ...]) for every member function declared in a class body."""
    src = strip(open(path, encoding="utf-8", errors="replace").read())
    out, stack, depth, text = [], [], 0, ""
    i = 0
    while i < len(src):
        ch = src[i]
        if ch == "{":
            m = re.search(r"\b(?:class|struct)\s+(\w+)[^;{}()]*$", text)
            depth += 1
            if m:
                stack.append((m.group(1), depth))
            elif stack and depth == stack[-1][1] + 1 and "(" in text:
                out.append((stack[-1][0], text))
                # skip the function body
                d = 1
                while d and i + 1 < len(src):
                    i += 1
                    d += (src[i] == "{") - (src[i] == "}")
                depth -= 1
            text = ""
        elif ch == "}":
            if stack and stack[-1][1] == depth:
                stack.pop()
            depth -= 1
            text = ""
        elif ch == ";":
            if stack and depth == stack[-1][1] and "(" in text:
                out.append((stack[-1][0], text))
            text = ""
        else:
            text += ch
        i += 1
    res = []
    for cls, t in out:
        t = re.sub(r"\b(public|private|protected)\s*:", " ", t)
        m = re.search(r"([~\w]+)\s*\(", t)
        if not m or "operator" in t[:m.start(1) + 1] or m.group(1).startswith("~"):
            continue
        d, j = 1, m.end()
        while d and j < len(t):
            d += (t[j] == "(") - (t[j] == ")")
            j += 1
        ps = []
        for a in split_args(t[m.end():j - 1]):
            a = a.split("=")[0].strip()
            if a == "void":
                continue
            mm = re.match(r"^(.*?)(\w+)\s*(\[\s*\w*\s*\])?$", a, re.S)
            ps.append((mm.group(1) + ("*" if mm.group(3) else ""), mm.group(2)) if mm and mm.group(1).strip() else (a, None))
        res.append((cls, m.group(1), ps))
    return res


PRIM = {"I": {"int"}, "S": {"short", "int"}, "B": {"byte", "char", "int", "signed char", "unsigned char"}, "Z": {"bool", "boolean"},
        "J": {"long", "long long", "int64_t", "__int64", "unsigned int"}, "F": {"float"}, "D": {"double", "float"}, "C": {"char"}}


def agree(desc, t):
    t = re.sub(r"\b(const|struct|class|virtual|std::)\b|std::", " ", t)
    ptr = t.count("*") + ("vector<" in t)
    t = re.sub(r"[&*]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = ALIAS.get(t, t)
    if desc.startswith("["):
        e = desc[1:]
        return ptr == 1 and len(e) == 1 and any(t == x for x in PRIM[e])
    if len(desc) == 1:
        return ptr == 0 and t in PRIM[desc]
    n = desc[1:-1].rsplit("/", 1)[-1].replace("$", "::")
    if n == "String":
        return t == "string"
    return t == n or t.split("::")[-1] == n.split("::")[-1]


def extract():
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import names as namesmod, match_pair
    from classfile import ACC_STATIC
    decl = defaultdict(list)
    for d, _, fs in os.walk(PE):
        rel = os.path.relpath(d, PE)
        if rel.split(os.sep)[0] in SKIP_DIRS or rel.startswith(SKIP_DIRS[-1]):
            continue
        for f in sorted(fs):
            if f.endswith(".h"):
                for cls, name, ps in declarations(os.path.join(d, f)):
                    decl[(cls, name)].append((ps, os.path.join(rel, f).replace("\\", "/")))
    # every method of every build, in named form (names that are official or pe, or constructors)
    rows, statics = {}, {}
    for b in namesmod.builds():
        if b == "dev:dev":
            continue
        side, bid = b.split(":", 1)
        J = match_pair.load(b)
        cls, meth, fields = {}, [], []
        for line in open(os.path.join(ROOT, "mappings", side, bid + ".tsv"), encoding="utf-8"):
            if line.startswith("#"):
                continue
            p = line.rstrip("\n").split("\t")
            (cls.__setitem__(p[1], p[4]) if p[0] == "CLASS" else meth.append(p) if p[0] == "METHOD" else fields.append(p))
        rd = lambda desc: re.sub(r"L([^;]+);", lambda m: "L" + cls.get(m.group(1), m.group(1)) + ";", desc)
        st = defaultdict(set)
        sf = {(c.name, f.name, f.desc) for c in J.classes.values() for f in c.fields if f.access & ACC_STATIC}
        for p in fields:
            if (p[1], p[2], p[3]) in sf:
                st[p[1]].add(p[4])
        def hidden(o):
            seen = set()
            while o in J.classes:
                seen |= st[o]
                for i in J.classes[o].interfaces:
                    seen |= st[i]
                o = J.classes[o].super
            return seen
        hid = {}
        for p in meth:
            o, name, desc = p[1], p[4], p[3]
            if o in J.lib or not args_of(desc) or p[2] != "<init>" and p[5] not in ("official", "pe"):
                continue
            if o not in hid:
                hid[o] = hidden(o)
            rows.setdefault((cls[o], name if p[2] != "<init>" else "<init>", rd(desc)), [set(), b])[0].update(hid[o])
        for c in J.classes.values():        # constructors have no METHOD row
            for m in c.methods:
                if m.name == "<init>" and c.name not in J.lib and args_of(m.desc):
                    if c.name not in hid:
                        hid[c.name] = hidden(c.name)
                    rows.setdefault((cls[c.name], "<init>", rd(m.desc)), [set(), b])[0].update(hid[c.name])
    out = []
    for (owner, name, desc), (hide, b) in sorted(rows.items()):
        simple = owner.rsplit("/", 1)[-1].split("$")[-1]
        pname = simple if name == "<init>" else name
        a = args_of(desc)
        found = {}
        for ps, f in decl.get((simple, pname), []):
            if len(ps) == len(a) and all(n and agree(x, t) for x, (t, n) in zip(a, ps)):
                ns = tuple(n[1:] if n.startswith("_") and len(n) > 1 and not n[1].isdigit() else n for _, n in ps)
                if len(set(ns)) == len(ns) and not any(n in KEYWORDS or n in hide for n in ns):
                    found[ns] = f
        if len(found) == 1:
            (ns, f), = found.items()
            out.append("\t".join([owner, name, desc, ",".join(ns), f]))
    with open(TSV, "w", encoding="utf-8", newline="\n") as f:
        f.write("# owner, method, descriptor, parameter names, PE header (tag pe). Written by scripts/params.py\n")
        f.write("\n".join(out) + "\n")
    print(f"PE declarations {sum(map(len, decl.values()))}; methods with parameters {len(rows)}, named from PE {len(out)}")


def load():
    if not os.path.exists(TSV):
        return {}
    return {tuple(p[:3]): p[3].split(",") for p in (l.rstrip("\n").split("\t") for l in open(TSV, encoding="utf-8")) if len(p) == 5}


def slots(desc, static):
    """Local variable number of every parameter."""
    n, out = 0 if static else 1, []
    for a in args_of(desc):
        out.append(n)
        n += 2 if a in ("J", "D") else 1
    return out


if __name__ == "__main__":
    extract()
