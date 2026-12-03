"""Regenerate everything from the inputs and run every check. usage: regenerate.py [--no-fetch] [--no-run] [--no-fork]

Inputs (kept in the project): builds.json, the dev jar, names/*.tsv, names/locals/, names/enum_exceptions.txt (optional),
matches/manual/, patches/, scripts/. Everything else is produced here:
  jars/ libs/ tools/   downloads (Omniarchive vault, Mojang, Maven), jars/sha1.json
  work/                matches, lineages, names, caches, logs
  mappings/            <side>/<build>.tsv and .tiny for all 45 builds
  src/ build/          decompiled b1.7.3 client and server, recompiled classes
The names need the Pocket Edition source only for the two steps that check names against it; they are skipped with a message
when that folder is missing.
  ../RetroMCP/data/    data of the RetroMCP fork (export_retromcp.py), when the fork is next to this project
Stops at the first step that fails. --no-fetch uses the jars already there; --no-run leaves out the game start tests;
--no-fork leaves out the fork's data.
"""
import os, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PE = r"D:\Downoloads\Pocket\reference\Original-Pe"
FORK = os.path.join(os.path.dirname(ROOT), "RetroMCP")      # the RetroMCP fork, if it is next to this project
S = os.path.join(ROOT, "scripts")

STEPS = [
    ("download builds, libraries and tools", "fetch.py", []),
    ("match all builds", "match_all.py", []),
    ("library names", "libnames.py", []),
    ("lineages", "lineage.py", []),
    ("names", "names.py", []),
    ("mappings for every build", "emit.py", []),
    ("check mappings", "verify.py", []),
    ("check registrations", "anchors.py", []),
    ("check enum constants", "check_enums.py", []),
    ("check name evidence", "audit_names.py", ["--check"]),
    ("decompile and compile client", "build_src.py", ["client:b1.7.3"]),
    ("decompile and compile server", "build_src.py", ["server:b1.7.3"]),
    ("check names of variables", "localnames.py", ["--check"]),
    ("check method names by code", "check_bodies.py", ["--check"]),
    ("check that naming the client's variables changed no bytecode", "check_locals.py", ["client"]),
    ("check that naming the server's variables changed no bytecode", "check_locals.py", ["server"]),
    ("check client overrides", "check_overrides.py", ["client"]),
    ("check server overrides", "check_overrides.py", ["server"]),
    ("check client anonymous classes", "check_anonymous.py", ["client"]),
    ("check server anonymous classes", "check_anonymous.py", ["server"]),
    ("check client number conversions", "bytediff.py", ["client", "--conversions"]),
    ("check server number conversions", "bytediff.py", ["server", "--conversions"]),
    ("start client into a world and compare with the original, start server", "run_test.py", []),
    ("data for the RetroMCP fork: decompile, patch, recompile and reobfuscate with it", "export_retromcp.py", [FORK]),
]


def main():
    start, done = time.time(), 0
    for title, script, args in STEPS:
        if script == "fetch.py" and "--no-fetch" in sys.argv or script == "run_test.py" and "--no-run" in sys.argv:
            print(f"-- skipped: {title}", flush=True)
            continue
        if script in ("audit_names.py", "localnames.py") and not os.path.isdir(PE):
            print(f"-- skipped: {title} (no {PE})", flush=True)
            continue
        if script == "export_retromcp.py" and ("--no-fork" in sys.argv or not os.path.isdir(FORK)):
            print(f"-- skipped: {title} ({'--no-fork' if '--no-fork' in sys.argv else 'no ' + FORK})", flush=True)
            continue
        t = time.time()
        print(f"== {title}  ({script} {' '.join(args)})", flush=True)
        r = subprocess.run([sys.executable, "-I", os.path.join(S, script)] + args, cwd=ROOT, text=True, capture_output=True,
                           encoding="utf-8", errors="replace")
        lines = [l for l in (r.stdout + r.stderr).splitlines() if l.strip()]
        shown = lines if r.returncode else [l for l in lines if not l.startswith("only in original")][-3:]
        # the last 40 lines alone once hid an earlier failure of the same step
        for l in ([l for l in shown[:-40] if "FAILED" in l or "TIMEOUT" in l] if r.returncode else []) + shown[-40:]:
            print("   " + l[:220])
        if r.returncode:
            print(f"!! FAILED: {title} (exit {r.returncode})")
            sys.exit(1)
        done += 1
        print(f"   ok, {time.time() - t:.0f} s", flush=True)
    print(f"all {done} steps passed in {(time.time() - start) / 60:.1f} min")


if __name__ == "__main__":
    main()
