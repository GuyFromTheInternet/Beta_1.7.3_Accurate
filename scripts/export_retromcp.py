"""Data for the RetroMCP fork: the b1.7.3 mappings with the names of every parameter and local variable.

usage: export_retromcp.py [fork dir]               (default: RetroMCP next to this project)
       export_retromcp.py [fork dir] --check       (write nothing; exit 1 when the files in the fork differ)
       export_retromcp.py [fork dir] --no-patches  (only the mapping files: no fork build, no decompile)

Writes <fork>/data/b1.7.3/:
  client.tiny, server.tiny       Tiny v2, namespaces official -> named. Classes, fields and methods as in
                                 mappings/<side>/b1.7.3.tiny; every parameter (p) and local variable (v) of the verified source
                                 (src/<side>), with its tag and note in a comment.
  client.attributes.tsv, ...     What Tiny v2 has no place for, in the named namespace: generic signatures, inner classes,
                                 enclosing methods, throws lists, and the variable tables (slot, instruction range, type) that go
                                 with the p and v lines.
  version.json                   Mojang's launcher JSON for b1.7.3, with the server jar added.
  client.patch, server.patch     What the fork's decompile needs to compile to the same bytecode as src/<side>.
The decompiler names variables from a variable table. Ours come from src/<side> compiled with -g -parameters and are carried
over to the original bytecode by java/LvtExport.java (see there). Positions are indexes of real instructions, as in tiny v2.

The patches: the fork (its CLI jar, built here with gradlew) decompiles both sides in work/retromcp/ with the files above. Its
source then differs from src/<side> where the decompiler went wrong, and in ways that do not matter (line breaks, casts the
generic types of the variables make unneeded). Each difference in the tokens of a file is a candidate change; a change stays
in the patch only when the file compiles to other bytecode without it. Last, the fork decompiles again with the patches, and
every class of its source must compile to the same bytes as src/<side> (javac -g:none).

Needs build_src.py <side>:b1.7.3 to have run (src/<side>, build/<side>/classes, work/build/<side>-b1.7.3-game.jar, work/extras).
"""
import glob, hashlib, json, os, re, subprocess, sys, urllib.request
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "work", "lvt")
ASM_CP = ";".join(os.path.join(ROOT, "tools", f"{a}-9.7.1.jar") for a in ["asm", "asm-tree", "asm-commons", "asm-util", "asm-analysis"])
MANIFEST = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
HEADER = """# What Tiny v2 has no place for. All names in the named namespace. Written by scripts/export_retromcp.py
#   SIG    c|f|m  owner  name  desc  signature            generic signature (from the dev jar)
#   INNER  inner  outer  simple name  access flags        InnerClasses ("" for an anonymous or local class)
#   ENCL   inner  owner  method  desc                     EnclosingMethod
#   EXC    owner  name  desc  exceptions                  throws list, comma separated
#   LVT    owner  name  desc  lvIndex  startOpIdx  endOpIdx  descriptor  signature
#          one row of the variable table of a method. Its name is on the p line of the tiny file with the same lvIndex, or
#          on the v line with the same lvIndex and startOpIdx (whose lvt-row-index is the number of this row among the
#          method's rows). startOpIdx/endOpIdx count real instructions (labels, frames and line numbers do not count): the
#          variable is in scope from the instruction at startOpIdx up to the one before endOpIdx.
"""


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode:
        sys.exit(f"failed: {' '.join(cmd[:4])}\n{r.stdout[-3000:]}{r.stderr[-3000:]}")
    return r.stdout


def anonymous_renames(side):
    """Anonymous classes as javac numbers them in the decompiled source. The dev jar (and so mappings/) numbers some of them
    in another order: Minecraft$5 is Minecraft$2 once recompiled. The fork gets javac's numbers, so a recompiled class has
    the name the mappings give it and reobfuscation finds it. java/LvtExport.java pairs them by content."""
    r = {}
    for l in open(os.path.join(OUT, side + "-report.txt"), encoding="utf-8"):
        p = l.rstrip("\n").split("\t")
        if p[0] == "paired by content":
            r[p[1][:-len(".class")]] = p[2][:-len(".class")]
    return r


