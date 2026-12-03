"""Function bodies as token lists, for comparing code by what it does. Used by the local-variable steps.

  java_tree(src, tsv)   methods of a Java source tree, with the variables listed by scripts/java/Locals.java
  pe_functions()        every function body in the Pocket Edition game source (.cpp and .h)
  align(a, b)           which local of a is which local of b, with votes

A token is (key, what, ref). key is what must be equal for two tokens to match. Locals all have a key that depends only on their
rough type, so names never decide a match. ref is the variable (what = "L"), or the name (what = "n").
Casts, braces, parentheses, `this.`, pointer and reference marks and number suffixes are dropped, because the two languages and
the decompiler differ there without any meaning.
"""
import bisect, os, re
from collections import Counter, defaultdict
from difflib import SequenceMatcher

PE = r"D:\Downoloads\Pocket\reference\Original-Pe\handheld\src"
TOK = re.compile(r"""(?P<ws>\s+|//[^\n]*|/\*.*?\*/)|(?P<str>"(?:[^"\\\n]|\\.)*")|(?P<chr>'(?:[^'\\\n]|\\.)*')
|(?P<num>0[xX][0-9a-fA-F]+[uUlL]*|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?[fFdDlLuU]*)|(?P<id>[A-Za-z_$][\w$]*)
|(?P<op><<=|>>>=|>>=|>>>|->|::|\+\+|--|&&|\|\||<=|>=|==|!=|\+=|-=|\*=|/=|%=|&=|\|=|\^=|<<|>>|.)""", re.S | re.X)
PRIMS = {"int": "i", "short": "i", "byte": "i", "char": "i", "long": "i", "float": "f", "double": "f", "bool": "b", "boolean": "b",
         "unsigned": "i", "signed": "i", "size_t": "i", "int64_t": "i", "uint64_t": "i", "__int64": "i", "uint8_t": "i", "int8_t": "i"}
DROP = {"{", "}", "(", ")", ";", "this", "final", "const", "static", "new", "unsigned", "signed", "struct", "class", "std", "virtual",
        "inline", "register", "volatile", "mutable", "byte", "short", "int", "long", "float", "double", "bool", "boolean", "char"}
KEEP_STMT = {"if", "else", "for", "while", "do", "switch", "case", "default", "break", "continue", "return", "null", "true", "false",
             "instanceof", "throw", "try", "catch", "finally"}


def number(t):
    s = t
    if s[:2] in ("0x", "0X"):
        return str(int(s.rstrip("uUlL"), 16))
    isf = "." in s or s[-1] in "fFdD" or "e" in s.lower()
    s = s.rstrip("fFdDlLuU")
    try:
        v = float(s)
    except ValueError:
        return t
    if not isf and v == int(v):
        return str(int(v))
    return "%g" % v if v != int(v) else str(int(v))


def tokens(text, start=0, end=None):
    """[(kind, text, position)] without white space and comments."""
    out = []
    for m in TOK.finditer(text, start, len(text) if end is None else end):
        if m.lastgroup != "ws":
            out.append((m.lastgroup, m.group(), m.start()))
    return out


def rough(t):
    t = re.sub(r"<.*>", "", t).strip()
    if t.endswith("[]") or t.endswith("*") and t[:-1].strip() in PRIMS:
        return "a"
    return PRIMS.get(t.split(".")[-1].split(" ")[0], "o")


class Var:
    __slots__ = ("id", "method", "kind", "type", "name", "decl", "s", "e", "uses", "index", "slot")


class Method:
    __slots__ = ("id", "owner", "name", "desc", "s", "e", "outer", "vars", "names", "file", "toks", "supers", "calls", "where", "np")

    def key(self):
        return (self.owner, self.name, self.desc)


def normal(raw, local):
    """raw tokens -> comparable tokens. local(kind, text, position) gives a (variable, rough type) or None."""
    out, i, n = [], 0, len(raw)
    while i < n:
        k, t, p = raw[i]
        if k == "id":
            v = local(t, p)
            if v:
                out.append(("L" + v[1], "L", v[0], p))
            elif t == "this" and i + 1 < n and raw[i + 1][1] in (".", "->"):
                i += 1
            elif t in DROP:
                # a primitive cast or declaration type; arrays keep nothing either
                pass
            elif t in ("NULL", "nullptr"):
                out.append(("null", "k", None, p))
            else:
                out.append((t, "k" if t in KEEP_STMT else "n", t, p))
        elif k == "num":
            out.append((number(t), "k", None, p))
        elif k == "op":
            if t in ("->", "::"):
                t = "."
            if t in DROP:
                pass
            elif t in ("*", "&") and i + 1 < n and out and out[-1][1] == "n" and out[-1][0][:1].isupper() and raw[i - 1][0] == "id":
                pass        # Type* name, Type& name
            elif t in ("*", "&") and (not out or raw[i - 1][1] in ("(", ",", "=", "return", "{", ";", "&&", "||", "!")):
                pass        # dereference, address of
            else:
                out.append((t, "k", None, p))
        else:
            out.append((t, "k", None, p))
        i += 1
    return out


