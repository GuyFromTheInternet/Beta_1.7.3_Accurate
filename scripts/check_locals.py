"""Prove that naming the variables changed nothing else. usage: check_locals.py <client|server>

1. every variable has a name that is not varN, and every row of names/locals has a note unless it is official
2. the official parameter names in the source are those of the dev jar's own variable tables
3. work/raw/<side> (unnamed) and src/<side> (named) are compiled without debug information: every class file must be the same.
   The only difference allowed is the name of the fields javac makes for captured variables (val$<variable>).
"""
import glob, os, re, shutil, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import params

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def compile_tree(src, out, cp):
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    lst = out + "-files.txt"
    with open(lst, "w") as f:
        f.write("\n".join('"' + os.path.join(d, x).replace("\\", "/") + '"' for d, ds, fs in os.walk(src) for x in sorted(fs) if x.endswith(".java")))
    r = subprocess.run(["javac", "-g:none", "-nowarn", "-encoding", "UTF-8", "--release", "8", "-cp", ";".join(cp), "-d", out, "@" + lst], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"{src} does not compile:\n{r.stderr[-2000:]}")


def normal(data):
    """The class file with every constant val$name replaced by val$<number in order of appearance>."""
    u2 = lambda p: int.from_bytes(data[p:p + 2], "big")
    out, p, i, n, k = [data[:10]], 10, 1, u2(8), 0
    while i < n:
        t = data[p]
        if t == 1:
            s = data[p + 3:p + 3 + u2(p + 1)]
            q = p + 3 + len(s)
            if s.startswith(b"val$"):
                k += 1
                s = b"val$%d" % k
            out.append(b"\x01" + len(s).to_bytes(2, "big") + s)
        else:
            q = p + {3: 5, 4: 5, 5: 9, 6: 9, 7: 3, 8: 3, 9: 5, 10: 5, 11: 5, 12: 5, 15: 4, 16: 3, 18: 5}[t]
            out.append(data[p:q])
            i += t in (5, 6)
        p = q
        i += 1
    return b"".join(out) + data[p:]


def main():
    side = sys.argv[1]
    bad, n, tags, by = [], 0, {}, {}
    for l in open(os.path.join(ROOT, "names", "locals", side + ".tsv"), encoding="utf-8"):
        if l.startswith("#"):
            continue
        r = l.rstrip("\n").split("\t")
        n += 1
        tags[r[5]] = tags.get(r[5], 0) + 1
        by.setdefault(tuple(r[:3]), []).append((r[4], r[5]))
        if not re.fullmatch(r"[A-Za-z_]\w*", r[4]) or re.fullmatch(r"var\d+(x\d*)?", r[4]) or r[5] not in ("official", "pe", "inferred") or not r[6]:
            bad.append("no name, tag or note: " + " ".join(r[:5]))
    dp, off = params.dev_params(), 0
    for k, ns in by.items():
        if k in dp:
            got = [x[0] for x in ns[:len(dp[k])]]
            off += 1
            if got != dp[k]:
                bad.append(f"{k[0]}.{k[1]}: parameters {got}, dev jar {dp[k]}")
    libs = sorted(glob.glob(os.path.join(ROOT, "libs", "*.jar"))) + [os.path.join(ROOT, "work", "build", side + "-bundled-libs.jar")]
    a, b = (os.path.join(ROOT, "work", "build", side + x) for x in ("-raw", "-named"))
    compile_tree(os.path.join(ROOT, "work", "raw", side), a, libs)
    compile_tree(os.path.join(ROOT, "src", side), b, libs)
    files = lambda t: {os.path.relpath(os.path.join(d, f), t) for d, _, fs in os.walk(t) for f in fs}
    fa, fb = files(a), files(b)
    if fa != fb:
        bad.append(f"different class files: {sorted(fa ^ fb)[:5]}")
    same = 0
    for f in sorted(fa & fb):
        x, y = (open(os.path.join(t, f), "rb").read() for t in (a, b))
        if x == y or normal(x) == normal(y):
            same += 1
        else:
            bad.append("bytecode differs: " + f)
    left = sum(len(re.findall(r"\bvar\d+(?:x\d*)?\b", open(os.path.join(d, f), encoding="utf-8").read()))
               for d, _, fs in os.walk(os.path.join(ROOT, "src", side)) for f in fs if f.endswith(".java"))
    if left:
        bad.append(f"{left} varN left in src/{side}")
    for x in bad[:40]:
        print(x)
    print(f"{side}: {n} variables {tags}, {off} methods with the dev jar's parameter names, {same} of {len(fa)} classes identical, problems {len(bad)}")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
