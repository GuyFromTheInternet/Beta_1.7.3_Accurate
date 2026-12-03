"""Behaviour-based matcher between two jars (classes, methods, fields).

Matching evidence, strongest first:
  fixed   - identical non-obfuscated names (library packages, kept entry points, library overrides)
  exact   - identical normalised bytecode/fingerprint, unique on both sides
  hier    - override of an already-matched method in a matched hierarchy
  vote    - instruction alignment of matched methods: aligned references vote for their targets
  fuzzy   - similarity scoring (strings, shape, code shingles) with mutual-best and a margin
  manual  - matches/manual/<A>__<B>.txt
  anchor  - same registration id/name (packets, tiles, items, stats, ...; anchorlib.py)
Names are never used as evidence except for 'fixed'.
"""
import re, sys, json, os
from collections import defaultdict, Counter
from difflib import SequenceMatcher
from classfile import ACC_STATIC, ACC_INTERFACE, ACC_ABSTRACT, ACC_ENUM, ACC_SYNTHETIC

LIB_PREFIX = ("java/", "javax/", "sun/", "org/lwjgl/", "paulscode/", "com/jcraft/", "org/", "com/sun/")
DESC_CLS = re.compile(r"L([^;]+);")


def is_obf_name(n):
    return len(n) <= 2 and not n.startswith("<")


class Jar:
    def __init__(self, label, classes):
        self.label = label
        self.classes = classes
        self.methods = {}
        self.fields = {}
        self.subs = defaultdict(list)
        for c in classes.values():
            for m in c.methods:
                self.methods[(c.name, m.name, m.desc)] = m
            for f in c.fields:
                self.fields[(c.name, f.name, f.desc)] = f
            if c.super in classes:
                self.subs[c.super].append(c.name)
            for i in c.interfaces:
                if i in classes:
                    self.subs[i].append(c.name)
        self._rf, self._rm = {}, {}
        # library-package classes and same-named packaged classes are "fixed"
        self.lib = {n for n in classes if n.startswith(LIB_PREFIX)}

    def supers(self, cname):
        """All in-jar ancestors (classes and interfaces), nearest first."""
        out, todo, seen = [], [cname], set()
        while todo:
            n = todo.pop(0)
            c = self.classes.get(n)
            if not c:
                continue
            for s in ([c.super] if c.super else []) + c.interfaces:
                if s not in seen:
                    seen.add(s)
                    out.append(s)
                    todo.append(s)
        return out

    def resolve_field(self, owner, name, desc):
        k = (owner, name, desc)
        r = self._rf.get(k, 0)
        if r != 0:
            return r
        res = None
        n = owner
        while n in self.classes:
            if (n, name, desc) in self.fields:
                res = (n, name, desc)
                break
            c = self.classes[n]
            # interface constants
            for i in c.interfaces:
                if (i, name, desc) in self.fields:
                    res = (i, name, desc)
            if res:
                break
            n = c.super
        self._rf[k] = res
        return res

    def resolve_method(self, owner, name, desc):
        k = (owner, name, desc)
        r = self._rm.get(k, 0)
        if r != 0:
            return r
        res = None
        if (owner, name, desc) in self.methods:
            res = k
        else:
            for s in self.supers(owner):
                if (s, name, desc) in self.methods:
                    res = (s, name, desc)
                    break
        self._rm[k] = res
        return res

    def overridden(self, mk):
        """Methods (in-jar) that mk overrides/implements (same name+desc in an ancestor)."""
        cname, name, desc = mk
        if name.startswith("<"):
            return []
        m = self.methods[mk]
        if m.access & ACC_STATIC or m.access & 2:
            return []
        return [(s, name, desc) for s in self.supers(cname) if (s, name, desc) in self.methods
                and not self.methods[(s, name, desc)].access & (ACC_STATIC | 2)]


def mkey(k):
    return f"{k[0]}.{k[1]}{k[2]}"


def fkey(k):
    return f"{k[0]}.{k[1]}:{k[2]}"


def parse_mkey(s):
    c, rest = s.split(".", 1)
    i = rest.index("(")
    return (c, rest[:i], rest[i:])


def parse_fkey(s):
    c, rest = s.split(".", 1)
    n, d = rest.split(":", 1)
    return (c, n, d)


