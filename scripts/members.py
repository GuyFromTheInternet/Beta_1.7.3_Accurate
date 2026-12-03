"""Show placeholder members (f_N / m_N) of decompiled classes, with bodies and uses, for naming.
usage: members.py [-n BODYLINES] [-u USES] Class [Class...]      (simple or path-qualified class names)
       members.py --count                                        (placeholders per class, most first)
"""
import os, re, sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PH = re.compile(r"\b([mf]_\d+)\b")


def files():
    out = {}
    for side in ("client", "server"):
        base = os.path.join(ROOT, "src", side)
        for d, _, fs in os.walk(base):
            for f in fs:
                if f.endswith(".java"):
                    rel = os.path.relpath(os.path.join(d, f), base).replace("\\", "/")[:-5]
                    out.setdefault(rel, os.path.join(d, f))
    return out


def decl_lines(lines):
    """Index of placeholder declarations: name -> line number (field or method declaration)."""
    out = {}
    for i, l in enumerate(lines):
        m = re.match(r"^( {4}| {8})(?:[\w<>\[\],.? ]+ )?([mf]_\d+)\s*(\(|=|;)", l)
        if m and not l.strip().startswith(("return", "this.", "super.")):
            nm = m.group(2)
            if (nm[0] == "m") == (m.group(3) == "("):
                out.setdefault(nm, i)
    return out


def body(lines, i, n):
    out = [lines[i]]
    if not lines[i].rstrip().endswith("{"):
        return out
    indent = len(lines[i]) - len(lines[i].lstrip())
    j = i + 1
    while j < len(lines) and not (lines[j].startswith(" " * indent + "}") and len(lines[j]) - len(lines[j].lstrip()) == indent):
        if lines[j].strip():
            out.append(lines[j])
        j += 1
    if len(out) > n + 1:
        out = out[:n] + [" " * (indent + 4) + f"... ({len(out) - n} more lines)"]
    return out


def main():
    args = sys.argv[1:]
    F = files()
    if args and args[0] == "--count":
        cnt = Counter()
        for rel, p in F.items():
            t = open(p, encoding="utf-8").read().splitlines()
            cnt[rel] = len(decl_lines(t))
        for rel, n in cnt.most_common():
            if n:
                print(n, rel)
        return
    n, uses = 12, 3
    while args and args[0].startswith("-"):
        a = args.pop(0)
        if a == "-n":
            n = int(args.pop(0))
        elif a == "-u":
            uses = int(args.pop(0))
    for name in args:
        cands = [r for r in F if r == name or r.endswith("/" + name)]
        if len(cands) != 1:
            print("??", name, cands[:5])
            continue
        p = F[cands[0]]
        lines = open(p, encoding="utf-8").read().splitlines()
        d = decl_lines(lines)
        print(f"===== {cands[0]}  ({len(d)} placeholders)")
        head = next((l for l in lines if re.match(r"^(public |abstract |final |class |interface |enum )", l)), "")
        print(head)
        for nm, i in sorted(d.items(), key=lambda x: x[1]):
            if nm[0] == "f":
                print(lines[i].rstrip())
                k = 0
                for j, l in enumerate(lines):
                    if j != i and re.search(r"\b" + nm + r"\b", l):
                        print(f"        | {l.strip()[:150]}")
                        k += 1
                        if k >= uses:
                            break
            else:
                for l in body(lines, i, n):
                    print(l[:160])


if __name__ == "__main__":
    main()
