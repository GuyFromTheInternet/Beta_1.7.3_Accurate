"""Infer generic signatures for code that has none (everything not carried over from the dev jar).

Evidence (obfuscated namespace, from bytecode):
  * element types: casts applied to values taken out of a collection (next/get/remove/poll, Map.get, keySet/values views)
  * element types: static types of values put into a collection (add/put/offer/push)
  * type arguments of generic supertypes: bridge methods (Comparable, Comparator, dev-generic classes)
Output rows use obfuscated names; extras.py translates them.
"""
from collections import defaultdict
import re

COLL = {"java/util/List", "java/util/ArrayList", "java/util/LinkedList", "java/util/Set", "java/util/HashSet",
        "java/util/TreeSet", "java/util/Collection", "java/util/Vector", "java/util/Stack", "java/util/Queue",
        "java/util/SortedSet", "java/util/LinkedHashSet", "java/util/Iterator", "java/util/ListIterator"}
MAPS = {"java/util/Map", "java/util/HashMap", "java/util/TreeMap", "java/util/LinkedHashMap", "java/util/Hashtable",
        "java/util/IdentityHashMap", "java/util/WeakHashMap", "java/util/SortedMap"}
TAKE = {"next", "get", "remove", "poll", "peek", "pop", "previous", "first", "last", "elementAt", "firstElement", "lastElement"}
PUT1 = {"add", "offer", "push", "addElement", "addFirst", "addLast"}
DESC_ARGS = re.compile(r"\[*(?:L[^;]+;|[ZBCSIJFD])")


def args_of(desc):
    return DESC_ARGS.findall(desc[1:desc.index(")")])


def ret_of(desc):
    return desc[desc.index(")") + 1:]


def is_generic_holder(t):
    return t in COLL or t in MAPS


class Sym:
    """Symbolic value: static type (descriptor) + origin for collection tracking."""
    __slots__ = ("t", "o")

    def __init__(self, t=None, o=None):
        self.t, self.o = t, o


def infer(J):
    """Returns {origin: {'E': set(types), 'K': set, 'V': set}} where origin is ('f', fkey) | ('r', mkey) | ('p', mkey, i)."""
    ev = defaultdict(lambda: defaultdict(set))
    for c in J.classes.values():
        if c.name in J.lib:
            continue
        for m in c.methods:
            if m.code:
                sim_method(J, c, m, ev)
    return ev


def sim_method(J, c, m, ev):
    mk = (c.name, m.name, m.desc)
    locals_ = {}
    slot = 0
    if not m.access & 8:
        locals_[0] = Sym("L" + c.name + ";")
        slot = 1
    for i, a in enumerate(args_of(m.desc)):
        locals_[slot] = Sym(a, ("p", mk, i))
        slot += 2 if a in ("J", "D") else 1
    st = []

    def pop(n=1):
        out = []
        for _ in range(n):
            out.append(st.pop() if st else Sym())
        return out[::-1]

    for op, arg in m.code:
        try:
            step(J, c, mk, op, arg, st, locals_, pop, ev)
        except (IndexError, KeyError, ValueError):
            st.clear()


def holder_kind(t):
    if not t or not t.startswith("L"):
        return None
    n = t[1:-1]
    return "M" if n in MAPS else ("C" if n in COLL else None)


