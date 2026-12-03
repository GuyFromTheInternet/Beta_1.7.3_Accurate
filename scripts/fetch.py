"""Download every build listed in builds.json, record SHA1s, verify clients against Mojang's manifest,
and fetch the tool jars (ASM) and the LWJGL libraries b1.7.3 needs to run.

Output: jars/<side>/<id>.jar, jars/sha1.json, tools/*.jar, libs/*
"""
import hashlib, json, os, sys, urllib.request, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UA = {"User-Agent": "Mozilla/5.0 (beta-decomp fetch)"}
MANIFEST = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
ASM_VER = "9.7.1"
MAVEN = "https://repo1.maven.org/maven2"


def get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def sha1(data):
    return hashlib.sha1(data).hexdigest()


def fetch_to(url, dest, want_sha1=None):
    if os.path.exists(dest):
        data = open(dest, "rb").read()
        if want_sha1 is None or sha1(data) == want_sha1:
            return data
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    data = get(url)
    if want_sha1 and sha1(data) != want_sha1:
        raise SystemExit(f"SHA1 mismatch for {url}: {sha1(data)} != {want_sha1}")
    with open(dest + ".part", "wb") as f:
        f.write(data)
    os.replace(dest + ".part", dest)
    print("  downloaded", os.path.relpath(dest, ROOT), len(data))
    return data


def main():
    b = json.load(open(os.path.join(ROOT, "builds.json")))
    manifest = json.loads(get(MANIFEST))
    mver = {v["id"]: v["url"] for v in manifest["versions"]}
    sums = {}
    report = []
    for side in ("client", "server"):
        for e in b[side]:
            dest = os.path.join(ROOT, "jars", side, e["id"] + ".jar")
            data = fetch_to(b["vault"] + "/" + e["path"], dest)
            zipfile.ZipFile(dest).testzip()
            s = sha1(data)
            sums[f"{side}/{e['id']}"] = s
            note = ""
            if e.get("mojang"):
                vj = json.loads(get(mver[e["mojang"]]))
                ms = vj["downloads"]["client"]["sha1"]
                note = "mojang-verified" if ms == s else f"DIFFERS from mojang {e['mojang']} ({ms})"
            report.append(f"{side:6} {e['id']:18} {s} {note}")
    dev = os.path.join(ROOT, b["dev"]["path"])
    sums["dev"] = sha1(open(dev, "rb").read())
    json.dump(sums, open(os.path.join(ROOT, "jars", "sha1.json"), "w"), indent=1)
    print("\n".join(report))

    # tools: ASM (remapper / signature handling), Vineflower is fetched the same way
    for art in ("asm", "asm-tree", "asm-commons", "asm-util", "asm-analysis"):
        fetch_to(f"{MAVEN}/org/ow2/asm/{art}/{ASM_VER}/{art}-{ASM_VER}.jar",
                 os.path.join(ROOT, "tools", f"{art}-{ASM_VER}.jar"))
    for lib in json.load(open(os.path.join(ROOT, "builds.json"))).get("libraries", []):
        fetch_to(lib["url"], os.path.join(ROOT, lib["path"]), lib["sha1"])
    fetch_to(f"{MAVEN}/org/vineflower/vineflower/1.12.0/vineflower-1.12.0.jar",
             os.path.join(ROOT, "tools", "vineflower-1.12.0.jar"))

    # runtime libraries for b1.7.3 (from Mojang's version JSON)
    vj = json.loads(get(mver["b1.7.3"]))
    os.makedirs(os.path.join(ROOT, "libs", "natives"), exist_ok=True)
    for lib in vj["libraries"]:
        rules = lib.get("rules")
        if rules:
            ok = False
            for r in rules:
                osn = r.get("os", {}).get("name")
                if osn in (None, "windows"):
                    ok = r["action"] == "allow"
            if not ok:
                continue
        d = lib.get("downloads", {})
        if "artifact" in d:
            a = d["artifact"]
            fetch_to(a["url"], os.path.join(ROOT, "libs", os.path.basename(a["path"])), a["sha1"])
        nat = lib.get("natives", {}).get("windows")
        if nat:
            nat = nat.replace("${arch}", "64")
            c = d["classifiers"][nat]
            p = os.path.join(ROOT, "libs", os.path.basename(c["path"]))
            fetch_to(c["url"], p, c["sha1"])
            with zipfile.ZipFile(p) as z:
                for n in z.namelist():
                    if n.endswith(".dll") and "/" not in n:
                        out = os.path.join(ROOT, "libs", "natives", n)
                        if not os.path.exists(out):
                            open(out, "wb").write(z.read(n))
    print("fetch done")


if __name__ == "__main__":
    main()
