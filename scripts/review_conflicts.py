"""Summarise rejected cross-side lineage edges: which client lineage vs which server lineage, and what won."""
import json, os
from collections import defaultdict
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
L = json.load(open(os.path.join(ROOT, "work", "lineage.json")))
inv = defaultdict(list)
for k, v in L.items():
    inv[v].append(k)
rej = [l.rstrip("\n").split("\t") for l in open(os.path.join(ROOT, "work", "lineage_conflicts.txt"))]
grp = defaultdict(list)
for a, b, why, s in rej:
    grp[(L[a], L[b], a.split("|")[1])].append((a, b, why))
for (la, lb, kind), lst in sorted(grp.items(), key=lambda x: (x[0][2], x[0][0])):
    a, b, why = lst[0]
    bb = b.split("|")[0]
    won = [x.split("|", 2)[2] for x in inv[la] if x.startswith(bb + "|")]
    lost_owner = [x.split("|", 2)[2] for x in inv[lb] if x.startswith(a.split("|")[0] + "|")]
    print(f"{kind} {la.split('|',2)[2][:60]:60} -x- {lb.split('|',2)[2][:30]:30} n={len(lst)} {why:9} e.g. {a.split('|')[0]}->{bb}; A-side has {won[:2]} there; B-lineage holds {lost_owner[:2]}")
