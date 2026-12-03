"""Infer `throws` clauses (ProGuard stripped every Exceptions attribute from the public jars).

For one build: start from dev-jar throws (official methods), then propagate checked exceptions that are not
handled by an exception-table entry around the call/throw site, to a fixpoint. A method may not throw what the
method it overrides does not declare, so exceptions are also pushed up to overridden in-jar methods.
Library throws come from the JDK jmods, libs/*.jar and the dev jar's bundled libraries (which keep their attributes).
Returns {(cls, name, desc): set(exception class names)} in the obfuscated namespace.
"""
import glob, os, sys, zipfile
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import classfile, matcher, match_pair

ROOT = match_pair.ROOT
JDK = os.environ.get("JAVA_HOME") or r"C:\Program Files\Eclipse Adoptium\jdk-17.0.8.7-hotspot"


class Lib:
    def __init__(self):
        self.src = {}
        self.cache = {}
        jm = os.path.join(JDK, "jmods")
        for mod in ("java.base", "java.desktop", "java.logging", "java.datatransfer", "java.xml", "java.naming", "java.sql"):
            p = os.path.join(jm, mod + ".jmod")
            if os.path.exists(p):
                z = zipfile.ZipFile(p)
                for n in z.namelist():
                    if n.startswith("classes/") and n.endswith(".class"):
                        self.src[n[8:-6]] = (z, n)
        for p in glob.glob(os.path.join(ROOT, "libs", "*.jar")):
            z = zipfile.ZipFile(p)
            for n in z.namelist():
                if n.endswith(".class"):
                    self.src.setdefault(n[:-6], (z, n))
        dev = match_pair.jar_path("dev:dev")
        z = zipfile.ZipFile(dev)
        for n in z.namelist():
            if n.endswith(".class") and n.startswith(("paulscode/", "com/jcraft/")):
                self.src.setdefault(n[:-6], (z, n))

    def cls(self, name):
        if name in self.cache:
            return self.cache[name]
        c = None
        if name in self.src:
            z, n = self.src[name]
            c = classfile.parse(z.read(n), with_code=False)
        self.cache[name] = c
        return c

    def supers(self, name):
        out, todo = [], [name]
        while todo:
            n = todo.pop(0)
            c = self.cls(n)
            if c is None:
                continue
            for s in ([c.super] if c.super else []) + c.interfaces:
                if s not in out:
                    out.append(s)
                    todo.append(s)
        return out

    def method_throws(self, owner, name, desc):
        for n in [owner] + self.supers(owner):
            c = self.cls(n)
            if c is None:
                continue
            for m in c.methods:
                if m.name == name and m.desc == desc:
                    return set(m.exceptions)
        return set()


def make_checks(J, lib):
    def chain(t):
        out, n = [t], t
        while True:
            c = J.classes.get(n) or lib.cls(n)
            if c is None or not c.super:
                break
            n = c.super
            out.append(n)
        return out

    memo = {}

    def is_checked(t):
        if t not in memo:
            ch = chain(t)
            memo[t] = "java/lang/Throwable" in ch and "java/lang/RuntimeException" not in ch and "java/lang/Error" not in ch
        return memo[t]

    def is_sub(t, base):
        return base in chain(t)

    return is_checked, is_sub


def handled(m, i, exc, is_sub):
    for s, e, h, ct in m.handlers:
        if s <= i < e and ct is not None and is_sub(exc, ct):
            return True
    return False


