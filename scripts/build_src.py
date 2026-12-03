"""Remap, decompile and recompile one build.  usage: build_src.py <side:build> [--no-decompile]

  work/remapped/<side>-<build>.jar      remapped jar (game classes + resources)
  work/build/<side>-bundled-libs.jar    third-party classes bundled in the jar (paulscode, jorbis), unmodified
  src/<side>/                           decompiled sources (after patches/<side>/*.patch)
  build/<side>/classes                  recompiled classes (+ resources)
"""
import glob, json, os, shutil, subprocess, sys, zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import extras

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASM = ["asm", "asm-tree", "asm-commons", "asm-util", "asm-analysis"]
ASM_CP = ";".join(os.path.join(ROOT, "tools", f"{a}-9.7.1.jar") for a in ASM)
VF = os.path.join(ROOT, "tools", "vineflower-1.12.0.jar")
LIB_PREFIX = ("paulscode/", "com/jcraft/")
VF_OPTS = ["--log-level=warn", "--pattern-matching=false", "--override-annotation=false", "--indent-string=    ",
           "--new-line-separator=true", "--decompile-generics=true", "--remove-synthetic=true", "--remove-bridge=true",
           "--ternary-constant-simplification=false"]


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode != 0:
        print(r.stdout[-3000:], r.stderr[-3000:])
        raise SystemExit(f"command failed: {cmd[:3]}")
    return r


def javabin():
    out = os.path.join(ROOT, "work", "javabin")
    src = os.path.join(ROOT, "scripts", "java", "Remap.java")
    cls = os.path.join(out, "Remap.class")
    if not os.path.exists(cls) or os.path.getmtime(cls) < os.path.getmtime(src):
        os.makedirs(out, exist_ok=True)
        run(["javac", "-d", out, "-cp", ASM_CP, src])
    return out + ";" + ASM_CP