class Matcher:
    def __init__(self, A, B, manual=None, log=None):
        self.A, self.B = A, B
        self.c = {}      # A class -> B class
        self.cr = {}     # reverse
        self.m, self.mr = {}, {}
        self.f, self.fr = {}, {}
        self.why = {}    # ('c'|'m'|'f', akey) -> (reason, score)
        self.votes = {"c": defaultdict(Counter), "m": defaultdict(Counter), "f": defaultdict(Counter)}
        self.voted_pairs = set()
        self.log = log or (lambda *a: None)
        self.forbid = {"c": set(), "m": set(), "f": set()}
        self.manual = manual or []
        self._tok_cache = {}
        self.weak = set()   # (kind, akey) of weak matches: not trusted as evidence

    # ---------- helpers ----------
    def matchable_a(self, n):
        return n in self.A.classes and n not in self.A.lib

    def cid_a(self, n):
        """Canonical id of an A class (its own name if matched/external) or None."""
        if n not in self.A.classes or n in self.A.lib:
            return n
        return n if n in self.c and ("c", n) not in self.weak else None

    def cid_b(self, n):
        if n not in self.B.classes or n in self.B.lib:
            return n
        a = self.cr.get(n)
        return a if a is not None and ("c", a) not in self.weak else None

    def adesc(self, desc, side):
        cid = self.cid_a if side == "a" else self.cid_b
        return DESC_CLS.sub(lambda mo: "L" + (cid(mo.group(1)) or "?") + ";", desc)

    def add(self, kind, a, b, reason, score=1.0):
        fwd, rev = {"c": (self.c, self.cr), "m": (self.m, self.mr), "f": (self.f, self.fr)}[kind]
        if a in fwd or b in rev:
            return False
        if (a in self.forbid[kind]) or (("B", b) in self.forbid[kind]):
            return False
        fwd[a] = b
        rev[b] = a
        self.why[(kind, a)] = (reason, round(score, 3))
        if reason.endswith("-weak"):
            self.weak.add((kind, a))
        if kind == "c":
            self._tok_cache.clear()
        return True

    # ---------- tokens ----------
    def tokens(self, side, mk):
        key = (side, mk)
        t = self._tok_cache.get(key)
        if t is not None:
            return t
        J = self.A if side == "a" else self.B
        m = J.methods[mk]
        out = []
        for op, arg in (m.code or ()):
            out.append(self.tok(side, J, op, arg))
        self._tok_cache[key] = out
        return out

    def tok(self, side, J, op, arg):
        if arg is None:
            return op
        if isinstance(arg, tuple) and len(arg) == 3 and isinstance(arg[0], str) and op.startswith(("get", "put")):
            r = J.resolve_field(*arg)
            if r is None:
                return f"{op} {arg[0]}.{arg[1]}"
            if r[0] in J.lib:
                return f"{op} {r[0]}.{r[1]}"
            ak = r if side == "a" else self.fr.get(r)
            idk = fkey(ak) if ak is not None and ak in self.f and ("f", ak) not in self.weak else None
            return f"{op} {idk or '?' + self.adesc(r[2], side)}"
        if op.startswith("invoke"):
            r = J.resolve_method(*arg)
            if r is None or r[0] in J.lib:
                return f"{op} {arg[1]}{self.adesc(arg[2], side)}" if r is None else f"{op} {r[0]}.{r[1]}{r[2]}"
            ak = r if side == "a" else self.mr.get(r)
            idk = mkey(ak) if ak is not None and ak in self.m and ("m", ak) not in self.weak else None
            return f"{op} {idk or '?' + self.adesc(r[2], side)}"
        if op in ("new", "checkcast", "instanceof", "anewarray"):
            return f"{op} {self.atype(arg, side)}"
        if op == "multianewarray":
            return f"{op} {self.atype(arg[0], side)} {arg[1]}"
        if op.startswith("ldc"):
            if arg[0] == "c":
                return f"ldc c:{self.atype(arg[1], side)}"
            return f"ldc {arg[0]}:{arg[1]!r}"
        return f"{op} {arg}"

    def atype(self, t, side):
        if t.startswith("["):
            return self.adesc(t, side)
        cid = self.cid_a if side == "a" else self.cid_b
        return cid(t) or "?"

    @staticmethod
    def shape_tok(op, arg):
        """Reference-free token used for alignment."""
        if arg is None:
            return op
        if isinstance(arg, tuple) and len(arg) == 3 and isinstance(arg[0], str):
            d = arg[2]
            return op + " " + DESC_CLS.sub("L;", d)
        if op in ("new", "checkcast", "instanceof", "anewarray"):
            return op if not arg.startswith("java/") else op + " " + arg
        if op.startswith("ldc"):
            return f"ldc {arg[0]}:{arg[1]!r}" if arg[0] != "c" else "ldc c"
        if op == "multianewarray":
            return op
        return f"{op} {arg}"

    # ---------- phase: fixed ----------
    def fixed(self):
        for n in self.A.classes:
            if n in self.B.classes and "/" in n:
                self.add("c", n, n, "fixed")
        for a, b in list(self.c.items()):
            self.members_by_name(a, b, lib=(a in self.A.lib))

    def members_by_name(self, a, b, lib=False):
        ca, cb = self.A.classes[a], self.B.classes[b]
        for kind, la, lb in (("m", ca.methods, cb.methods), ("f", ca.fields, cb.fields)):
            ga, gb = defaultdict(list), defaultdict(list)
            for x in la:
                if lib or not is_obf_name(x.name):
                    ga[(x.name, self.adesc(x.desc, "a"))].append(x)
            for x in lb:
                if lib or not is_obf_name(x.name):
                    gb[(x.name, self.adesc(x.desc, "b"))].append(x)
            for k, xs in ga.items():
                ys = gb.get(k)
                if ys and len(xs) == 1 and len(ys) == 1:
                    self.add(kind, (a, xs[0].name, xs[0].desc), (b, ys[0].name, ys[0].desc), "fixed")

    # ---------- manual ----------
    def apply_manual(self):
        for line in self.manual:
            parts = line.split()
            if not parts:
                continue
            why = "manual"
            if parts[0] == "anchor":        # from anchorlib.anchor_lines
                why, parts = "anchor", parts[1:]
            k = parts[0]
            if k == "c":
                self.add("c", parts[1], parts[2], why)
            elif k == "m":
                self.add("m", parse_mkey(parts[1]), parse_mkey(parts[2]), why)
            elif k == "f":
                self.add("f", parse_fkey(parts[1]), parse_fkey(parts[2]), why)
            elif k == "!c":
                self.forbid["c"].add(parts[1])
                if len(parts) > 2:
                    self.forbid["c"].add(("B", parts[2]))
            elif k == "!m":
                self.forbid["m"].add(parse_mkey(parts[1]))
            elif k == "!f":
                self.forbid["f"].add(parse_fkey(parts[1]))

    # ---------- class fingerprints ----------
    def class_fp(self, side, n):
        J = self.A if side == "a" else self.B
        c = J.classes[n]
        sup = self.atype(c.super, side) if c.super else "-"
        itf = sorted(self.atype(i, side) for i in c.interfaces)
        fl = sorted(("s" if f.static else "") + self.adesc(f.desc, side) + repr(f.const) for f in c.fields)
        ml = sorted(("s" if m.static else "") + self.adesc(m.desc, side) + "|" + str(hash(tuple(self.tokens(side, (n, m.name, m.desc)))))
                    for m in c.methods)
        impl = ()
        if not c.fields and all(m.name.startswith("<") and len(m.code or ()) <= 8 for m in c.methods):
            # marker types (empty interfaces, trivial subclasses) are identified only by their subclasses
            impl = tuple(sorted(self.atype(x, side) for x in J.subs.get(n, ())))
            if not impl or "?" in impl:
                return ("marker-unresolved", side, n)
        return hash((c.access & (ACC_INTERFACE | ACC_ABSTRACT | ACC_ENUM), sup, tuple(itf), tuple(fl), tuple(ml), impl))

    def exact_classes(self):
        ua = [n for n in self.A.classes if n not in self.c and n not in self.A.lib and n not in self.forbid["c"]]
        ub = [n for n in self.B.classes if n not in self.cr and n not in self.B.lib]
        fa, fb = defaultdict(list), defaultdict(list)
        for n in ua:
            fa[self.class_fp("a", n)].append(n)
        for n in ub:
            fb[self.class_fp("b", n)].append(n)
        k = 0
        for h, la in fa.items():
            lb = fb.get(h)
            if lb and len(la) == 1 and len(lb) == 1:
                k += self.add("c", la[0], lb[0], "exact")
        return k

    # ---------- member matching within matched classes ----------
    def match_members(self, a, b):
        ca, cb = self.A.classes[a], self.B.classes[b]
        n = 0
        self.members_by_name(a, b)
        ua = [m for m in ca.methods if (a, m.name, m.desc) not in self.m]
        ub = [m for m in cb.methods if (b, m.name, m.desc) not in self.mr]
        if ua and ub:
            # <init>/<clinit>
            for m in list(ua):
                if m.name.startswith("<"):
                    cands = [o for o in ub if o.name == m.name and self.adesc(o.desc, "b") == self.adesc(m.desc, "a")]
                    if len(cands) == 1:
                        n += self.add("m", (a, m.name, m.desc), (b, cands[0].name, cands[0].desc), "exact")
            # overrides of matched methods
            for m in ca.methods:
                ka = (a, m.name, m.desc)
                if ka in self.m:
                    continue
                for sa in self.A.overridden(ka):
                    sb = self.m.get(sa)
                    if sb:
                        kb = (b, sb[1], sb[2])
                        if kb in self.B.methods and kb not in self.mr:
                            weak = ("m", sa) in self.weak
                            n += self.add("m", ka, kb, "hier-weak" if weak else "hier")
                        break
            ua = [m for m in ca.methods if (a, m.name, m.desc) not in self.m]
            ub = [m for m in cb.methods if (b, m.name, m.desc) not in self.mr]
            # exact token sequences + desc, unique
            def sig(side, cn, m):
                return (m.access & ACC_STATIC, m.name.startswith("<"), self.adesc(m.desc, side), tuple(self.tokens(side, (cn, m.name, m.desc))))
            ga, gb = defaultdict(list), defaultdict(list)
            for m in ua:
                ga[sig("a", a, m)].append(m)
            for m in ub:
                gb[sig("b", b, m)].append(m)
            for s, la in ga.items():
                lb = gb.get(s)
                if lb and len(la) == 1 and len(lb) == 1:
                    n += self.add("m", (a, la[0].name, la[0].desc), (b, lb[0].name, lb[0].desc), "exact")
        return n

    def hier_up(self):
        """If a.m <-> b.n and a.m overrides S_A.x (S_A matched to S_B) then S_A.x <-> S_B.n."""
        n = 0
        for ka, kb in list(self.m.items()):
            if ka[1].startswith("<"):
                continue
            for sa in self.A.overridden(ka):
                sb_cls = self.c.get(sa[0])
                if not sb_cls or sa in self.m:
                    continue
                kb2 = (sb_cls, kb[1], kb[2])
                if kb2 in self.B.methods and kb2 not in self.mr and self.compatible("m", sa, kb2):
                    weak = ("m", ka) in self.weak
                    n += self.add("m", sa, kb2, "hier-weak" if weak else "hier")
        return n

    def fuzzy_members(self, a, b, thresh=0.55):
        ca, cb = self.A.classes[a], self.B.classes[b]
        n = 0
        ua = [m for m in ca.methods if (a, m.name, m.desc) not in self.m and (a, m.name, m.desc) not in self.forbid["m"]]
        ub = [m for m in cb.methods if (b, m.name, m.desc) not in self.mr]
        if ua and ub:
            scores = {}
            for m in ua:
                ta = self.tokens("a", (a, m.name, m.desc))
                da = self.adesc(m.desc, "a")
                for o in ub:
                    if (m.access & ACC_STATIC) != (o.access & ACC_STATIC):
                        continue
                    if m.name.startswith("<") != o.name.startswith("<"):
                        continue
                    if m.name.startswith("<") and m.name != o.name:
                        continue
                    db = self.adesc(o.desc, "b")
                    ds = desc_sim(da, db)
                    if ds <= 0:
                        continue
                    tb = self.tokens("b", (b, o.name, o.desc))
                    cs = seq_sim(ta, tb)
                    s = 0.75 * cs + 0.25 * ds
                    if cs < 0.3:
                        continue
                    scores[(m, o)] = s
            n += accept_mutual(scores, thresh, 0.08, lambda m, o, s: self.add("m", (a, m.name, m.desc), (b, o.name, o.desc), "fuzzy", s))
        # fields: unique abstract type among unmatched (same static-ness)
        fa = [f for f in ca.fields if (a, f.name, f.desc) not in self.f and (a, f.name, f.desc) not in self.forbid["f"]]
        fb = [f for f in cb.fields if (b, f.name, f.desc) not in self.fr]
        if fa and fb:
            ga, gb = defaultdict(list), defaultdict(list)
            for f in fa:
                ga[(f.static, self.adesc(f.desc, "a"))].append(f)
            for f in fb:
                gb[(f.static, self.adesc(f.desc, "b"))].append(f)
            for s, la in ga.items():
                lb = gb.get(s)
                if lb and len(la) == 1 and len(lb) == 1 and "?" not in s[1]:
                    n += self.add("f", (a, la[0].name, la[0].desc), (b, lb[0].name, lb[0].desc), "type-unique", 0.6)
        return n

    # ---------- alignment voting ----------
    def vote_pair(self, ka, kb):
        if (ka, kb) in self.voted_pairs:
            return
        self.voted_pairs.add((ka, kb))
        ma, mb = self.A.methods[ka], self.B.methods[kb]
        if not ma.code or not mb.code:
            return
        sa = [self.shape_tok(op, arg) for op, arg in ma.code]
        sb = [self.shape_tok(op, arg) for op, arg in mb.code]
        if sa == sb:
            pairs = [(i, i) for i in range(len(sa))]
            w = 1.0
        else:
            sm = SequenceMatcher(None, sa, sb, autojunk=False)
            if sm.quick_ratio() < 0.5:
                return
            blocks = sm.get_matching_blocks()
            pairs = [(x + k, y + k) for x, y, size in blocks for k in range(size)]
            r = 2.0 * len(pairs) / (len(sa) + len(sb))
            if r < 0.5:
                return
            w = r
        A, B = self.A, self.B
        for i, j in pairs:
            op, arg = ma.code[i]
            opb, argb = mb.code[j]
            if arg is None or argb is None:
                continue
            if isinstance(arg, tuple) and len(arg) == 3 and isinstance(arg[0], str):
                if op.startswith(("get", "put")):
                    ra, rb = A.resolve_field(*arg), B.resolve_field(*argb)
                    if ra and rb and ra[0] not in A.lib and rb[0] not in B.lib:
                        self.votes["f"][ra][rb] += w
                        self.votes["c"][ra[0]][rb[0]] += w * 0.5
                    self.vote_desc(arg[2], argb[2], w * 0.5)
                else:
                    ra, rb = A.resolve_method(*arg), B.resolve_method(*argb)
                    if ra and rb and ra[0] not in A.lib and rb[0] not in B.lib:
                        self.votes["m"][ra][rb] += w
                        self.votes["c"][ra[0]][rb[0]] += w * 0.5
                    if arg[0] in A.classes and argb[0] in B.classes:
                        self.votes["c"][arg[0]][argb[0]] += w * 0.5
                    self.vote_desc(arg[2], argb[2], w * 0.5)
            elif op in ("new", "checkcast", "instanceof", "anewarray") and isinstance(arg, str):
                self.vote_desc("L" + arg + ";" if not arg.startswith("[") else arg,
                               "L" + argb + ";" if not argb.startswith("[") else argb, w)
            elif op.startswith("ldc") and arg[0] == "c" and argb[0] == "c":
                self.vote_desc("L" + arg[1] + ";", "L" + argb[1] + ";", w)
        # descriptors of the pair itself
        self.vote_desc(ka[2], kb[2], 1.0)

    def vote_desc(self, da, db, w):
        la, lb = DESC_CLS.findall(da), DESC_CLS.findall(db)
        if len(la) != len(lb):
            return
        for x, y in zip(la, lb):
            if x in self.A.classes and y in self.B.classes and x not in self.A.lib and y not in self.B.lib:
                self.votes["c"][x][y] += w

    def vote_fields_by_desc(self):
        """Field types vote for classes."""
        for ka, kb in list(self.f.items()):
            self.vote_desc(ka[2], kb[2], 1.0)

    def accept_votes(self):
        n = 0
        for kind in ("c", "m", "f"):
            fwd, rev = {"c": (self.c, self.cr), "m": (self.m, self.mr), "f": (self.f, self.fr)}[kind]
            V = self.votes[kind]
            # reverse view
            R = defaultdict(Counter)
            for a, cnt in V.items():
                for b, v in cnt.items():
                    R[b][a] += v
            for a, cnt in V.items():
                if a in fwd:
                    continue
                cand = [(v, b) for b, v in cnt.items() if b not in rev]
                if not cand:
                    continue
                cand.sort(reverse=True)
                v1, b = cand[0]
                v2 = cand[1][0] if len(cand) > 1 else 0.0
                tot = sum(cnt.values())
                rv = sorted(((v, x) for x, v in R[b].items() if x not in fwd), reverse=True)
                if not rv or rv[0][1] != a:
                    continue
                r2 = rv[1][0] if len(rv) > 1 else 0.0
                if v1 < 0.9 or v1 < 0.55 * tot:
                    continue
                strong = v1 >= 3 * v2 and v1 >= 3 * r2 and v1 >= 0.6 * tot
                relaxed = v1 >= 2 and v1 >= 1.5 * v2 and v1 >= 1.5 * r2
                if not (strong or relaxed):
                    continue
                if not self.compatible(kind, a, b):
                    continue
                reason = "vote"
                if kind == "m":
                    ta, tb = self.tokens("a", a), self.tokens("b", b)
                    opa = [t.split(" ")[0] for t in ta]
                    if (ta or tb) and seq_sim(opa, [t.split(" ")[0] for t in tb]) < 0.45:
                        reason = "vote-weak"
                        # prefer an unmatched method of the same class whose body is (nearly) identical
                        best = None
                        for o in self.B.classes[b[0]].methods:
                            kb = (b[0], o.name, o.desc)
                            if kb in self.mr or kb == b or (o.access & ACC_STATIC) != (self.A.methods[a].access & ACC_STATIC):
                                continue
                            if desc_sim(self.adesc(a[2], "a"), self.adesc(o.desc, "b")) < 0.9:
                                continue
                            sim = seq_sim(ta, self.tokens("b", kb))
                            if sim >= 0.9 and (best is None or sim > best[0]):
                                best = (sim, kb)
                        if best is not None:
                            n += self.add(kind, a, best[1], "exact" if best[0] == 1.0 else "fuzzy", best[0])
                            continue
                n += self.add(kind, a, b, reason, min(1.0, v1 / (v1 + v2 + r2 + 1e-9)))
        return n

    def compatible(self, kind, a, b):
        if kind == "c":
            ca, cb = self.A.classes[a], self.B.classes[b]
            if (ca.access & ACC_INTERFACE) != (cb.access & ACC_INTERFACE):
                return False
            sa, sb = ca.super, cb.super
            ia, ib = self.cid_a(sa) if sa else "-", self.cid_b(sb) if sb else "-"
            if ia and ib and ia != ib:
                return False
            if sa in self.c and self.c[sa] != sb:
                return False
            if sb in self.cr and self.cr[sb] != sa:
                return False
            ia_ids = {self.cid_a(i) for i in ca.interfaces} - {None}
            ib_ids = {self.cid_b(i) for i in cb.interfaces} - {None}
            if ia_ids != ib_ids:
                return False
            return True
        if kind == "m":
            ma, mb = self.A.methods[a], self.B.methods[b]
            if (ma.access & ACC_STATIC) != (mb.access & ACC_STATIC):
                return False
            if a[1].startswith("<") or b[1].startswith("<"):
                return a[1] == b[1] and self.c.get(a[0]) == b[0]
            if a[0] in self.c and self.c[a[0]] != b[0]:
                return False
            if b[0] in self.cr and self.cr[b[0]] != a[0]:
                return False
            return desc_sim(self.adesc(a[2], "a"), self.adesc(b[2], "b")) >= 0.9
        if kind == "f":
            fa, fb = self.A.fields[a], self.B.fields[b]
            if fa.static != fb.static:
                return False
            if a[0] in self.c and self.c[a[0]] != b[0]:
                return False
            if b[0] in self.cr and self.cr[b[0]] != a[0]:
                return False
            da, db = self.adesc(a[2], "a"), self.adesc(b[2], "b")
            return type_compat(da, db)
        return True

    # ---------- fuzzy classes ----------
    def class_features(self, side, n):
        J = self.A if side == "a" else self.B
        c = J.classes[n]
        strs, sh, shape = set(), set(), Counter()
        for f in c.fields:
            shape["F" + ("s" if f.static else "") + self.adesc(f.desc, side)] += 1
            if f.const and f.const[0] == "s":
                strs.add(f.const[1])
        for m in c.methods:
            shape["M" + ("s" if m.static else "") + ("<" if m.name.startswith("<") else "") + self.adesc(m.desc, side)] += 1
            toks = self.tokens(side, (n, m.name, m.desc))
            for op, arg in (m.code or ()):
                if op.startswith("ldc") and arg[0] == "s":
                    strs.add(arg[1])
            for i in range(len(toks) - 2):
                sh.add((toks[i], toks[i + 1], toks[i + 2]))
            if len(toks) < 3:
                sh.add(tuple(toks))
        return strs, sh, shape

    def fuzzy_classes(self, thresh=0.5, margin=0.1):
        ua = [n for n in self.A.classes if n not in self.c and n not in self.A.lib and n not in self.forbid["c"]]
        ub = [n for n in self.B.classes if n not in self.cr and n not in self.B.lib]
        if not ua or not ub:
            return 0
        fa = {n: self.class_features("a", n) for n in ua}
        fb = {n: self.class_features("b", n) for n in ub}
        scores = {}
        for a in ua:
            sa, sha, spa = fa[a]
            for b in ub:
                if not self.compatible("c", a, b):
                    continue
                sb, shb, spb = fb[b]
                js = jacc(sa, sb) if (sa or sb) else None
                jc = jacc(sha, shb)
                jp = mjacc(spa, spb)
                if js is None:
                    s = 0.65 * jc + 0.35 * jp
                else:
                    s = 0.35 * js + 0.45 * jc + 0.2 * jp
                if s >= thresh * 0.8:
                    scores[(a, b)] = s
        return accept_mutual(scores, thresh, margin, lambda a, b, s: self.add("c", a, b, "fuzzy", s))

    # ---------- driver ----------
    def run(self, fuzzy=True):
        self.apply_manual()
        self.fixed()
        rnd = 0
        stage = 0
        while True:
            rnd += 1
            self._tok_cache.clear()
            before = (len(self.c), len(self.m), len(self.f))
            self.exact_classes()
            for a, b in list(self.c.items()):
                self.match_members(a, b)
            for ka, kb in list(self.m.items()):
                self.vote_pair(ka, kb)
            self.vote_fields_by_desc()
            self.accept_votes()
            self.hier_up()
            after = (len(self.c), len(self.m), len(self.f))
            self.log(f"  round {rnd} stage {stage}: classes {after[0]} methods {after[1]} fields {after[2]}")
            if after != before:
                stage = 0
                continue
            if not fuzzy:
                break
            # escalate
            stage += 1
            if stage == 1:
                k = sum(self.fuzzy_members(a, b) for a, b in list(self.c.items()))
            elif stage == 2:
                k = self.fuzzy_classes(0.55, 0.12)
            elif stage == 3:
                k = self.fuzzy_classes(0.4, 0.12) + sum(self.fuzzy_members(a, b, 0.45) for a, b in list(self.c.items()))
            elif stage == 4:
                k = self.fuzzy_sig_members()
            elif stage == 5:
                k = self.sandwich_members()
            else:
                break
            if k == 0 and stage < 5:
                continue
            if k == 0:
                break
        self.mark_weak()
        self.validate_hier()
        self.validate_null_statics()
        self.validate_field_types()
        self.validate_interfaces()
        return self

    def validate_interfaces(self):
        """Matched interfaces must share an implementor: if implementors on both sides are matched elsewhere but
        never to each other, the interfaces only look alike (e.g. two methods taking one object each)."""
        def impls(J, i):
            return [c.name for c in J.classes.values() if i in c.interfaces]
        for a, b in list(self.c.items()):
            if not self.A.classes[a].access & 0x200 or a in self.A.lib:
                continue
            ia, ib = impls(self.A, a), impls(self.B, b)
            agree = sum(1 for x in ia if self.c.get(x) in ib)
            disagree = sum(1 for x in ia if x in self.c and self.c[x] not in ib) +                 sum(1 for y in ib if y in self.cr and self.cr[y] not in ia)
            # method descriptors whose classes are all matched must correspond
            da = {self.map_desc(m.desc) for m in self.A.classes[a].methods if not m.name.startswith("<")}
            for mb in self.B.classes[b].methods:
                if mb.name.startswith("<"):
                    continue
                known = all((n not in self.B.classes or n in self.B.lib or n in self.cr) for n in DESC_CLS.findall(mb.desc))
                if known and any(n in self.B.classes and n not in self.B.lib for n in DESC_CLS.findall(mb.desc)):
                    if mb.desc in da:
                        agree += 1
                    else:
                        disagree += 1
            if agree == 0 and disagree > 0:
                r, sc = self.why.get(("c", a), ("?", 0))
                if not r.endswith("-xhier"):
                    self.why[("c", a)] = (r + "-xhier", sc)

    def map_desc(self, d):
        """A descriptor with A's game classes replaced by their B matches; None if one is unmatched."""
        bad = []

        def rep(mo):
            n = mo.group(1)
            if n in self.A.classes and n not in self.A.lib:
                m = self.c.get(n)
                if m is None:
                    bad.append(n)
                    return mo.group(0)
                return "L" + m + ";"
            return mo.group(0)
        out = DESC_CLS.sub(rep, d)
        return None if bad else out

    def sandwich_members(self):
        """Declaration order: an unmatched member that is the only one of its (mapped) type between two matched
        neighbours, facing exactly one such unmatched member between the neighbours' matches, is the same member."""
        n = 0
        for a, b in list(self.c.items()):
            ca, cb = self.A.classes[a], self.B.classes[b]
            for kind in ("f", "m"):
                if kind == "f":
                    la = [(a, f.name, f.desc) for f in ca.fields]
                    lb = [(b, f.name, f.desc) for f in cb.fields]
                    fwd, rev = self.f, self.fr
                else:
                    la = [(a, m.name, m.desc) for m in ca.methods if not m.name.startswith("<") and not m.access & 0x1040]
                    lb = [(b, m.name, m.desc) for m in cb.methods if not m.name.startswith("<") and not m.access & 0x1040]
                    fwd, rev = self.m, self.mr
                pos_b = {k: i for i, k in enumerate(lb)}
                for i, ka in enumerate(la):
                    if ka in fwd or ka in self.forbid[kind]:
                        continue
                    md = self.map_desc(ka[2])
                    if md is None:
                        continue
                    p = next((j for j in range(i - 1, -1, -1) if la[j] in fwd and fwd[la[j]] in pos_b), None)
                    q = next((j for j in range(i + 1, len(la)) if la[j] in fwd and fwd[la[j]] in pos_b), None)
                    if p is None and q is None:
                        continue
                    pb = pos_b[fwd[la[p]]] if p is not None else -1
                    qb = pos_b[fwd[la[q]]] if q is not None else len(lb)
                    if pb >= qb:
                        continue
                    lo, hi = (p if p is not None else -1), (q if q is not None else len(la))
                    same_a = [x for x in la[lo + 1:hi] if x not in fwd and self.map_desc(x[2]) == md]
                    same_b = [y for y in lb[pb + 1:qb] if y not in rev and y[2] == md]
                    if len(same_a) == 1 and len(same_b) == 1:
                        if kind == "m":
                            oa = [op for op, _ in (self.A.methods[ka].code or ())]
                            ob = [op for op, _ in (self.B.methods[same_b[0]].code or ())]
                            if seq_sim(oa, ob) < 0.5:
                                continue
                        if self.add(kind, ka, same_b[0], "sandwich", 0.5):
                            n += 1
        return n

    def validate_field_types(self):
        """A field whose type changes (other than between matched game classes) is a different field."""
        def split(d):
            dims = len(d) - len(d.lstrip("["))
            return dims, d[dims:]
        for ka, kb in list(self.f.items()):
            (na, ta), (nb, tb) = split(ka[2]), split(kb[2])
            ok = na == nb
            if ok:
                ga = ta.startswith("L") and ta[1:-1] in self.A.classes and ta[1:-1] not in self.A.lib
                gb = tb.startswith("L") and tb[1:-1] in self.B.classes and tb[1:-1] not in self.B.lib
                if ga and gb:
                    m = self.c.get(ta[1:-1])
                    ok = m is None or m == tb[1:-1]
                elif ga or gb:
                    ok = False
                else:
                    ok = ta == tb
            if not ok:
                r, sc = self.why.get(("f", ka), ("?", 0))
                if not r.endswith(("-xhier", "-xnull", "-xtype")):
                    self.why[("f", ka)] = (r + "-xtype", sc)

    @staticmethod
    def null_statics(J):
        """Static fields of in-jar classes whose only <clinit> assignment is null (id placeholders like unused_26)."""
        out = set()
        for c in J.classes.values():
            for m in c.methods:
                if m.name != "<clinit>" and m.code:
                    for op, a in m.code:
                        if op == "putstatic":
                            out.add(("!",) + tuple(a))  # also written elsewhere: lazily initialised, not a slot
            if c.name in J.lib:
                continue
            for m in c.methods:
                if m.name != "<clinit>" or not m.code:
                    continue
                code = [x for x in m.code if x[0] not in ("label", "line")]
                for i, (op, a) in enumerate(code):
                    if op == "putstatic" and a[0] == c.name:
                        k = (a[0], a[1], a[2])
                        if i > 0 and code[i - 1][0] == "aconst_null":
                            out.add(k)
                        else:
                            out.add(("!",) + k)
        return {k for k in out if k[0] != "!" and ("!",) + k not in out}

    def validate_null_statics(self):
        """A static field set to null (an unused id slot) is a different source field from one holding an object."""
        na, nb = self.null_statics(self.A), self.null_statics(self.B)
        for ka, kb in list(self.f.items()):
            if (ka in na) != (kb in nb):
                r, sc = self.why.get(("f", ka), ("?", 0))
                if not r.endswith(("-xhier", "-xnull")):
                    self.why[("f", ka)] = (r + "-xnull", sc)

    def fuzzy_sig_members(self, thresh=0.45, margin=0.25):
        """Methods whose descriptor changed (e.g. a parameter was added): body similarity only."""
        n = 0
        for a, b in list(self.c.items()):
            ua = [m for m in self.A.classes[a].methods if (a, m.name, m.desc) not in self.m and (a, m.name, m.desc) not in self.forbid["m"]]
            ub = [m for m in self.B.classes[b].methods if (b, m.name, m.desc) not in self.mr]
            if not ua or not ub:
                continue
            scores = {}
            for m in ua:
                ta = self.tokens("a", (a, m.name, m.desc))
                if len(ta) < 6:
                    continue
                for o in ub:
                    if (m.access & ACC_STATIC) != (o.access & ACC_STATIC) or m.name.startswith("<") != o.name.startswith("<"):
                        continue
                    if m.name.startswith("<") and m.name != o.name:
                        continue
                    tb = self.tokens("b", (b, o.name, o.desc))
                    if len(tb) < 6:
                        continue
                    # override structure must agree: both override matched bases, or neither overrides
                    oa = self.A.overridden((a, m.name, m.desc))
                    ob = self.B.overridden((b, o.name, o.desc))
                    if bool(oa) != bool(ob) or (oa and self.m.get(oa[0]) != ob[0]):
                        continue
                    sc = seq_sim(ta, tb)
                    if sc >= thresh * 0.8:
                        scores[(m, o)] = sc
            n += accept_mutual(scores, thresh, margin, lambda m, o, sc: self.add("m", (a, m.name, m.desc), (b, o.name, o.desc), "fuzzy-sig", sc))
        return n

    def validate_hier(self):
        """A method match is only trusted if the methods it overrides are matched to each other."""
        changed = True
        while changed:
            changed = False
            for ka, kb in self.m.items():
                if ("m", ka) in self.weak or ka[1].startswith("<"):
                    continue
                ba, bb = self.A.overridden(ka), self.B.overridden(kb)
                if not ba or not bb:
                    continue
                sa, sb = ba[0], bb[0]
                if self.m.get(sa) != sb or ("m", sa) in self.weak:
                    r, sc = self.why[("m", ka)]
                    # overrides a different base than before: the source name cannot be the same
                    self.why[("m", ka)] = (r.replace("-weak", "") + "-xhier" if self.m.get(sa) not in (None, sb) else r + "-weak", sc)
                    self.weak.add(("m", ka))
                    changed = True

        # one side overrides P, the other overrides nothing although P's counterpart is above it: not the same method
        for ka, kb in self.m.items():
            if ka[1].startswith("<"):
                continue
            ba, bb = self.A.overridden(ka), self.B.overridden(kb)
            if bool(ba) == bool(bb):
                continue
            if ba:
                other, J, cls = self.m.get(ba[0]), self.B, kb[0]
            else:
                other, J, cls = self.mr.get(bb[0]), self.A, ka[0]
            base = ("m", ba[0] if ba else other)
            if other is None or base in self.weak or other[0] not in J.supers(cls):
                continue
            r, sc = self.why[("m", ka)]
            if r.split("-")[0] not in ("manual", "anchor") and not r.endswith("-xhier"):
                self.why[("m", ka)] = (r.replace("-weak", "") + "-xhier", sc)
                self.weak.add(("m", ka))

    def mark_weak(self, ratio=0.6):
        """Downgrade vote/fuzzy matches whose final evidence has a close rival."""
        for kind in ("c", "m", "f"):
            fwd = {"c": self.c, "m": self.m, "f": self.f}[kind]
            V = self.votes[kind]
            R = defaultdict(Counter)
            for a, cnt in V.items():
                for b, v in cnt.items():
                    R[b][a] += v
            for a, b in fwd.items():
                reason, sc = self.why[(kind, a)]
                if reason not in ("vote", "fuzzy", "type-unique"):
                    continue
                if reason.endswith("-weak"):
                    continue
                v = V.get(a, {}).get(b, 0.0)
                if v <= 0:
                    continue
                rival = max([x for y, x in V.get(a, {}).items() if y != b] + [x for y, x in R[b].items() if y != a] + [0.0])
                if rival >= ratio * v:
                    self.why[(kind, a)] = (reason + "-weak", round(v / (v + rival), 3))
                    self.weak.add((kind, a))

    # ---------- output ----------
    def result(self):
        def ent(kind, a, b, kf):
            r, s = self.why[(kind, a)]
            return [kf(a), kf(b), r, s]
        out = {
            "A": self.A.label, "B": self.B.label,
            "classes": [ent("c", a, b, str) for a, b in sorted(self.c.items())],
            "methods": [ent("m", a, b, mkey) for a, b in sorted(self.m.items())],
            "fields": [ent("f", a, b, fkey) for a, b in sorted(self.f.items())],
        }
        out["unmatched"] = {
            "A_classes": sorted(n for n in self.A.classes if n not in self.c),
            "B_classes": sorted(n for n in self.B.classes if n not in self.cr),
            "A_methods": sorted(mkey(k) for k in self.A.methods if k not in self.m),
            "B_methods": sorted(mkey(k) for k in self.B.methods if k not in self.mr),
            "A_fields": sorted(fkey(k) for k in self.A.fields if k not in self.f),
            "B_fields": sorted(fkey(k) for k in self.B.fields if k not in self.fr),
        }
        return out


