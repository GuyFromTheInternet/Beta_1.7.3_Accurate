"""Check the goal's mapping conditions on the emitted files. usage: verify.py   (exit 1 on any problem)

1. every build in builds.json has its jar and its mappings, and the jar's sha1 is the one fetch.py recorded
2. every class, field and method of the jar has a row, and no row is a placeholder
3. every row is tagged official, pe or inferred
4. one lineage has one name in all builds (compiler-generated members excepted: javac numbers them per class)
5. no two members of a class collide, and nothing was renamed because of a collision
"""
import hashlib, json, os, re, sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import match_pair, names as namesmod
from classfile import ACC_SYNTHETIC

PLACE = re.compile(r"^(m_\d+|f_\d+)$|(^|/|\$)(Class_|Interface_|Inner_)\d+|(^|/)unnamed/|_\d+\$|^<switchmap>$")
TAGS = {"official", "pe", "inferred"}
problems = []
by_lineage = defaultdict(lambda: defaultdict(list))
tags = Counter()
builds = [b for b in namesmod.builds() if b != "dev:dev"]
sha = json.load(open(os.path.join(ROOT, "jars", "sha1.json"), encoding="utf-8"))      # written by fetch.py
checked_sha = 0
for b in builds:
    side, bid = b.split(":", 1)
    jar = match_pair.jar_path(b)
    tsv = os.path.join(ROOT, "mappings", side, bid + ".tsv")
    if not os.path.exists(jar) or not os.path.exists(tsv) or not os.path.exists(tsv[:-3] + "tiny"):
        problems.append(f"{b}: jar or mappings missing")
        continue
    want = sha.get(b) or sha.get(f"{side}/{bid}") or sha.get(f"{side}-{bid}")
    if not want:
        problems.append(f"{b}: no recorded sha1")
    else:
        checked_sha += 1
        if hashlib.sha1(open(jar, "rb").read()).hexdigest() != want:
            problems.append(f"{b}: sha1 differs from builds.json")
    J = match_pair.load(b)
    rows = {}
    for line in open(tsv, encoding="utf-8"):
        if line.startswith("#") or not line.strip():
            continue
        kind, owner, name, desc, named, tag, note, lid = (line.rstrip("\n").split("\t") + [""] * 8)[:8]
        rows[(kind, owner, name, desc)] = named
        tags[tag] += 1
        if tag not in TAGS:
            problems.append(f"{b}: {owner}.{name}{desc} tagged {tag!r}")
        if PLACE.search(named):
            problems.append(f"{b}: placeholder {owner}.{name}{desc} -> {named}")
        synthetic = False
        if kind == "FIELD":
            synthetic = any(f.name == name and f.desc == desc and f.access & ACC_SYNTHETIC for f in J.classes[owner].fields)
        elif kind == "METHOD":
            synthetic = bool(J.methods[(owner, name, desc)].access & ACC_SYNTHETIC)
        if not synthetic and "$SwitchMap$" not in named and "anonymous" not in note and "switch-map" not in note:
            by_lineage[lid][named].append(b)
    for c in J.classes.values():
        if ("CLASS", c.name, "", "") not in rows:
            problems.append(f"{b}: class {c.name} has no mapping")
        seen = Counter()
        for f in c.fields:
            n = rows.get(("FIELD", c.name, f.name, f.desc))
            if n is None:
                problems.append(f"{b}: field {c.name}.{f.name}:{f.desc} has no mapping")
            seen[("f", n)] += 1
        for m in c.methods:
            n = rows.get(("METHOD", c.name, m.name, m.desc))
            if n is None and not m.name.startswith("<"):
                problems.append(f"{b}: method {c.name}.{m.name}{m.desc} has no mapping")
            elif n is not None:
                seen[("m", n, m.desc)] += 1
        for k, v in seen.items():
            if v > 1 and k[1] is not None:
                problems.append(f"{b}: {c.name}: {v} members named {k[1]}")
for lid, ns in by_lineage.items():
    if len(ns) > 1:
        problems.append(f"lineage {lid} has names " + ", ".join(f"{n} ({len(v)} builds, e.g. {v[0]})" for n, v in ns.items()))
rep = [l for l in open(os.path.join(ROOT, "work", "emit_report.txt"), encoding="utf-8").read().splitlines() if l.strip()]
problems += ["emit: " + l for l in rep]
print(f"builds {len(builds)} ({sum(b.startswith('client') for b in builds)} client, {sum(b.startswith('server') for b in builds)} server), "
      f"jar sha1 checked {checked_sha}, rows {sum(tags.values())} {dict(tags)}, lineages {len(by_lineage)}, problems {len(problems)}")
for p in problems[:int(sys.argv[1]) if len(sys.argv) > 1 else 40]:
    print("  " + p[:260])
sys.exit(bool(problems))