def step(J, c, mk, op, arg, st, locals_, pop, ev):
    if op.startswith(("aload", "iload", "lload", "fload", "dload")) and not op.startswith(("aaload", "iaload", "laload", "faload", "daload")):
        idx = arg if arg is not None else int(op.split("_")[1])
        if op.startswith("aload"):
            st.append(locals_.get(idx, Sym()))
        else:
            st.append(Sym(op[0].upper()))
        return
    if op.startswith(("astore", "istore", "lstore", "fstore", "dstore")) and not op.startswith(("aastore", "iastore", "lastore", "fastore", "dastore")):
        idx = arg if arg is not None else int(op.split("_")[1])
        v = pop()[0]
        if op.startswith("astore"):
            locals_[idx] = v
        return
    if op in ("getfield", "getstatic"):
        if op == "getfield":
            pop()
        r = J.resolve_field(*arg)
        st.append(Sym(arg[2], ("f", r) if r and r[0] not in J.lib else None))
        return
    if op in ("putfield", "putstatic"):
        v = pop()[0]
        if op == "putfield":
            pop()
        r = J.resolve_field(*arg)
        # field assigned from a known-typed collection origin: link evidence later (alias)
        if r and v.o is not None and holder_kind(arg[2]):
            ev[("alias", ("f", r))]["A"].add(v.o)
        return
    if op.startswith("invoke"):
        owner, name, desc = arg
        a = pop(len(args_of(desc)))
        recv = pop()[0] if op != "invokestatic" else None
        rt = ret_of(desc)
        res = Sym(rt if rt != "V" else None)
        if recv is not None and recv.o is not None and owner.startswith("java/util/"):
            k = holder_kind(recv.t) or holder_kind("L" + owner + ";")
            o = recv.o
            if name in ("iterator", "listIterator") or (name == "subList"):
                res = Sym(rt, ("view", o, "E"))
            elif name == "keySet":
                res = Sym(rt, ("view", o, "K"))
            elif name == "values":
                res = Sym(rt, ("view", o, "V"))
            elif name in TAKE and rt == "Ljava/lang/Object;":
                res = Sym(rt, ("elem", o, "V" if k == "M" else "E"))
            elif name in PUT1 and a:
                put_type(ev, o, "E", a[-1])
            elif name == "put" and len(a) == 2:
                put_type(ev, o, "K", a[0])
                put_type(ev, o, "V", a[1])
            elif name in ("add", "set") and len(a) == 2 and a[0].t == "I":
                put_type(ev, o, "E", a[1])
            elif name in ("contains", "containsKey") and a:
                pass
        elif op != "invokestatic" or True:
            # passing a tracked collection to an in-jar method parameter: alias
            r = J.resolve_method(owner, name, desc) if owner in J.classes else None
            if r is not None and r[0] not in J.lib:
                for i, v in enumerate(a):
                    if v.o is not None and holder_kind(args_of(desc)[i]):
                        ev[("alias", ("p", r, i))]["A"].add(v.o)
                if holder_kind(rt):
                    res = Sym(rt, ("r", r))
        st.append(res) if rt != "V" else None
        return
    if op == "checkcast":
        v = pop()[0]
        if v.o is not None and v.o[0] == "elem":
            ev[resolve_view(v.o[1])][role(v.o)].add("L" + arg + ";" if not arg.startswith("[") else arg)
        st.append(Sym("L" + arg + ";" if not arg.startswith("[") else arg))
        return
    if op == "areturn":
        v = pop()[0]
        if v.o is not None and holder_kind(ret_of(mk[2])):
            ev[("alias", ("r", mk))]["A"].add(v.o)
        return
    if op == "new":
        st.append(Sym("L" + arg + ";"))
        return
    if op in ("dup",):
        v = st[-1] if st else Sym()
        st.append(v)
        return
    if op in ("aconst_null",):
        st.append(Sym())
        return
    if op.startswith("ldc"):
        t = {"s": "Ljava/lang/String;", "i": "I", "f": "F", "j": "J", "d": "D", "c": "Ljava/lang/Class;"}.get(arg[0])
        st.append(Sym(t))
        return
    if op in ("pop",):
        pop()
        return
    if op in ("aaload",):
        pop(2)
        st.append(Sym())
        return
    # generic stack effect: unknown -> clear (conservative)
    eff = STACK.get(op)
    if eff is None:
        st.clear()
        return
    p, q = eff
    pop(p)
    for _ in range(q):
        st.append(Sym())


def resolve_view(o):
    """('view', origin, part) chains reduce to the underlying origin."""
    while o is not None and o[0] == "view":
        o = o[1]
    return o


def role(elem):
    """Role of an element taken out, relative to the base collection: the part of the view attached to the base
    (keySet -> K, values -> V, iterator of a list -> E); without views, the element's own part."""
    o, part = elem[1], elem[2]
    while o is not None and o[0] == "view":
        part = o[2]
        o = o[1]
    return part


def put_type(ev, o, part, v):
    if v.t and v.t.startswith(("L", "[")) and v.t != "Ljava/lang/Object;":
        base = resolve_view(o)
        ev[base][("put", part)].add(v.t)


STACK = {}
for _op in ("iconst_m1 iconst_0 iconst_1 iconst_2 iconst_3 iconst_4 iconst_5 fconst_0 fconst_1 fconst_2 bipush sipush".split()):
    STACK[_op] = (0, 1)
for _op in "lconst_0 lconst_1 dconst_0 dconst_1".split():
    STACK[_op] = (0, 1)