def java_tree(src, tsv):
    """{file: text}, [Method]"""
    texts, meths, cur, f = {}, {}, None, None
    calls = defaultdict(list)
    for line in open(tsv, encoding="utf-8"):
        c = line.rstrip("\n").split("\t")
        if c[0] == "F":
            f = c[1]
            texts[f] = open(os.path.join(src, f), encoding="utf-8", newline="").read()
        elif c[0] == "M":
            m = Method()
            m.id, m.owner, m.name, m.desc, m.s, m.e, m.outer = int(c[1]), c[2], c[3], c[4], int(c[5]), int(c[6]), int(c[7])
            m.vars, m.names, m.file, m.toks, m.supers, m.calls, m.where = [], set(), f, None, [], [], f
            meths[m.id] = m
        elif c[0] == "N":
            meths[int(c[1])].names = set(c[2].split(",")) if c[2] else set()
        elif c[0] == "S":
            meths[int(c[1])].supers.append((c[2], c[3], c[4]))
        elif c[0] == "C":
            calls[f].append((int(c[1]), (c[2], c[3], c[4]), [tuple(map(int, x.split("-"))) for x in c[5].split(",")]))
        elif c[0] == "V":
            v = Var()
            v.id, v.method, v.kind, v.type, v.name = int(c[1]), int(c[2]), c[3], c[4], c[5]
            v.decl, v.s, v.e = int(c[6]), int(c[7]), int(c[8])
            v.uses = [int(x) for x in c[9].split(",") if x]
            meths[v.method].vars.append(v)
    byfile = defaultdict(list)
    for m in meths.values():
        byfile[m.file].append(m)
    for f, ms in byfile.items():
        raw = tokens(texts[f])
        at = {}
        for m in ms:
            m.vars.sort(key=lambda v: v.decl)
            slot = 1                # local variable number of a parameter in an instance method (the raw name has it when PE gave a name)
            for i, v in enumerate(m.vars):
                v.index = i
                v.slot = slot
                slot += 2 if v.type in ("long", "double") else 1
                for p in [v.decl] + v.uses:
                    at[p] = (v, rough(v.type))
        ps = [t[2] for t in raw]
        for m in ms:
            r = raw[bisect.bisect_left(ps, m.s):bisect.bisect_left(ps, m.e)]
            # from the parameter list on: modifiers and return type say nothing about the variables
            j = next((i for i, t in enumerate(r) if t[1] in "({"), 0)
            m.toks = normal(r[j:], lambda t, p: at.get(p))
            m.calls = [c for c in calls[f] if m.s <= c[0] < m.e]
    return texts, list(meths.values())


# ---------------------------------------------------------------- Pocket Edition

def blank(src):
    """Remove comments and preprocessor lines, keep every position and line."""
    sp = lambda m: re.sub(r"[^\n]", " ", m.group())
    src = re.sub(r'/\*.*?\*/|//[^\n]*|"(?:[^"\\\n]|\\.)*"', lambda m: m.group() if m.group()[0] == '"' else sp(m), src, flags=re.S)
    return re.sub(r"^[ \t]*#[^\n]*(?:\\\n[^\n]*)*", sp, src, flags=re.M)


DECL = re.compile(r"\b((?:const\s+|unsigned\s+|signed\s+|static\s+)*)([A-Za-z_][\w:]*(?:\s*<[^;(){}=]*>)?(?:::\w+)?)(\s*[*&]+\s*(?:const\s+)?|\s+)([A-Za-z_]\w*)\s*(?=[=;,)\[:(])")
NOTYPE = {"return", "else", "new", "delete", "case", "goto", "throw", "using", "typedef", "namespace", "operator", "public", "private", "protected",
          "if", "for", "while", "switch", "do", "sizeof", "friend", "default", "break", "continue", "class", "struct", "enum"}


def pe_body(text, start, head, end):
    """(tokens, variables) of one function; text[start:] is its parameter list, text[head:end] its body."""
    types, order, np = {}, [], 0
    for m in DECL.finditer(text, start, end):
        t, ptr, n = m.group(2), m.group(3).strip(), m.group(4)
        if t in NOTYPE or n in NOTYPE or n in types:
            continue
        nxt = text[m.end():m.end() + 1]
        if nxt == "(" and not re.match(r"\(\s*[\w\"'.+-]", text[m.end():m.end() + 8]):
            continue
        if ptr and m.start() >= head:       # a * b, not a declaration
            before = text[:m.start()].rstrip()[-1:]
            if before not in "{};(" and not text[:m.start()].rstrip().endswith("else"):
                continue
        types[n] = "a" if nxt == "[" or ptr.startswith("*") and t in PRIMS else PRIMS.get(t, "o")
        order.append(n)
        np += text.rfind("(", start, m.start()) == start and m.start() < head
        # int a, b = 1, c;
        if m.start() >= head:
            j, d = m.end(), 0
            while j < end and not (d == 0 and text[j] in ";)"):
                d += (text[j] in "([{") - (text[j] in ")]}")
                if text[j] == "," and d == 0:
                    mm = re.match(r",\s*[*&]?\s*([A-Za-z_]\w*)\s*(?=[=,;\[])", text[j:j + 80])
                    if mm and mm.group(1) not in types:
                        types[mm.group(1)] = types[n]
                        order.append(mm.group(1))
                j += 1
    raw = tokens(text, start, end)
    prev = {raw[i][2]: raw[i - 1][1] for i in range(1, len(raw))}
    return normal(raw, lambda t, p: (t, types[t]) if t in types and prev.get(p) not in (".", "->", "::") else None), order, np