def rename_classes(text, renames):
    """Replaces whole class names (a permutation is fine: all at once)."""
    if not renames:
        return text
    # not inside a longer name; "Minecraft$5$1" (a class in it) follows it
    pat = re.compile(r"(?<![/$\w])L?(" + "|".join(re.escape(k) for k in sorted(renames, key=len, reverse=True)) + r")(?![0-9A-Za-z_])")
    return pat.sub(lambda m: m.group(0)[:len(m.group(0)) - len(m.group(1))] + renames[m.group(1)], text)


def lvt_rows(side):
    """Compile the verified source with debug info and carry its variable tables over to the original bytecode."""
    classes = os.path.join(OUT, side, "classes")
    os.makedirs(classes, exist_ok=True)
    for f in glob.glob(os.path.join(classes, "**", "*.class"), recursive=True):
        os.remove(f)
    src = os.path.join(ROOT, "src", side)
    files = [os.path.join(d, f) for d, _, fs in os.walk(src) for f in fs if f.endswith(".java")]
    lst = os.path.join(OUT, side + "-sources.txt")
    open(lst, "w").write("\n".join('"' + x.replace("\\", "/") + '"' for x in files))
    cp = sorted(glob.glob(os.path.join(ROOT, "libs", "*.jar"))) + [os.path.join(ROOT, "work", "build", side + "-bundled-libs.jar")]
    run(["javac", "-g", "-parameters", "-nowarn", "-encoding", "UTF-8", "--release", "8", "-cp", ";".join(cp), "-d", classes, "@" + lst])
    bin_ = os.path.join(ROOT, "work", "javabin")
    java = os.path.join(ROOT, "scripts", "java", "LvtExport.java")
    if not os.path.exists(os.path.join(bin_, "LvtExport.class")) or os.path.getmtime(os.path.join(bin_, "LvtExport.class")) < os.path.getmtime(java):
        run(["javac", "-nowarn", "-cp", ASM_CP, "-d", bin_, java])
    tsv, report = os.path.join(OUT, side + ".tsv"), os.path.join(OUT, side + "-report.txt")
    print(side + ":", run(["java", "-Xmx3g", "-cp", bin_ + ";" + ASM_CP, "LvtExport", os.path.join(ROOT, "work", "build", f"{side}-b1.7.3-game.jar"),
                           classes, src, tsv, report]).strip())
    rows = defaultdict(list)
    for l in open(tsv, encoding="utf-8"):
        if not l.startswith("#"):
            p = l.rstrip("\n").split("\t")
            rows[tuple(p[:3])].append((int(p[3]), int(p[4]), int(p[5]), p[6], p[7], p[8]))
    return rows


def local_tags(side):
    """names/locals: (owner, method, desc) -> name -> (tag, note)"""
    t = defaultdict(dict)
    for l in open(os.path.join(ROOT, "names", "locals", side + ".tsv"), encoding="utf-8"):
        if not l.startswith("#"):
            p = l.rstrip("\n").split("\t")
            t[tuple(p[:3])].setdefault(p[4], (p[5], p[6]))
    return t


def remap_desc(d, cls):
    out, i = [], 0
    while i < len(d):
        if d[i] == "L":
            j = d.index(";", i)
            out.append("L" + cls.get(d[i + 1:j], d[i + 1:j]) + ";")
            i = j + 1
        else:
            out.append(d[i])
            i += 1
    return "".join(out)