# ---------- scoring utils ----------
def jacc(a, b):
    if not a and not b:
        return 1.0
    i = len(a & b)
    return i / (len(a) + len(b) - i)


def mjacc(a, b):
    if not a and not b:
        return 1.0
    i = sum((a & b).values())
    u = sum((a | b).values())
    return i / u


def seq_sim(ta, tb):
    if ta == tb:
        return 1.0
    if not ta or not tb:
        return 0.0
    sm = SequenceMatcher(None, ta, tb, autojunk=False)
    if sm.real_quick_ratio() < 0.3:
        return sm.real_quick_ratio() * 0.5
    if sm.quick_ratio() < 0.3:
        return sm.quick_ratio() * 0.5
    return sm.ratio()


def split_args(d):
    args, i = [], 1
    while d[i] != ")":
        j = i
        while d[j] == "[":
            j += 1
        if d[j] == "L":
            j = d.index(";", j)
        args.append(d[i:j + 1])
        i = j + 1
    return args, d[i + 1:]


def type_compat(x, y):
    if x == y:
        return True
    if ("?" in x or "?" in y) and x.count("[") == y.count("["):
        xs, ys = x.lstrip("["), y.lstrip("[")
        if xs[0] == "L" and ys[0] == "L":
            return xs == "L?;" or ys == "L?;"
    return False


