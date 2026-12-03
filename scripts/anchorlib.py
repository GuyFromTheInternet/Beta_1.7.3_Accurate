"""Registration keys of a class, read from its <clinit> bytecode (used by match_pair.py; see anchors.py)."""
from collections import defaultdict


def const_int(x):
    op, a = x
    if op.startswith("iconst_"):
        return -1 if op.endswith("m1") else int(op[7:])
    if op in ("bipush", "sipush"):
        return a
    if op.startswith("ldc") and isinstance(a, tuple) and a[0] == "i":
        return a[1]
    return None


def is_ldc(x, kind):
    return x[0].startswith("ldc") and isinstance(x[1], tuple) and x[1][0] == kind


def registrations(J, owner):
    """{(registry, key): ("C", class)}: class passed to a static register call;
       {("field", key): ("F", fkey, class)}: static field = new X(key, ...) with at least five unique keys of that type"""
    out, fields, seen = {}, defaultdict(list), defaultdict(list)
    for m in J.classes[owner].methods:
        if m.name != "<clinit>" or not m.code:
            continue
        code = list(m.code)
        start = 0
        for i, (op, a) in enumerate(code):
            if op == "invokestatic" and a[0] == owner and "Ljava/lang/Class;" in a[2] and a[2].endswith("V"):
                seg = code[start:i]
                start = i + 1
                cls = [x[1][1] for x in seg if is_ldc(x, "c")]
                key = next((const_int(x) for x in seg if const_int(x) is not None), None) if a[2].startswith("(I") \
                    else next((x[1][1] for x in seg if is_ldc(x, "s")), None)
                if cls and key is not None:
                    seen[("call", key)].append(("C", cls[-1]))
            elif op == "putstatic":
                seg = code[start:i]
                start = i + 1
                k = next((j for j, x in enumerate(seg) if x[0] == "new"), None)
                if a[0] != owner or k is None or k + 2 >= len(seg) or seg[k + 1][0] != "dup" or not a[2].startswith("L"):
                    continue
                key = const_int(seg[k + 2])
                if key is None and is_ldc(seg[k + 2], "s"):
                    key = seg[k + 2][1][1]
                if key is not None:
                    fields[key].append(("F", tuple(a), seg[k][1]))
    for typ in (int, str):              # ids and names are separate key spaces; repeated keys prove nothing
        ks = {k: v for k, v in fields.items() if isinstance(k, typ)}
        uniq = {k: v[0] for k, v in ks.items() if len(v) == 1}
        if len(uniq) >= 5 and len(uniq) >= 0.8 * len(ks):
            out.update({("field", k): v for k, v in uniq.items()})
    out.update({k: v[0] for k, v in seen.items() if len({x for x in v}) == 1})
    return out


def anchor_lines(M):
    """'anchor ...' lines for registrations that the finished match M contradicts (or left unmatched on both sides)"""
    lines = []
    for a, b in list(M.c.items()):
        if a in M.A.lib or b in M.B.lib:
            continue
        ra, rb = registrations(M.A, a), registrations(M.B, b)
        ids_a, ids_b = defaultdict(set), defaultdict(set)
        for d, r in ((ids_a, ra), (ids_b, rb)):
            for k, v in r.items():
                d[v[-1]].add(k)
        for k in set(ra) & set(rb):
            x, y = ra[k], rb[k]
            if x[0] == "C":
                if M.c.get(x[1]) != y[1]:
                    lines.append(f"anchor c {x[1]} {y[1]}")
                continue
            fx, fy = x[1], y[1]
            if M.f.get(fx) != fy:
                lines.append(f"anchor f {fx[0]}.{fx[1]}:{fx[2]} {fy[0]}.{fy[1]}:{fy[2]}")
            if x[2] not in M.c and y[2] not in M.cr and x[2] in M.A.classes and y[2] in M.B.classes \
                    and ids_a[x[2]] == {k} and ids_b[y[2]] == {k}:
                lines.append(f"anchor c {x[2]} {y[2]}")
    return sorted(set(lines))