def infer(J, dev_throws, lib=None):
    lib = lib or Lib()
    is_checked, is_sub = make_checks(J, lib)
    T = defaultdict(set)
    for k, ex in dev_throws.items():
        T[k] |= set(ex)
    methods = [(c, m) for c in J.classes.values() if c.name not in J.lib for m in c.methods if m.code]

    def thrown_at(c, m):
        out = []
        code = m.code
        for i, (op, arg) in enumerate(code):
            if op.startswith("invoke"):
                r = J.resolve_method(*arg) if arg[0] in J.classes else None
                if r is not None and r[0] not in J.lib:
                    ex = T.get(r, ())
                elif r is not None:
                    ex = lib.method_throws(*r)  # bundled library: attributes from the dev jar copy
                else:
                    ex = lib.method_throws(*arg)
                for x in ex:
                    out.append((i, x))
            elif op == "athrow":
                t = athrow_type(m, i)
                if t:
                    out.append((i, t))
        return out

    changed = True
    rounds = 0
    while changed and rounds < 50:
        changed = False
        rounds += 1
        for c, m in methods:
            k = (c.name, m.name, m.desc)
            for i, x in thrown_at(c, m):
                if is_checked(x) and not handled(m, i, x, is_sub) and not any(is_sub(x, y) for y in T[k]):
                    T[k].add(x)
                    changed = True
        # overriding methods may not throw more than their in-jar base declares
        for k, ex in list(T.items()):
            if not ex or k[1].startswith("<"):
                continue
            for s in J.overridden(k):
                if s[0] in J.lib:
                    continue
                for x in ex:
                    if not any(is_sub(x, y) for y in T[s]):
                        T[s].add(x)
                        changed = True
    # an override of a library method cannot declare more than the library method does
    for k in list(T):
        if k[1].startswith("<"):
            continue
        c = J.classes[k[0]]
        for s in ([c.super] if c.super else []) + c.interfaces:
            lib_base = None
            for n in [s] + lib.supers(s) if (s not in J.classes or s in J.lib) else []:
                lc = (J.classes.get(n) if n in J.lib else None) or lib.cls(n)
                if lc is not None and any(m.name == k[1] and m.desc == k[2] for m in lc.methods):
                    lib_base = n
                    break
            if lib_base:
                allowed = lib.method_throws(lib_base, k[1], k[2])
                T[k] = {x for x in T[k] if any(is_sub(x, y) for y in allowed)}
    # drop redundant subtypes (IOException covers FileNotFoundException)
    out = {}
    for k, ex in T.items():
        keep = {x for x in ex if not any(x != y and is_sub(x, y) for y in ex)}
        if keep:
            out[k] = keep
    return out


def athrow_type(m, i):
    """Type of the exception thrown at instruction i: 'new X ... athrow', or rethrow of a caught exception."""
    code = m.code
    depth = 0
    for j in range(i - 1, max(-1, i - 40), -1):
        op, arg = code[j]
        if op == "invokespecial" and arg[1] == "<init>":
            depth += 1
        elif op == "new":
            if depth <= 1:
                return arg
            depth -= 1
        elif op.startswith("aload") and j == i - 1:
            # rethrow: find the handler that stored this local
            slot = arg if arg is not None else int(op.split("_")[1])
            for s, e, h, ct in m.handlers:
                if h < len(code) and code[h][0].startswith("astore"):
                    hs = code[h][1] if code[h][1] is not None else int(code[h][0].split("_")[1])
                    if hs == slot and h <= j and ct:
                        return ct
            return None
    return None


def dev_throws_for(b, J):
    """Exceptions declared in the dev jar for this build's official methods (obf keys)."""
    import json
    L = json.load(open(os.path.join(ROOT, "work", "lineage.json")))
    dev = match_pair.load("dev:dev")
    devmap = {}
    for c in J.classes.values():
        for m in c.methods:
            lid = L.get(f"{b}|m|{matcher.mkey((c.name, m.name, m.desc))}")
            if lid and lid.startswith("dev:dev|m|"):
                dm = dev.methods.get(matcher.parse_mkey(lid.split("|", 2)[2]))
                if dm is not None and dm.exceptions:
                    # map dev exception class names back to this build (in-jar ones via lineage)
                    ex = set()
                    for x in dm.exceptions:
                        if x.startswith(("java/", "javax/", "org/")):
                            ex.add(x)
                        else:
                            obf = next((k.split("|", 2)[2] for k, v in L.items() if v == f"dev:dev|c|{x}" and k.startswith(b + "|c|")), None)
                            if obf:
                                ex.add(obf)
                    devmap[(c.name, m.name, m.desc)] = ex
    return devmap


if __name__ == "__main__":
    b = sys.argv[1]
    J = match_pair.load(b)
    T = infer(J, dev_throws_for(b, J))
    print(len(T), "methods with throws")
    for k in list(T)[:15]:
        print(matcher.mkey(k), sorted(T[k]))
