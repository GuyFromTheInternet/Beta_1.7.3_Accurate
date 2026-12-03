"""Translate placeholder ids in a name batch written against older sources.
usage: idmap.py <old src dir> <batch file> [...]   rewrites the batch files in place (ids of the current src/)
Both source trees come from the same jars, so files with equal text apart from the ids give the old -> new id pairs."""
import os, re, sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ID = re.compile(r"\b[mf]_\d+\b")
old_dir = sys.argv[1]
votes = defaultdict(Counter)
for side in ("client", "server"):
    for dp, _, fn in os.walk(os.path.join(old_dir, side)):
        for f in fn:
            p = os.path.join(dp, f)
            q = os.path.join(ROOT, "src", side, os.path.relpath(p, os.path.join(old_dir, side)))
            if not f.endswith(".java") or not os.path.exists(q):
                continue
            a, b = open(p, encoding="utf-8").read().split("\n"), open(q, encoding="utf-8").read().split("\n")
            if len(a) != len(b):
                continue
            for x, y in zip(a, b):
                if ID.sub("@", x) == ID.sub("@", y):
                    for i, j in zip(ID.findall(x), ID.findall(y)):
                        votes[i][j] += 1
bad = 0
for path in sys.argv[2:]:
    out = []
    for line in open(path, encoding="utf-8"):
        m = re.match(r"([mf]_\d+)(\s.*)", line, re.S)
        if m:
            v = votes.get(m.group(1))
            if not v or len(v) != 1:
                print(f"{path}: {m.group(1)} -> {dict(v) if v else 'no counterpart'}")
                bad += 1
            else:
                line = next(iter(v)) + m.group(2)
        out.append(line)
    if not bad:
        open(path, "w", encoding="utf-8").writelines(out)
print("ids known:", len(votes), "problems:", bad)
sys.exit(bool(bad))