def tiny(side, rows, tags):
    """mappings/<side>/b1.7.3.tiny with namespaces official -> named, its p lines replaced by the variables of the source."""
    lines = open(os.path.join(ROOT, "mappings", side, "b1.7.3.tiny"), encoding="utf-8").read().splitlines()
    assert lines[0] == "tiny\t2\t0\tobf\tnamed", lines[0]
    cls = {}
    for l in lines[1:]:
        if l.startswith("c\t"):
            _, o, n = l.split("\t")
            cls[o] = n
    out, used = ["tiny\t2\t0\tofficial\tnamed"], set()
    counts = defaultdict(int)
    owner, method, skip = None, None, False

    def variables():
        if method is None:
            return
        key = (owner,) + method
        used.add(key)
        table = lvt(rows.get(key, ()))
        for r in sorted(rows.get(key, ()), key=lambda r: (r[1] > 0, r[0], r[1])):
            lv, start, end, name, desc, sig = r
            if name == "this" and lv == 0:
                continue
            tag, note = tags.get(key, {}).get(name, ("", ""))
            if start <= 0:          # a parameter (start -1: of a method without code)
                out.append(f"\t\tp\t{lv}\t\t{name}")
                counts["p"] += 1
            else:
                out.append(f"\t\tv\t{lv}\t{start}\t{table.index(r)}\t\t{name}")   # lvt-row-index: its row among the LVT rows
                counts["v"] += 1
            if tag:
                out.append(f"\t\t\tc\ttag={tag}" + (f"; {note}".replace("\\", "\\\\") if note else ""))

    for l in lines[1:]:
        if skip and l.startswith("\t\t\t"):
            continue
        skip = False
        if l.startswith("\t\tp\t"):       # the parameter names of mappings/: replaced by those of the source
            skip = True
            continue
        if l.startswith("c\t") or l.startswith("\tm\t") or l.startswith("\tf\t"):
            variables()
            method = None
        if l.startswith("c\t"):
            owner = l.split("\t")[2]
        elif l.startswith("\tm\t"):
            _, _, desc, o, n = l.split("\t")
            method = (n, remap_desc(desc, cls))
        out.append(l)
    variables()
    missing = [k for k in rows if k not in used and any(r[3] != "this" for r in rows[k])]
    if missing:
        sys.exit(f"{side}: {len(missing)} methods with variables are not in the tiny file, e.g. {missing[:3]}")
    print(f"{side}: {counts['p']} parameters, {counts['v']} local variables")
    return "\n".join(out) + "\n"


def lvt(rows):
    """The rows of a method's variable table in the attributes file. A v line gives its index there as lvt-row-index:
    without one, readers like mapping-io take two variables of the same slot for one variable."""
    return [r for r in rows if r[1] >= 0 and not (r[3] == "this" and r[0] == 0)]


def attributes(side, rows):
    out = [HEADER.rstrip("\n")]
    kinds = ("SIG", "INNER", "ENCL", "EXC")
    extras = [l.rstrip("\n") for l in open(os.path.join(ROOT, "work", "extras", f"{side}-b1.7.3.tsv"), encoding="utf-8")
              if l.split("\t", 1)[0] in kinds]
    # extras.py writes the inferred signatures in an order that changes from run to run; no key occurs twice
    out += sorted(extras, key=lambda l: (kinds.index(l.split("\t", 1)[0]), l))
    for key in sorted(rows):
        for lv, start, end, name, desc, sig in lvt(rows[key]):
            out.append("\t".join(["LVT", *key, str(lv), str(start), str(end), desc, sig]))
    return "\n".join(out) + "\n"


def version_json():
    """Mojang's JSON for b1.7.3, with the server jar Mojang never listed (same file and URL as fetch.py uses)."""
    cache = os.path.join(OUT, "mojang-b1.7.3.json")
    if not os.path.exists(cache):
        get = lambda u: urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "beta-decomp export"}), timeout=60).read()
        url = {v["id"]: v["url"] for v in json.loads(get(MANIFEST))["versions"]}["b1.7.3"]
        open(cache, "wb").write(get(url))
    v = json.load(open(cache, encoding="utf-8"))
    b = json.load(open(os.path.join(ROOT, "builds.json")))
    srv = next(e for e in b["server"] if e["id"] == "b1.7.3")
    jar = os.path.join(ROOT, "jars", "server", "b1.7.3.jar")
    data = open(jar, "rb").read()
    v["downloads"]["server"] = {"sha1": hashlib.sha1(data).hexdigest(), "size": len(data), "url": b["vault"] + "/" + srv["path"]}
    return json.dumps(v, indent=2) + "\n"


# ---- patches: made with the fork itself ----

