"""Names for every parameter and local variable of the decompiled b1.7.3.

usage: localnames.py            write names/locals/client.tsv and server.tsv (needs work/raw from build_src.py, the dev jar, the PE source)
       localnames.py --left     also list the variables that only a weak rule named
       localnames.py --check    write nothing; exit 1 when the result differs from the files there

Evidence, strongest first:
  official  the dev jar's own variable tables (net/minecraft/client and isom were compiled with debug information). Parameters by
            method, locals by aligning the two method bodies (bodies.py).
  pe        the same function in the Pocket Edition source, bodies aligned
  inferred  everything else, the reason is in the note: names/locals/hand.txt, the same code elsewhere, the field or parameter the
            value goes to, what it is read from, the dev/PE name for its type, loop counters
The files are inputs of build_src.py (which renames the source) and emit.py (parameter names), so regenerating needs no PE source.

names/locals/<side>.tsv: owner, method, descriptor, number:raw name, name, tag, note
names/locals/hand.txt:   names chosen by reading the code, format at the top of the file
"""
import json, os, re, subprocess, sys, zipfile
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bodies, params

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "names", "locals")
RAW = re.compile(r"var\d+(x\d*)?$")
KEYWORDS = params.KEYWORDS | {"_", "String", "Object", "Integer", "Math", "System"}
simple = lambda o: re.split(r"[/$.]", o)[-1]
lower = lambda s: s[0].lower() + s[1:] if not s[:2].isupper() else s.lower() if s.isupper() else s[0].lower() + s[1:]
G = 6


def keys(meths):
    """Give every method a stable key; class initializer blocks of one class are numbered."""
    n, out = Counter(), {}
    for m in sorted(meths, key=lambda m: m.id):
        k = m.key()
        n[k] += 1
        out[m.id] = k if n[k] == 1 else (k[0], k[1], k[2] + "#%d" % n[k])
    return out


def read_hand(meths):
    """names/locals/hand.txt -> {(method, number in declaration order): (name, forced)}, {type: name}. Every entry must fit a variable."""
    out, types, bad = {}, {}, []
    by = defaultdict(list)
    for m in meths:
        by[m.owner.split("/")[-1] + "." + m.name].append(m)
        by["*." + m.name].append(m)
    for ln, line in enumerate(open(os.path.join(OUT, "hand.txt"), encoding="utf-8"), 1):
        line = line.strip()
        if not line or line[0] == "#":
            continue
        left, right = line.split(": ", 1)
        if left.startswith("type "):
            types[left[5:]] = right.strip()
            continue
        g = re.fullmatch(r"([^(\[]+?)(?:\((\d+)\)|\[(.+)\])?", left)
        ms = [m for m in by.get(g.group(1), ()) if (not g.group(2) or len(params.args_of(m.desc)) == int(g.group(2))) and (not g.group(3) or g.group(3) in m.desc)]
        for e in right.split():
            num, name = e.split("=", 1)
            nth = num.count("'")
            num = num.strip("'")
            hit = False
            for m in ms:
                vs = [v for v in m.vars if v.name == "var" + num] or [v for i, v in enumerate(m.vars) if v.kind == "param" and not RAW.match(v.name) and str(v.slot) == num]
                if nth < len(vs):
                    for v in vs if nth == 0 and "'" not in right else [vs[nth]]:
                        out[m, v.index] = (name.lstrip("!"), name[0] == "!")
                        hit = True
            if not hit:
                bad.append("%d: %s %s" % (ln, left, e))
    return out, types, bad