def desc_sim(da, db):
    """1.0 identical, 0.5..0.9 same arity & compatible types, 0.2 arity differs by one, 0 otherwise."""
    if da == db:
        return 1.0
    aa, ra = split_args(da)
    ab, rb = split_args(db)
    if len(aa) == len(ab):
        ok = all(type_compat(x, y) for x, y in zip(aa, ab)) and type_compat(ra, rb)
        if ok:
            return 0.9
        same_prim = sum(1 for x, y in zip(aa, ab) if x == y)
        return 0.3 if ra == rb and same_prim >= len(aa) - 1 else 0.0
    if abs(len(aa) - len(ab)) == 1 and type_compat(ra, rb):
        return 0.2
    return 0.0


def accept_mutual(scores, thresh, margin, accept):
    best_a, best_b = defaultdict(list), defaultdict(list)
    for (a, b), s in scores.items():
        best_a[a].append((s, b))
        best_b[b].append((s, a))
    for d in (best_a, best_b):
        for k in d:
            d[k].sort(key=lambda x: -x[0])
    n = 0
    for (a, b), s in sorted(scores.items(), key=lambda x: -x[1]):
        if s < thresh:
            break
        la, lb = best_a[a], best_b[b]
        if la[0][1] != b or lb[0][1] != a:
            continue
        s2 = max(la[1][0] if len(la) > 1 else 0, lb[1][0] if len(lb) > 1 else 0)
        if s - s2 < margin:
            continue
        n += accept(a, b, s)
    return n