def main():
    b = sys.argv[1]
    side, bid = b.split(":", 1)
    tag = f"{side}-{bid}"
    extras.main(b)
    os.makedirs(os.path.join(ROOT, "work", "remapped"), exist_ok=True)
    orig = os.path.join(ROOT, "jars", side, bid + ".jar")
    remapped = os.path.join(ROOT, "work", "remapped", tag + ".jar")
    run(["java", "-cp", javabin(), "Remap", orig, os.path.join(ROOT, "mappings", side, bid + ".tsv"), remapped,
         os.path.join(ROOT, "work", "extras", tag + ".tsv")])

    # split: game classes to decompile; bundled third-party classes kept as original bytes
    bdir = os.path.join(ROOT, "work", "build")
    os.makedirs(bdir, exist_ok=True)
    game = os.path.join(bdir, tag + "-game.jar")
    bundled = os.path.join(bdir, f"{side}-bundled-libs.jar")
    with zipfile.ZipFile(remapped) as zin, zipfile.ZipFile(game, "w", zipfile.ZIP_DEFLATED) as zg:
        for n in zin.namelist():
            if n.endswith(".class") and not n.startswith(LIB_PREFIX):
                zg.writestr(n, zin.read(n))
    with zipfile.ZipFile(remapped) as zin, zipfile.ZipFile(bundled, "w", zipfile.ZIP_DEFLATED) as zb:
        for n in zin.namelist():
            if n.endswith(".class") and n.startswith(LIB_PREFIX):
                zb.writestr(n, zin.read(n))
    if "--no-decompile" in sys.argv:
        return

    libs = sorted(glob.glob(os.path.join(ROOT, "libs", "*.jar")))
    src = os.path.join(ROOT, "src", side)
    shutil.rmtree(src, ignore_errors=True)
    if any(fs for _, _, fs in os.walk(src)):
        sys.exit(f"could not clear {src}: files are in use")  # empty folders left by a lock are harmless
    os.makedirs(src, exist_ok=True)
    run(["java", "-Xmx2g", "-jar", VF] + VF_OPTS + [f"-e={l}" for l in libs + [bundled]] + [game, src])

    if "--unpatched" in sys.argv:       # for make_patches.py
        return

    # patches (unified diffs, applied with git apply for portability)
    pdir = os.path.join(ROOT, "patches", side)
    for p in sorted(glob.glob(os.path.join(pdir, "*.patch"))):
        r = subprocess.run(["git", "-c", "core.autocrlf=false", "apply", "--whitespace=nowarn", "--directory=src/" + side, p], cwd=ROOT, capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit(f"PATCH FAILED {os.path.basename(p)} {r.stderr[:2000]}")

    # names for parameters and local variables (names/locals/<side>.tsv); work/raw keeps the source as it was before
    raw = os.path.join(ROOT, "work", "raw", side)
    shutil.rmtree(raw, ignore_errors=True)
    shutil.copytree(src, raw)
    list_locals(raw, raw + ".tsv", libs + [bundled])
    if "--raw" in sys.argv:             # for localnames.py
        return
    apply_locals(side, raw, src)

    if compile_src(side, tag, libs + [bundled], orig):
        sys.exit(1)


def list_locals(src, tsv, cp, lenient=False):
    """Run Locals.java: every variable of the source tree with its positions."""
    out = os.path.join(ROOT, "work", "javabin")
    java, cls = os.path.join(ROOT, "scripts", "java", "Locals.java"), os.path.join(out, "Locals.class")
    if not os.path.exists(cls) or os.path.getmtime(cls) < os.path.getmtime(java):
        os.makedirs(out, exist_ok=True)
        run(["javac", "-d", out, java])
    r = run(["java", "-Xmx2g", "-cp", out, "Locals", src, tsv, ";".join(cp)] + (["lenient"] if lenient else []))
    print("locals:", r.stdout.strip())


def apply_locals(side, raw, src):
    """Write the names of names/locals/<side>.tsv into src. Every variable must have exactly one row."""
    import bodies, localnames
    texts, meths = bodies.java_tree(raw, raw + ".tsv")
    rows = {}
    for l in open(os.path.join(ROOT, "names", "locals", side + ".tsv"), encoding="utf-8"):
        if not l.startswith("#"):
            r = l.rstrip("\n").split("\t")
            rows[tuple(r[:4])] = r[4]
    key = localnames.keys(meths)
    edits, missing = {}, []
    for m in meths:
        for v in m.vars:
            n = rows.pop((*key[m.id], "%d:%s" % (v.index, v.name)), None)
            if not n:
                missing.append("%s.%s %s" % (*key[m.id][:2], v.name))
            elif n != v.name:
                edits.setdefault(m.file, []).extend((p, len(v.name), n) for p in [v.decl] + v.uses)
    if missing or rows:
        sys.exit(f"{side}: {len(missing)} variables without a name {missing[:5]}, {len(rows)} rows without a variable {list(rows)[:3]}; run localnames.py")
    for f, es in edits.items():
        t, out, at = texts[f], [], 0
        for p, ln, n in sorted(es):
            out += [t[at:p], n]
            at = p + ln
        open(os.path.join(src, f), "w", encoding="utf-8", newline="").write("".join(out) + t[at:])
    print(f"{side}: {sum(len(m.vars) for m in meths)} variables named")


def compile_src(side, tag, cp, orig):
    src = os.path.join(ROOT, "src", side)
    out = os.path.join(ROOT, "build", side, "classes")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    files = [os.path.join(d, f) for d, _, fs in os.walk(src) for f in fs if f.endswith(".java")]
    lst = os.path.join(ROOT, "work", "build", tag + "-sources.txt")
    with open(lst, "w") as f:
        f.write("\n".join('"' + x.replace("\\", "/") + '"' for x in files))
    r = subprocess.run(["javac", "-nowarn", "-encoding", "UTF-8", "--release", "8", "-Xmaxerrs", "100000",
                        "-cp", ";".join(cp), "-d", out, "@" + lst], capture_output=True, text=True)
    log = os.path.join(ROOT, "work", "build", tag + "-javac.log")
    open(log, "w").write(r.stdout + r.stderr)
    errs = sum(1 for l in (r.stdout + r.stderr).splitlines() if ": error:" in l)
    print(f"javac: {errs} errors ({len(files)} files) -> {log}")
    # resources from the original jar (non-class, non-META-INF)
    with zipfile.ZipFile(orig) as z:
        for n in z.namelist():
            if not n.endswith((".class", "/")) and not n.startswith("META-INF/"):
                p = os.path.join(out, n)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                open(p, "wb").write(z.read(n))
    return errs


if __name__ == "__main__":
    main()