def dev_source():
    """Decompile the dev jar once (work/dev/src) with the same decompiler options and list its variables."""
    import build_src, glob
    d = os.path.join(ROOT, "work", "dev")
    src, tsv = os.path.join(d, "src"), os.path.join(d, "locals.tsv")
    if not os.path.exists(tsv):
        os.makedirs(src, exist_ok=True)
        libs = sorted(glob.glob(os.path.join(ROOT, "libs", "*.jar")))
        game = os.path.join(d, "game.jar")
        with zipfile.ZipFile(os.path.join(ROOT, params.DEV)) as zi, zipfile.ZipFile(game, "w", zipfile.ZIP_DEFLATED) as zo:
            for n in zi.namelist():
                if n.endswith(".class") and not n.startswith(build_src.LIB_PREFIX):
                    zo.writestr(n, zi.read(n))
        bundled = os.path.join(ROOT, "work", "build", "client-bundled-libs.jar")
        build_src.run(["java", "-Xmx2g", "-jar", build_src.VF] + build_src.VF_OPTS + ["-e=" + l for l in libs + [bundled]] + [game, src])
        build_src.list_locals(src, tsv, libs + [bundled], lenient=True)
    return src, tsv


def argo_source():
    """The same for the Argo jar of builds.json (its classes have variable tables too)."""
    import build_src
    path = next(os.path.join(ROOT, l["path"]) for l in json.load(open(os.path.join(ROOT, "builds.json"), encoding="utf-8"))["libraries"])
    d = os.path.join(ROOT, "work", "argo")
    src, tsv = os.path.join(d, "src"), os.path.join(d, "locals.tsv")
    if not os.path.exists(tsv):
        os.makedirs(src, exist_ok=True)
        build_src.run(["java", "-Xmx2g", "-jar", build_src.VF] + build_src.VF_OPTS + [path, src])
        build_src.list_locals(src, tsv, [path], lenient=True)
    return src, tsv


def same_type(v, w):
    a, b = (simple(re.sub(r"<.*>", "", x.type)) for x in (v, w))
    return a == b or a in bodies.PRIMS and b in bodies.PRIMS


def shingles(m):
    k = [t[0] for t in m.toks]
    return {tuple(k[i:i + G]) for i in range(len(k) - G + 1)}


class Index:
    """Finds methods with similar code."""

    def __init__(self, groups):
        self.idx, self.name = defaultdict(list), defaultdict(list)
        for src, ms in groups:
            for m in ms:
                self.name[src, simple(m.owner), m.name].append(m)
                for s in shingles(m):
                    self.idx[s].append((src, m))

    def like(self, m, n=5):
        score = Counter()
        for s in sorted(shingles(m)):       # a set has another order in every run
            l = self.idx.get(s, ())
            if l and len(l) <= 40:
                for e in l:
                    if e[1] is not m:
                        score[e] += 1 / len(l)
        return [e for e, _ in score.most_common(n)]


def votes(m, x, share=.6):
    """Aligned names: {variable of m: (variable or name of x, share of its votes)} for pairs that choose each other."""
    s, v, _ = bodies.align(m.toks, x.toks)
    back = defaultdict(Counter)
    for a, c in v.items():
        for b, k in c.items():
            back[b][a] += k
    out = {}
    for a, c in v.items():
        b, k = c.most_common(1)[0]
        tot = sum(c.values())
        if k / tot >= share and back[b].most_common(1)[0][0] is a:
            out[a] = (b, k / tot, k)
    return s, out