WS = os.path.join(ROOT, "work", "retromcp")
TOKEN = re.compile(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|\w+|[^\w\s]')
PROJECT = {"client": "minecraft", "server": "minecraft_server"}


def fork_jar(fork):
    """Builds the fork's CLI jar (quick when nothing changed), and java/ReobfCheck.java."""
    bin_ = os.path.join(ROOT, "work", "javabin")
    run(["javac", "-nowarn", "-cp", ASM_CP, "-d", bin_, os.path.join(ROOT, "scripts", "java", "ReobfCheck.java")])
    gradlew = os.path.join(fork, "gradlew.bat" if os.name == "nt" else "gradlew")
    run([gradlew, ":cli:shadowJar", "-q", "--console=plain"], cwd=fork)
    return os.path.join(fork, "build", "libs", "RetroMCP-CLI-all.jar")


def workspace(files):
    """A RetroMCP workspace with our jars, the libraries of version.json and the data files (patches only if given)."""
    import shutil
    shutil.rmtree(WS, ignore_errors=True)
    os.makedirs(os.path.join(WS, "conf"))
    for f, t in files.items():
        open(os.path.join(WS, "conf", f), "w", encoding="utf-8", newline="\n").write(t)
    os.makedirs(os.path.join(WS, "jars"))
    shutil.copy(os.path.join(ROOT, "jars", "client", "b1.7.3.jar"), os.path.join(WS, "jars", "minecraft.jar"))
    shutil.copy(os.path.join(ROOT, "jars", "server", "b1.7.3.jar"), os.path.join(WS, "jars", "minecraft_server.jar"))
    have = {os.path.basename(p): p for p in glob.glob(os.path.join(ROOT, "libs", "*.jar"))}
    for lib in json.loads(files["version.json"])["libraries"]:
        art = lib.get("downloads", {}).get("artifact")
        if art and os.path.basename(art["path"]) in have:
            dest = os.path.join(WS, "libraries", art["path"])
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy(have[os.path.basename(art["path"])], dest)


def decompile(jar, side):
    """Runs the fork's decompile; returns its compile errors."""
    r = subprocess.run(["java", "-jar", jar, "decompile", side], cwd=WS, capture_output=True, text=True, errors="replace")
    return [l for l in r.stdout.splitlines() if l.startswith("Error on line")]


def tokens(text):
    return [(m.group(), m.start(), m.end()) for m in TOKEN.finditer(text)]


def changes(f, s):
    """The token differences between the fork's source f and ours s, each as (start, end, text) to splice into f."""
    import difflib
    tf, ts = tokens(f), tokens(s)
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, [t[0] for t in tf], [t[0] for t in ts], autojunk=False).get_opcodes():
        if op == "equal":
            continue
        # f's tokens i1..i2 (with the white space after them when they go and nothing replaces them) become s's tokens
        # j1..j2 (with the white space after them when nothing was there: an insertion before f's token i1)
        nxt_f = tf[i2][1] if i2 < len(tf) else len(f)
        nxt_s = ts[j2][1] if j2 < len(ts) else len(s)
        if op == "replace":
            out.append((tf[i1][1], tf[i2 - 1][2], s[ts[j1][1]:ts[j2 - 1][2]]))
        elif op == "delete":
            out.append((tf[i1][1], nxt_f, ""))
        else:
            out.append((nxt_f, nxt_f, s[ts[j1][1]:nxt_s]))
    return out


def unified(a, b, path):
    """A unified diff in the form RetroMCP's createpatch writes. difflib.unified_diff would take frequent lines like "}" for
    junk and remove and add them again."""
    import difflib
    out = []
    for group in difflib.SequenceMatcher(None, a, b, autojunk=False).get_grouped_opcodes(3):
        if not out:
            out += ["--- " + path, "+++ " + path]
        i1, i2, j1, j2 = group[0][1], group[-1][2], group[0][3], group[-1][4]
        out.append(f"@@ -{i1 + 1},{i2 - i1} +{j1 + 1},{j2 - j1} @@")
        for op, a1, a2, b1, b2 in group:
            if op == "equal":
                out += [" " + l for l in a[a1:a2]]
            else:
                out += ["-" + l for l in a[a1:a2]] + ["+" + l for l in b[b1:b2]]
    return out


def splice(f, chosen):
    out, at = [], 0
    for start, end, text in sorted(chosen):
        out += [f[at:start], text]
        at = end
    return "".join(out) + f[at:]