def pe_functions(root=PE):
    """[Method] for every function with a body. owner is the class name, vars the local names."""
    out = []
    for d, ds, fs in os.walk(root):
        ds.sort()
        rel = os.path.relpath(d, root).replace("\\", "/")
        if re.match(r"(raknet|SDL|app|network/raknet)(/|$)", rel):
            continue
        for f in sorted(fs):
            if not f.endswith((".h", ".cpp", ".hpp", ".c")):
                continue
            text = blank(open(os.path.join(d, f), encoding="utf-8", errors="replace").read())
            scope, depth, last, i, n = [], 0, 0, 0, len(text)
            while i < n:
                ch = text[i]
                if ch == '"':
                    i = text.find('"', i + 1) if text.find('"', i + 1) > 0 else n
                elif ch == "{":
                    head = text[last:i]
                    mc = re.search(r"\b(class|struct|namespace|union|enum)\s+(\w+)?[^;(){}]*$", head)
                    mf = re.search(r"((?:\w+\s*::\s*)*[~\w]+)\s*\(", re.sub(r"\b(public|private|protected)\s*:", lambda m: " " * len(m.group()), head))
                    if mc and not (mf and mf.start() < mc.start() and ")" in head):
                        scope.append((mc.group(2) if mc.group(1) in ("class", "struct") else None, depth))
                        depth += 1
                    elif mf and ")" in head:
                        j, k = i + 1, 1
                        while j < n and k:
                            if text[j] == '"':
                                j = text.find('"', j + 1)
                            elif text[j] == "'" :
                                j = text.find("'", j + 2 if text[j + 1] == "\\" else j + 1)
                            else:
                                k += (text[j] == "{") - (text[j] == "}")
                            j += 1
                        q = re.sub(r"\s", "", mf.group(1)).split("::")
                        m = Method()
                        cls = [s[0] for s in scope if s[0]]
                        m.owner = q[-2] if len(q) > 1 else (cls[-1] if cls else "")
                        m.name, m.desc, m.id = q[-1], "", len(out)
                        m.s, m.e, m.outer = last + mf.end() - 1, j, -1
                        m.file = rel + "/" + f if rel != "." else f
                        m.where = m.file + ":" + str(text.count("\n", 0, last + mf.start()) + 1)
                        m.toks, m.vars, m.np = pe_body(text, m.s, i, j)
                        m.names, m.supers, m.calls = set(), [], []
                        out.append(m)
                        i = j
                        last = j
                        continue
                    else:       # array initializer and the like
                        scope.append((None, depth))
                        depth += 1
                    last = i + 1
                elif ch == "}":
                    depth -= 1
                    if scope and scope[-1][1] == depth:
                        scope.pop()
                    last = i + 1
                elif ch == ";":
                    last = i + 1
                i += 1
    return out


# ---------------------------------------------------------------- alignment

def align(a, b, rounds=3):
    """Similarity (0..1), {a variable: Counter(b variable)}, {a name: Counter(b name)} for two token lists."""
    fixed_a, fixed_b, res = {}, {}, None
    for r in range(rounds):
        ka = [("L!%s" % fixed_a[t[2]]) if t[1] == "L" and t[2] in fixed_a else t[0] for t in a]
        kb = [("L!%s" % fixed_b[t[2]]) if t[1] == "L" and t[2] in fixed_b else t[0] for t in b]
        sm = SequenceMatcher(None, ka, kb, autojunk=False)
        votes = defaultdict(Counter)
        names = defaultdict(Counter)
        same = 0
        blocks = sm.get_matching_blocks()
        for x, y, n in blocks:
            same += n
            if n >= 3 or len(a) < 12:
                for i in range(n):
                    if a[x + i][1] == "L":
                        votes[a[x + i][2]][b[y + i][2]] += 1
        for (x, y, n), (x2, y2, n2) in zip(blocks, blocks[1:]):
            # one differing name between two equal stretches: the same member under another name
            if n and n2 and x2 - x - n == 1 and y2 - y - n == 1 and n + n2 >= 5:
                ta, tb = a[x + n], b[y + n]
                if ta[1] == "n" and tb[1] == "n":
                    names[ta[2]][tb[2]] += 1
        res = (2 * same / max(1, len(a) + len(b)), votes, names)
        fixed_a, fixed_b, n = {}, {}, 0
        best_b = defaultdict(Counter)
        for v, c in votes.items():
            for w, k in c.items():
                best_b[w][v] += k
        for v, c in votes.items():
            w, k = c.most_common(1)[0]
            if best_b[w].most_common(1)[0][0] is v and w not in fixed_b:
                fixed_a[v] = fixed_b[w] = n
                n += 1
    return res
