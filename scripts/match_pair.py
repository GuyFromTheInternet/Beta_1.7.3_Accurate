"""Match two builds and write work/matches/<A>__<B>.json. Usage: match_pair.py <sideA:id> <sideB:id>"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import classfile, matcher, anchorlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_jar_cache = {}


def jar_path(ref):
    side, bid = ref.split(":", 1)
    if side == "dev":
        b = json.load(open(os.path.join(ROOT, "builds.json")))
        return os.path.join(ROOT, b["dev"]["path"])
    return os.path.join(ROOT, "jars", side, bid + ".jar")


def load(ref):
    if ref not in _jar_cache:
        classes, _ = classfile.read_jar(jar_path(ref))
        _jar_cache[ref] = matcher.Jar(ref, classes)
    return _jar_cache[ref]


def fname(a, b):
    return f"{a.replace(':', '_')}__{b.replace(':', '_')}"


def run(a, b, verbose=True):
    t = time.time()
    A, B = load(a), load(b)
    man = []
    mp = os.path.join(ROOT, "matches", "manual", fname(a, b) + ".txt")
    if os.path.exists(mp):
        man = [l.split("#")[0].strip() for l in open(mp, encoding="utf-8")]
    log = (lambda *x: print(*x, flush=True)) if verbose else None
    M = matcher.Matcher(A, B, man, log).run()
    anchors = anchorlib.anchor_lines(M)
    if anchors:         # registered ids/names prove identity: match again with those pairs fixed
        print(f"  {a} -> {b}: anchors corrected: " + "; ".join(x[7:] for x in anchors), flush=True)
        M = matcher.Matcher(A, B, man + anchors, log).run()
    res = M.result()
    os.makedirs(os.path.join(ROOT, "work", "matches"), exist_ok=True)
    json.dump(res, open(os.path.join(ROOT, "work", "matches", fname(a, b) + ".json"), "w"), indent=0)
    u = res["unmatched"]
    print(f"{a} -> {b}: classes {len(res['classes'])} (unmatched A {len(u['A_classes'])} B {len(u['B_classes'])}), "
          f"methods {len(res['methods'])} (uA {len(u['A_methods'])} uB {len(u['B_methods'])}), "
          f"fields {len(res['fields'])} (uA {len(u['A_fields'])} uB {len(u['B_fields'])})  {time.time() - t:.1f}s", flush=True)
    return res


if __name__ == "__main__":
    run(sys.argv[1], sys.argv[2])