def compile_file(side, rel, text, tmp):
    """javac -g:none of one file against the verified classes; {class file: bytes} or None when it does not compile."""
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(os.path.join(tmp, "out"))
    src = os.path.join(tmp, "src", rel)
    os.makedirs(os.path.dirname(src))
    open(src, "w", encoding="utf-8", newline="\n").write(text)
    cp = [os.path.join(ROOT, "build", side, "classes")] + sorted(glob.glob(os.path.join(ROOT, "libs", "*.jar"))) \
        + [os.path.join(ROOT, "work", "build", side + "-bundled-libs.jar")]
    r = subprocess.run(["javac", "-g:none", "-nowarn", "-encoding", "UTF-8", "--release", "8", "-cp", ";".join(cp), "-d",
                        os.path.join(tmp, "out"), src], capture_output=True, text=True)
    if r.returncode:
        return None
    return {os.path.relpath(p, os.path.join(tmp, "out")): open(p, "rb").read()
            for p in glob.glob(os.path.join(tmp, "out", "**", "*.class"), recursive=True)}


def patch_side(side, jar):
    """Decompiles with the fork and keeps the changes to its source that the bytecode needs. Returns the patch text."""
    errors = decompile(jar, side)
    raw = os.path.join(WS, PROJECT[side], "src_original")
    ours = os.path.join(ROOT, "src", side)
    rels = sorted(os.path.relpath(os.path.join(d, f), ours).replace("\\", "/") for d, _, fs in os.walk(ours) for f in fs if f.endswith(".java"))
    tmp = os.path.join(WS, "javac")
    out, kept, dropped = [], 0, 0
    for rel in rels:
        p = os.path.join(raw, rel)
        if not os.path.exists(p):
            sys.exit(f"{side}: the fork did not write {rel}")
        f, s = open(p, encoding="utf-8").read(), open(os.path.join(ours, rel), encoding="utf-8").read()
        cand = changes(f, s)
        if not cand:
            continue
        want = compile_file(side, rel, s, tmp)
        chosen = list(cand)
        for c in cand:              # leave out every change the bytecode does not need
            trial = [x for x in chosen if x != c]
            if compile_file(side, rel, splice(f, trial), tmp) == want:
                chosen = trial
        dropped += len(cand) - len(chosen)
        kept += len(chosen)
        if chosen:
            t = splice(f, chosen)
            out += unified(f.splitlines(), t.splitlines(), rel)
    print(f"{side}: the fork's decompile had {len(errors)} compile errors; changes to its source: {kept} needed, "
          f"{dropped} left out (the same bytecode without them)")
    return "\n".join(out) + "\n" if out else ""


def verify(side, jar):
    """Decompiles with the patches: no compile error, and every class compiles to the same bytes as src/<side>."""
    import shutil
    errors = decompile(jar, side)
    if errors:
        sys.exit(f"{side}: the fork's decompile with the patches has compile errors: {errors[:3]}")
    trees = {}
    for name, src in (("fork", os.path.join(WS, PROJECT[side], "src")), ("ours", os.path.join(ROOT, "src", side))):
        out = os.path.join(WS, "verify-" + side + "-" + name)
        shutil.rmtree(out, ignore_errors=True)
        os.makedirs(out)
        files = [os.path.join(d, f) for d, _, fs in os.walk(src) for f in fs if f.endswith(".java")]
        lst = os.path.join(WS, f"verify-{side}-{name}.txt")
        open(lst, "w").write("\n".join('"' + x.replace("\\", "/") + '"' for x in files))
        cp = sorted(glob.glob(os.path.join(ROOT, "libs", "*.jar"))) + [os.path.join(ROOT, "work", "build", side + "-bundled-libs.jar")]
        run(["javac", "-g:none", "-nowarn", "-encoding", "UTF-8", "--release", "8", "-cp", ";".join(cp), "-d", out, "@" + lst])
        trees[name] = {os.path.relpath(p, out): open(p, "rb").read() for p in glob.glob(os.path.join(out, "**", "*.class"), recursive=True)}
    a, b = trees["fork"], trees["ours"]
    diff = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
    print(f"{side}: {len(a)} classes from the fork's source, {len(b)} from src/{side}; different: {len(diff)} {diff[:5]}")
    if diff:
        sys.exit(1)

    # reobfuscation of the unchanged source: nothing to put in a build, and every name back to the original jar's
    proj = os.path.join(WS, PROJECT[side])
    reobf(jar, side)
    extracted = glob.glob(os.path.join(proj, "reobf", "**", "*.class"), recursive=True)
    print(f"{side}: reobfuscated, all classes: {reobf_check(side, os.path.join(proj, 'jars', 'reobfuscated.jar'))}; "
          f"classes the unchanged source puts into a build: {len(extracted)}")
    if extracted:
        sys.exit(1)

    # a changed class: its own class and the classes in it go into the build, nothing else. These two have anonymous
    # classes, which go back to the default package while they stay in theirs: javac's package-private access must not stay
    rel = {"client": "net/minecraft/client/Minecraft", "server": "net/minecraft/server/MinecraftServer"}[side]
    p = os.path.join(proj, "src", rel + ".java")
    t = open(p, encoding="utf-8").read()
    at = t.index("\n    public void run() {\n") + len("\n    public void run() {\n")
    t = t[:at] + '        System.out.println("export_retromcp.py: a changed method");\n' + t[at:]
    open(p, "w", encoding="utf-8", newline="\n").write(t)
    rc = subprocess.run(["java", "-jar", jar, "recompile", side], cwd=WS, capture_output=True, text=True, errors="replace")
    if "Error on line" in rc.stdout:
        sys.exit(f"{side}: the changed source does not compile")
    out = reobf(jar, side)
    got = sorted(l.split(" : ")[0] for l in out.splitlines() if " : " in l)
    nest = sorted(os.path.relpath(q, os.path.join(proj, "bin"))[:-6].replace("\\", "/")
                  for q in glob.glob(os.path.join(proj, "bin", os.path.dirname(rel), "*.class"))
                  if os.path.basename(q)[:-6].split("$")[0] == os.path.basename(rel))
    print(f"{side}: after a change to {rel}: the build gets {got}")
    if got != nest:
        sys.exit(f"{side}: expected {nest}")
    print(f"{side}: the original jar with them: {reobf_check(side, os.path.join(proj, 'reobf'))}")


