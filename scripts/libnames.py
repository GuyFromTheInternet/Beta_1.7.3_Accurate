"""Names for third-party libraries that Mojang obfuscated into the game (Argo JSON, b1.5+).

Each library in builds.json "libraries" is matched by behaviour (the normal matcher) against the first build that
bundles it. Matched classes/members get the library's own names: tag inferred (official is only for the dev jar), with the library jar in the note.
Output: work/library_names.tsv (node key <TAB> name <TAB> note), read by names.py.
"""
import json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import classfile, matcher, match_pair


def main():
    libs = json.load(open(os.path.join(ROOT, "builds.json"))).get("libraries", [])
    out = []
    for lib in libs:
        path = os.path.join(ROOT, lib["path"])
        classes, _ = classfile.read_jar(path)
        A = matcher.Jar(lib["id"], classes)
        b = lib["match"]
        B = match_pair.load(b)
        man = []
        mp = os.path.join(ROOT, "matches", "manual", f"{lib['id']}__{b.replace(':', '_')}.txt")
        if os.path.exists(mp):
            man = [l.split("#")[0].strip() for l in open(mp, encoding="utf-8")]
        M = matcher.Matcher(A, B, man, None).run()
        r = M.result()
        note = os.path.basename(lib["path"])
        n = {"c": 0, "m": 0, "f": 0}
        for a, bb, why, sc in r["classes"]:
            if "-x" in why:
                continue
            out.append((f"{b}|c|{bb}", a, note))
            n["c"] += 1
        for a, bb, why, sc in r["methods"]:
            if "-x" in why:
                continue
            ka = matcher.parse_mkey(a)
            if ka[1].startswith("<"):
                continue
            out.append((f"{b}|m|{bb}", ka[1], note))
            n["m"] += 1
        for a, bb, why, sc in r["fields"]:
            if "-x" in why:
                continue
            out.append((f"{b}|f|{bb}", matcher.parse_fkey(a)[1], note))
            n["f"] += 1
        print(f"library {lib['id']} -> {b}: {n['c']} classes, {n['m']} methods, {n['f']} fields")
    with open(os.path.join(ROOT, "work", "library_names.tsv"), "w", encoding="utf-8") as f:
        for k, nm, note in sorted(out):
            f.write(f"{k}\t{nm}\t{note}\n")


if __name__ == "__main__":
    main()