class Namer:
    def __init__(self, side, texts, meths, dev, pe, hand, types, other, argo=()):
        self.side, self.texts, self.meths, self.dev, self.pe, self.hand, self.types, self.other, self.argo = \
            side, texts, meths, dev, pe, hand, types, other, argo
        self.key = keys(meths)
        self.by_id = {m.id: m for m in meths}
        self.cand = defaultdict(list)       # variable -> [(rank, name, tag, note)]
        self.name, self.why = {}, {}
        self.busy = defaultdict(list)       # file -> [(start, end, name)]

    def add(self, v, rank, name, tag, note):
        if name == "bitStream":             # PE passes a RakNet::BitStream where Java has a DataInputStream or DataOutputStream
            return
        if name and re.fullmatch(r"[A-Za-z_]\w*", name) and not RAW.match(name):
            if name[0] == "_" and tag != "official":
                name = name[1:]
            if name.endswith("_") and tag != "official":
                name = name[:-1]
            if name and name not in KEYWORDS and not name[0].isdigit():
                self.cand[v].append((rank, name, tag, note))

    # ---- evidence

    def gather(self):
        dp, pp = params.dev_params(), params.load()
        idx = Index([("dev", self.dev), ("pe", self.pe)])
        lib = defaultdict(list)
        for x in self.argo:
            lib[x.owner, x.name].append(x)
        for m in self.meths:
            k = self.key[m.id]
            ps = [v for v in m.vars if v.kind == "param"]
            if k in dp and len(dp[k]) == len(ps):
                for v, n in zip(ps, dp[k]):
                    self.add(v, 0, n, "official", "dev")
            for v in m.vars:
                if not RAW.match(v.name):
                    self.add(v, 2, v.name, "pe", "PE header " + k[0].split("/")[-1])
                h = self.hand.get((m, v.index))
                if h:
                    self.add(v, -1 if h[1] else 3, h[0], "inferred", "read in the code: " + self.evidence(m, v))
            if not m.vars:
                continue
            c = self.other.get(k)
            if c and [t[0] for t in c[0].toks] == [t[0] for t in m.toks] and len(c[0].vars) == len(m.vars):
                for v, (n, tag, note) in zip(m.vars, c[1]):
                    self.add(v, 1.5, n, tag, note)
                continue
            for x in lib[m.owner, m.name]:
                if x.desc == m.desc or len(lib[m.owner, m.name]) == 1:
                    same = len(x.vars) == len(m.vars) and [v.type for v in x.vars] == [v.type for v in m.vars]
                    vt = {v: (w, 1, 1) for v, w in zip(m.vars, x.vars)} if same else votes(m, x)[1]
                    for v, (w, _, _) in vt.items():
                        self.add(v, 3.6, w.name, "inferred", "variable table of the Argo jar")
            o, n = simple(m.owner), m.name
            own = [("dev", x) for x in idx.name["dev", o, n] if x.owner == m.owner] + [("pe", x) for x in idx.name["pe", o, o if n == "<init>" else n]]
            seen = set()
            for rank, l in ((0, own), (1, idx.like(m))):
                for src, x in l:
                    if id(x) in seen or not x.toks:
                        continue
                    seen.add(id(x))
                    s, vt = votes(m, x)
                    # PE hands a new Path back through an extra first parameter
                    out = int(src == "pe" and x.vars[:1] == ["path"] and m.desc.endswith("/Path;") and x.np == len(ps) + 1)
                    where = ("dev %s.%s" % (simple(x.owner), x.name)) if src == "dev" else "PE %s::%s (%s)" % (x.owner, x.name, x.where)
                    for v, (w, sh, cnt) in vt.items():
                        nm = w.name if src == "dev" else w
                        good = s + min(cnt, 5) / 50
                        if src == "dev" and not same_type(v, w):
                            continue
                        if src == "dev" and v.kind == "param" and w.kind != "param":
                            continue
                        if rank == 0 and src == "dev" and s >= .5:
                            self.add(v, 2.2 if v.kind == "param" else .5 - good / 10, nm, "official", "dev")
                        elif src == "pe" and v.kind == "param" and (w not in x.vars[:x.np] or rank and x.np != len(ps)
                                                                              or x.vars.index(w) != ps.index(v) + out):
                            continue        # not the parameter at the same place: proves nothing
                        elif rank == 0 and src == "pe" and (s >= .35 or cnt >= 3):
                            self.add(v, 2.5 - good / 10, nm, "pe", where)
                        elif rank == 1 and s >= .7 and len(m.toks) >= 20:
                            self.add(v, 3.9 - good / 10, nm, "inferred", "same code as " + where)

    def evidence(self, m, v):
        """The line that defines the variable, or the first line that uses it."""
        t = self.texts[m.file]
        ps = [v.decl] + v.uses
        p = ps[1] if v.kind == "param" and len(ps) > 1 else ps[0]
        a = t.rfind("\n", 0, p) + 1
        s = re.sub(r"\s+", " ", t[a:t.find("\n", p)]).strip()
        return s[:110]

    def vocabulary(self):
        """type -> most common variable name in the dev jar and in PE."""
        c = defaultdict(Counter)
        for m in self.dev:
            for v in m.vars:
                if not RAW.match(v.name):
                    c[simple(re.sub(r"<.*>", "", v.type))][v.name] += 3
        for l in open(params.TSV, encoding="utf-8"):
            p = l.rstrip("\n").split("\t")
            if len(p) == 5:
                for t, n in zip(params.args_of(p[2]), p[3].split(",")):
                    if t[0] == "L":
                        c[simple(t[1:-1])][n] += 1
        return {t: n.most_common(1)[0][0] for t, n in c.items() if t not in bodies.PRIMS and t not in ("String", "Object", "List", "Map", "Set", "File")
                and n.most_common(1)[0][1] >= 2}

    def sources(self):
        """what a value is read from (a method, field or class name) -> how the dev jar and PE name such a local"""
        c = defaultdict(Counter)
        for ms, w in ((self.dev, 3), (self.pe, 1)):
            for m in ms:
                t = m.toks
                for i in range(len(t) - 2):
                    if t[i][1] == "L" and t[i + 1][0] == "=":
                        n = t[i][2].name if w == 3 else t[i][2]
                        if not RAW.match(n) and (i == 0 or t[i - 1][0] != "."):
                            k = self.origin(t, i + 2)
                            if k:
                                c[k, t[i][0]][n.strip("_")] += w
        out = {}
        for k, n in c.items():
            nm, q = n.most_common(1)[0]
            if q >= 4 and q / sum(n.values()) >= .5 and k[0] in self.own:
                out[k] = nm
        return out

    @staticmethod
    def origin(t, i):
        """last name of a plain chain a.b.c(...) that starts at token i"""
        last, j = None, i
        while j < len(t):
            if t[j][1] == "n":
                last = t[j][0]
            elif t[j][1] != "L":
                break
            if j + 1 < len(t) and t[j + 1][0] == ".":
                j += 2
                continue
            break
        return last

    def siblings(self):
        """Names from methods of this source with nearly the same code."""
        idx = Index([("src", self.meths)])
        for m in self.meths:
            if len(m.toks) < 14 or all(self.cand[v] and min(self.cand[v])[0] < 4 for v in m.vars):
                continue
            own = [("src", x) for x in idx.name["src", simple(m.owner), m.name] if x is not m]
            for _, x in own + idx.like(m, 4):
                s, vt = votes(m, x)
                if s >= .55:
                    for v, (w, sh, cnt) in vt.items():
                        if self.cand[w] and min(self.cand[w])[0] < 4:
                            self.add(v, 4.1 - s / 10, min(self.cand[w])[1], "inferred", "same code as %s.%s" % (simple(x.owner), x.name))

    def rules(self):
        self.own = {m.name for m in self.meths} | {simple(m.owner) for m in self.meths} | {f for m in self.meths for f in m.names}
        self.own -= {"File", "ArrayList", "HashMap", "List", "Map", "String", "Integer", "get", "getInstance", "parseInt", "parseLong", "add", "size", "indexOf"}
        voc = self.vocabulary()
        voc.update(self.types)
        src = self.sources()
        for m in self.meths:
            t = m.toks
            for i in range(len(t) - 2):
                if t[i][1] == "L" and t[i + 1][0] == "=" and (i == 0 or t[i - 1][0] != "."):
                    k = self.origin(t, i + 2)
                    if (k, t[i][0]) in src:
                        self.add(t[i][2], 4.3 if t[i][3] == t[i][2].decl else 4.7, src[k, t[i][0]], "inferred", "dev/PE name for a value from " + k)
        self.siblings()
        pnames = defaultdict(dict)          # method key -> {parameter number: (name, where)}
        dp, pp = params.dev_params(), params.load()
        for k, ns in list(pp.items()) + list(dp.items()):
            pnames[k] = dict(enumerate(ns))
        # parameters of methods in this source that the stronger evidence already named
        for m in self.meths:
            for i, v in enumerate(x for x in m.vars if x.kind == "param"):
                if self.cand[v]:
                    pnames[self.key[m.id]].setdefault(i, min(self.cand[v])[1])
        fam = defaultdict(set)
        for m in self.meths:
            for s in m.supers:
                fam[self.key[m.id]].add(s)
                fam[s].add(self.key[m.id])
        for m in self.meths:
            text = self.texts[m.file]
            k = self.key[m.id]
            ps = [v for v in m.vars if v.kind == "param"]
            # the same parameter of a method it overrides or that overrides it
            if ps:
                todo, seen = [k], {k}
                usual = [Counter() for _ in ps]
                while todo:
                    for q in sorted(fam[todo.pop(0)] - seen):
                        seen.add(q)
                        todo.append(q)
                        qa, ka = params.args_of(q[2]), params.args_of(k[2])
                        if len(qa) == len(ps) == len(ka):
                            # a parameter of another type (generics) has another name: render(Arrow arrow), render(Painting painting)
                            for i, n in enumerate(dp.get(q) or pp.get(q) or ()):
                                if qa[i] == ka[i]:
                                    usual[i][n] += 5 if q in dp else 3
                            for i, v in enumerate(ps):
                                if i in pnames.get(q, ()) and qa[i] == ka[i]:
                                    self.add(v, 4, pnames[q][i], "inferred", "parameter of %s.%s" % (simple(q[0]), q[1]))
                for v, c in zip(ps, usual):
                    if c:
                        self.add(v, 3.3, c.most_common(1)[0][0], "inferred", "usual dev/PE name in the methods it overrides or that override it")
            at = {}
            for v in m.vars:
                for p in v.uses:
                    at[p] = v
            for v in m.vars:
                for p in [v.decl] + v.uses:
                    after = text[p + len(v.name):p + len(v.name) + 400]
                    before = text[max(0, p - 120):p]
                    a = re.search(r"(?:this|\w+)\.(\w+) = $", before)
                    if a and re.match(r"\s*;", after) and "this." in a.group():
                        self.add(v, 3.5 if v.kind == "param" and m.name == "<init>" else 4.25 if v.kind == "param" else 5.1, a.group(1), "inferred", "stored in field " + a.group(1))
                    if p == v.decl or re.search(r"[;{}]\s*$", before):
                        i = re.match(r" = (?:\([\w.<>\[\]]+\)\s*)*((?:[^;{]|\{[^}]*\})*?);", after)
                        if i:
                            self.initial(v, i.group(1).strip(), p == v.decl)
                if v.kind == "catch":
                    self.add(v, 4, "e", "inferred", "exception (dev style)")
                if v.kind == "each":
                    i = re.match(r" : ([^{]*?)\) \{", text[v.decl + len(v.name):v.decl + 300])
                    if i:
                        f = re.search(r"(\w+?)(?:\(\))?$", i.group(1))
                        if f:
                            n = f.group(1)
                            n = re.sub(r"^get(?=[A-Z])", "", n)
                            if n.endswith("ies"):
                                self.add(v, 4.6, lower(n[:-3] + "y"), "inferred", "element of " + f.group(1))
                            elif n.endswith("s") and not n.endswith("ss"):
                                self.add(v, 4.6, lower(n[:-1]), "inferred", "element of " + f.group(1))
                t = re.sub(r"<.*>", "", v.type)
                st = simple(t)
                if st in voc and "[" not in t:
                    self.add(v, 4 if st in self.types else 4.35, voc[st], "inferred", "usual name for a " + st if st in self.types else "dev/PE name for a " + st)
                elif re.match(r"java\.util\.\w*(List|Set|Collection)<([\w.]+)>$", v.type):
                    el = simple(re.search(r"<([\w.]+)>", v.type).group(1))
                    self.add(v, 5.2, lower(el) + "s" if not el.endswith("y") else lower(el)[:-1] + "ies", "inferred", "holds " + el)
                elif t == "java.lang.String":
                    self.add(v, 6, "s", "inferred", "weak: a String")
                elif bodies.rough(v.type) == "o" and "[" not in t:
                    self.add(v, 5.5, lower(st), "inferred", "type " + st)
            # whole arguments of calls
            arg = defaultdict(Counter)
            for start, callee, spans in m.calls:
                if callee[0] == "util/Mth":
                    continue
                for i, (a, b) in enumerate(spans):
                    v = at.get(a)
                    if v is not None and b == a + len(v.name) and i in pnames.get(callee, ()):
                        arg[v][pnames[callee][i], simple(callee[0]) + "." + callee[1]] += 1
            for v, c in arg.items():
                n = Counter()
                for (nm, w), q in c.items():
                    n[nm] += q
                nm, q = n.most_common(1)[0]
                if q / sum(n.values()) < .75:
                    continue
                w = next(w for (x, w), _ in c.most_common() if x == nm)
                self.add(v, 4.2 if v.kind == "param" else 4.6, nm, "inferred", "passed as %s of %s" % (nm, w))
            # loop counters
            for v in m.vars:
                if v.kind == "for" and bodies.rough(v.type) == "i":
                    for n in "ijklmn":
                        self.add(v, 5 + "ijklmn".index(n) / 100, n, "inferred", "loop counter")

    def initial(self, v, e, first):
        r = 4.75 if first else 4.95
        prim = bodies.rough(v.type) != "o"
        mth = re.search(r"(?:^|\.)(\w+)\((?:[^()]|\([^()]*\))*\)$", e)
        if re.fullmatch(r"(?:[\w.]+\.)?([a-z]\w*)", e) and "." in e:
            n = e.rsplit(".", 1)[1]
            self.add(v, r, n, "inferred", "read from " + e[-50:])
        elif mth and not e.startswith("new ") and re.fullmatch(r"[\w.()\[\], +\-*/%&<>|!?:\"]+", e):
            n = mth.group(1)
            g = re.match(r"(?:get|read|create|find|load|make|new)([A-Z]\w*)$", n)
            if g:
                self.add(v, r, lower(g.group(1)), "inferred", "result of " + n)
            elif re.match(r"(is|has|can|should)[A-Z]", n):
                self.add(v, r, n if n[:2] != "is" else lower(n[2:]), "inferred", "result of " + n)
            elif prim and n in ("size", "length", "indexOf", "lastIndexOf", "ordinal", "nanoTime", "currentTimeMillis", "readInt", "read"):
                self.add(v, r + .3, {"indexOf": "index", "lastIndexOf": "index", "nanoTime": "now", "currentTimeMillis": "now", "readInt": "value",
                                     "read": "read"}.get(n, n), "inferred", "result of " + n)
            elif re.match(r"(floor|sqrt|sin|cos|abs|atan2)$", n) and prim:
                pass
            elif n not in ("next", "get", "trim", "toString", "substring", "intValue", "floatValue", "nextInt", "nextFloat", "nextDouble", "split"):
                self.add(v, r + .6, n, "inferred", "weak: result of " + n)
        elif re.fullmatch(r"[\w.]+\.length", e):
            self.add(v, r, "length", "inferred", "length of an array")
        elif e in ("true", "false") and first:
            pass

    # ---- choosing

    def free(self, m, v, n):
        if n in m.names:
            return False
        return not any(n == o and s < v.e and v.decl < e for s, e, o in self.busy[m.file])

    def counter(self, m, v):
        """Loop counters that run over coordinates: from x0 -> x, from x - r -> xx (dev and PE style)."""
        i = re.match(r" = (\w+)( [-+] [^;]+)?;", self.texts[m.file][v.decl + len(v.name):v.decl + len(v.name) + 80])
        if not i:
            return
        at = {p: w for w in m.vars for p in w.uses}
        w = at.get(v.decl + len(v.name) + 3)
        n = self.name[w][0] if w in self.name else i.group(1)
        a = re.fullmatch(r"([xyz])(0|Min|Start|o)?|([xyz])t|([xyz])Tile", n)
        if a:
            c = next(g for g in (a.group(1), a.group(3), a.group(4)) if g)
            self.add(v, 4.55, c if a.group(2) and not i.group(2) else c + c, "inferred", "runs from " + n + (i.group(2) or ""))
            self.add(v, 4.56, c + c, "inferred", "runs from " + n + (i.group(2) or ""))

    def choose(self):
        order = []
        for m in self.meths:
            for v in m.vars:
                order.append((min(self.cand[v])[0] if self.cand[v] else 9, v.kind != "param", m.id, v.decl, m, v))
        order.sort(key=lambda x: x[:4])
        for _, _, _, _, m, v in order:
            got = None
            if v.kind == "for" and bodies.rough(v.type) == "i":
                self.counter(m, v)
            for rank, n, tag, note in sorted(self.cand[v]):
                if self.free(m, v, n):
                    got = (n, tag, note, rank)
                    break
            if not got and self.cand[v]:
                rank, n, tag, note = min(self.cand[v])
                i = 2
                while not self.free(m, v, n + str(i)):
                    i += 1
                got = (n + str(i), "inferred", note + "; second %s in scope" % n, rank)
            if not got:
                continue
            self.name[v] = got
            self.busy[m.file].append((v.decl, v.e, got[0]))

    def rows(self):
        for m in self.meths:
            for v in m.vars:
                n = self.name.get(v)
                yield (*self.key[m.id], "%d:%s" % (v.index, v.name), *(n[:3] if n else ("", "", ""))), m, v, n[3] if n else 99