for _op in "iadd isub imul idiv irem iand ior ixor ishl ishr iushr fadd fsub fmul fdiv frem ladd lsub lmul ldiv lrem land lor lxor lshl lshr lushr dadd dsub dmul ddiv drem lcmp fcmpl fcmpg dcmpl dcmpg".split():
    STACK[_op] = (2, 1)
for _op in "ineg fneg lneg dneg i2l i2f i2d l2i l2f l2d f2i f2l f2d d2i d2l d2f i2b i2c i2s arraylength instanceof newarray anewarray".split():
    STACK[_op] = (1, 1)
for _op in "ifeq ifne iflt ifge ifgt ifle ifnull ifnonnull tableswitch lookupswitch ireturn freturn lreturn dreturn athrow monitorenter monitorexit pop".split():
    STACK[_op] = (1, 0)
for _op in "if_icmpeq if_icmpne if_icmplt if_icmpge if_icmpgt if_icmple if_acmpeq if_acmpne pop2".split():
    STACK[_op] = (2, 0)
for _op in "iaload laload faload daload baload caload saload".split():
    STACK[_op] = (2, 1)
for _op in "iastore lastore fastore dastore aastore bastore castore sastore".split():
    STACK[_op] = (3, 0)
for _op in "goto return nop iinc".split():
    STACK[_op] = (0, 0)
STACK["swap"] = (2, 2)


def collect(J, seeds=None):
    """Resolve evidence (with aliases) into element types per origin. Returns {origin: {'E'|'K'|'V': type}}.
    seeds: {origin: {'E'|'K'|'V': type}} known from existing signatures (dev jar)."""
    ev = infer(J)
    for o, parts in (seeds or {}).items():
        for k, t in parts.items():
            ev[o][k].add(t)
    # direct evidence per origin
    direct = defaultdict(lambda: defaultdict(set))
    aliases = defaultdict(set)
    for o, parts in ev.items():
        if o is not None and o[0] == "alias":
            for src in parts["A"]:
                b = resolve_view(src)
                if b is not None and b[0] in ("f", "p", "r"):
                    aliases[o[1]].add(b)
                    aliases[b].add(o[1])
            continue
        if o is None or o[0] not in ("f", "p", "r"):
            continue
        for part, ts in parts.items():
            key = part[1] if isinstance(part, tuple) else part
            direct[o][key] |= ts
    # propagate across aliases (connected components share element types)
    seen, comps = set(), []
    for o in list(direct) + list(aliases):
        if o in seen:
            continue
        comp, todo = [], [o]
        seen.add(o)
        while todo:
            x = todo.pop()
            comp.append(x)
            for y in aliases.get(x, ()):
                if y not in seen:
                    seen.add(y)
                    todo.append(y)
        comps.append(comp)
    out = {}
    for comp in comps:
        merged = defaultdict(set)
        for o in comp:
            for k, ts in direct.get(o, {}).items():
                merged[k] |= ts
        res = {}
        for k, ts in merged.items():
            t = common_type(J, ts)
            if t:
                res[k] = t
        if res:
            for o in comp:
                out[o] = res
    return out


_LIB = None


def all_supers(J, n):
    """n plus every superclass/interface, in-jar and library (JDK via the throws.Lib index)."""
    global _LIB
    if _LIB is None:
        import throws
        _LIB = throws.Lib()
    out, todo = [n], [n]
    while todo:
        x = todo.pop()
        c = J.classes.get(x) or _LIB.cls(x)
        if c is None:
            continue
        for s in ([c.super] if c.super else []) + list(c.interfaces):
            if s not in out:
                out.append(s)
                todo.append(s)
    return out


def common_type(J, ts):
    """Most specific common supertype (classes and interfaces) of a set of descriptors, or None."""
    ts = {t for t in ts if t}
    if not ts:
        return None
    if len(ts) == 1:
        return next(iter(ts))
    if any(not t.startswith("L") for t in ts):
        return None
    sets = [all_supers(J, t[1:-1]) for t in ts]
    common = [x for x in sets[0] if all(x in s for s in sets[1:]) and x != "java/lang/Object"]
    if not common:
        return None
    # minimal elements: not a supertype of another common candidate
    minimal = [x for x in common if not any(x != y and x in all_supers(J, y) for y in common)]
    return "L" + minimal[0] + ";" if len(minimal) == 1 else None