def reobf_check(side, classes):
    """java/ReobfCheck.java: names, members, and access as the JVM checks it, of the original jar with these classes in it"""
    original = os.path.join(WS, "jars", "minecraft.jar" if side == "client" else "minecraft_server.jar")
    r = subprocess.run(["java", "-cp", os.path.join(ROOT, "work", "javabin") + ";" + ASM_CP, "ReobfCheck", original, classes],
                       capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"{side}: ReobfCheck {classes}\n{r.stdout}{r.stderr}")
    return r.stdout.strip()


def reobf(jar, side):
    r = subprocess.run(["java", "-jar", jar, "reobfuscate", side], cwd=WS, capture_output=True, text=True, errors="replace")
    if "Finished successfully" not in r.stdout:
        sys.exit(f"{side}: reobfuscate failed\n{r.stdout[-3000:]}{r.stderr[-3000:]}")
    return r.stdout


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    fork = os.path.abspath(args[0] if args else os.path.join(ROOT, "..", "RetroMCP"))
    dest = os.path.join(fork, "data", "b1.7.3")
    files = {}
    for side in ("client", "server"):
        rows = lvt_rows(side)
        ren = anonymous_renames(side)
        print(f"{side}: {len(ren)} anonymous classes renumbered as javac numbers them in the decompiled source")
        t = tiny(side, rows, local_tags(side))
        files[side + ".tiny"] = "\n".join(rename_classes(l, ren) if l.startswith("c\t") else l for l in t.split("\n"))
        files[side + ".attributes.tsv"] = rename_classes(attributes(side, rows), ren)
    files["version.json"] = version_json()
    if "--no-patches" not in sys.argv:
        jar = fork_jar(fork)
        workspace(files)
        for side in ("client", "server"):
            files[side + ".patch"] = patch_side(side, jar)
        for side in ("client", "server"):
            open(os.path.join(WS, "conf", side + ".patch"), "w", encoding="utf-8", newline="\n").write(files[side + ".patch"])
            verify(side, jar)
    if "--check" in sys.argv:
        bad = [f for f, t in files.items() if not os.path.exists(os.path.join(dest, f)) or open(os.path.join(dest, f), encoding="utf-8", newline="").read() != t]
        print("differ from the fork:", bad or "none")
        sys.exit(1 if bad else 0)
    os.makedirs(dest, exist_ok=True)
    for f, t in files.items():
        open(os.path.join(dest, f), "w", encoding="utf-8", newline="\n").write(t)
    print("wrote", ", ".join(files), "to", dest)


if __name__ == "__main__":
    main()
