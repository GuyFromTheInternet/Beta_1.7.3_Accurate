"""Print a compact outline of decompiled classes (for naming work).
usage: outline.py [-b] [-n MAXLINES] Class_10 Screen_6 ...   (-b: full body when the file is short)
Looks in src/client first, then src/server.
"""
import os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODS = r"(?:(?:public|private|protected|static|final|abstract|synchronized|volatile|transient|native)\s+)"
DECL4 = re.compile(r"^    (?=\S)" + MODS + r"*(?:<[^>]+>\s+)?[\w$.<>\[\], ?]+\s+[\w$]+\s*(?:\(.*\)|=.*;|;)")
DECL8 = re.compile(r"^        (?=\S)" + MODS + r"+(?:<[^>]+>\s+)?[\w$.<>\[\], ?]+\s+[\w$]+\s*(?:\(.*\)|=.*;|;)")
INNER = re.compile(r"^ {4,8}(?=\S)(?:(?:public|private|protected|static|final|abstract)\s+)*(?:class|interface|enum)\s+\w+")


def find(name):
    simple = name.split("/")[-1]
    outer = simple.split("$")[0]
    for side in ("client", "server"):
        base = os.path.join(ROOT, "src", side)
        for d, _, fs in os.walk(base):
            if outer + ".java" in fs:
                rel = os.path.relpath(os.path.join(d, outer + ".java"), base).replace("\\", "/")
                if "/" in name and not rel.startswith(name.split("$")[0].replace("net/minecraft/", "net/minecraft/")):
                    pass
                return side, os.path.join(d, outer + ".java")
    return None, None


def main():
    args = sys.argv[1:]
    body, maxl = False, 80
    while args and args[0].startswith("-"):
        a = args.pop(0)
        if a == "-b":
            body = True
        elif a == "-n":
            maxl = int(args.pop(0))
    for name in args:
        side, p = find(name)
        if not p:
            print("== ?", name)
            continue
        lines = open(p, encoding="utf-8").read().splitlines()
        lines = [l for l in lines if l.strip() and not l.startswith(("import ", "package "))]
        print(f"== {name} [{side}] {os.path.relpath(p, ROOT)}")
        if body and len(lines) <= maxl:
            print("\n".join(lines))
            continue
        strs = []
        for l in lines:
            if l.startswith(("public ", "class ", "final ", "abstract ", "interface ", "enum ")) or INNER.match(l) or DECL4.match(l) or DECL8.match(l):
                print(l.rstrip(" {"))
            for s in re.findall(r'"((?:[^"\\]|\\.)*)"', l):
                if s not in strs:
                    strs.append(s)
        if strs:
            print("   strings:", strs[:25])


if __name__ == "__main__":
    main()
