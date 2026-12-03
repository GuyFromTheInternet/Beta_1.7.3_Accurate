"""Run every matching edge defined in builds.json (client chain, server chain, server<->client pairs)."""
import json, os, sys
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import match_pair

ROOT = match_pair.ROOT


def edges():
    b = json.load(open(os.path.join(ROOT, "builds.json")))
    out = []
    for e in b["client"]:
        p = e.get("prev")
        out.append(("dev:dev" if p == "dev" else f"client:{p}", f"client:{e['id']}"))
    # the dev jar against every later client: members ProGuard stripped from b1.2_02 (unused there) that later
    # builds use again. lineage.py only accepts these for dev nodes with no public counterpart.
    for e in b["client"]:
        if e.get("prev") not in (None, "dev") and e["id"] != "b1.2_02-launcher":
            out.append(("dev:dev", f"client:{e['id']}"))
    for e in b["server"]:
        out.append(("dev:dev", f"server:{e['id']}"))
    for e in b["server"]:
        if e.get("prev"):
            out.append((f"server:{e['prev']}", f"server:{e['id']}"))
        if e.get("pair"):
            out.append((f"client:{e['pair']}", f"server:{e['id']}"))
    return out


def one(ab):
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        match_pair.run(ab[0], ab[1], verbose=False)
    return buf.getvalue().strip()


if __name__ == "__main__":
    E = edges()
    if len(sys.argv) > 1:
        E = [e for e in E if any(s in e[0] + " " + e[1] for s in sys.argv[1:])]
    with ProcessPoolExecutor(max_workers=8) as ex:
        for line in ex.map(one, E):
            print(line, flush=True)