def main():
    ds, dt = dev_source()
    _, dev = bodies.java_tree(ds, dt)
    _, argo = bodies.java_tree(*argo_source())
    pe = bodies.pe_functions()
    other, left, bads, old = {}, [], [], []
    os.makedirs(OUT, exist_ok=True)
    for side in ("client", "server"):
        texts, meths = bodies.java_tree(os.path.join(ROOT, "work", "raw", side), os.path.join(ROOT, "work", "raw", side + ".tsv"))
        hand, types, bad = read_hand(meths)
        bads.append(set(bad))
        nm = Namer(side, texts, meths, dev, pe, hand, types, other, argo)
        nm.gather()
        nm.rules()
        nm.choose()
        c, weak = Counter(), Counter()
        lines = ["# owner, method, descriptor, number:raw name, name, tag, note. Written by scripts/localnames.py"]
        for r, m, v, rank in nm.rows():
            lines.append("\t".join(r))
            c[r[5] or "NONE"] += 1
            if not r[4] or r[6].startswith("weak") or rank >= 4.5:
                left.append((side, m, v, r, rank))
        p = os.path.join(OUT, side + ".tsv")
        if "--check" in sys.argv:
            have = open(p, encoding="utf-8").read().splitlines() if os.path.exists(p) else []
            old += [side + " " + l for l in lines if l not in set(have)] + [side + " file only: " + l for l in have if l not in set(lines)]
        else:
            with open(p, "w", encoding="utf-8", newline="\n") as f:
                f.write("\n".join(lines) + "\n")
        for m in meths:
            if m.vars and all(v in nm.name for v in m.vars):
                other.setdefault(nm.key[m.id], (m, [nm.name[v][:3] for v in m.vars]))
        print(side, dict(c))
    if bads[0] & bads[1]:
        print("hand.txt entries that fit no variable:", *sorted(bads[0] & bads[1]), sep="\n  ")
    if "--check" in sys.argv:
        print("rows that differ from names/locals:", len(old), *old[:10], sep="\n  ")
        if old or bads[0] & bads[1]:
            sys.exit(1)
    if "--left" in sys.argv:
        with open(os.path.join(ROOT, "work", "locals_left.txt"), "w", encoding="utf-8") as f:
            for side, m, v, r, rank in left:
                f.write("\t".join([side, "%.2f" % rank, *r]) + "\n")
        print("weak or missing:", len(left), "(work/locals_left.txt)")


if __name__ == "__main__":
    main()
