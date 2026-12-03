"""Run the recompiled b1.7.3 client into a new world, and the recompiled server up to "Done". usage: run_test.py [client|server|multiplayer]

The client test then loads a copy of that world with the original bytecode and with the recompiled classes, at the same place,
and fails when the two screenshots differ (mean pixel difference above 2 of 255): "it started" is not enough.

The multiplayer test joins a server on 127.0.0.1, chats, and picks up items the server drops: recompiled client and server with each
other, and each of them with the original bytecode of the other side.

Uses build/<side>/classes as written by build_src.py (no original game classes on the class path, only bundled third-party
libraries and libs/*.jar). Game folders are work/run/<side>, emptied first; the real .minecraft is never touched.
Writes work/run/client.png (screenshot taken in the world) and work/run/<side>.log. Exit 1 when a side fails.
"""
import glob, os, shutil, struct, subprocess, sys, time, zlib

sys.stdout.reconfigure(errors="replace")       # server logs contain colour codes a console code page may lack

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUN = os.path.join(ROOT, "work", "run")


def classpath(side):
    bundled = os.path.join(ROOT, "work", "build", f"{side}-bundled-libs.jar")
    return [os.path.join(ROOT, "build", side, "classes"), bundled] + sorted(glob.glob(os.path.join(ROOT, "libs", "*.jar")))


def fresh(side):
    d = os.path.join(RUN, side)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    return d


def pixels(path):
    """8-bit RGB pixels of a png written by ImageIO."""
    b = open(path, "rb").read()
    i, idat, w, h = 8, b"", 0, 0
    while i < len(b):
        n, t = struct.unpack(">I4s", b[i:i + 8])
        d = b[i + 8:i + 8 + n]
        if t == b"IHDR":
            w, h, depth, ctype = struct.unpack(">IIBB", d[:10])
            assert (depth, ctype) == (8, 2)
        elif t == b"IDAT":
            idat += d
        i += 12 + n
    raw, out, prev, p = zlib.decompress(idat), bytearray(), bytearray(w * 3), 0
    for _ in range(h):
        f, line = raw[p], bytearray(raw[p + 1:p + 1 + w * 3])
        p += 1 + w * 3
        for x in range(w * 3):
            a, u, c = (line[x - 3] if x >= 3 else 0), prev[x], (prev[x - 3] if x >= 3 else 0)
            if f == 1: line[x] = (line[x] + a) & 255
            elif f == 2: line[x] = (line[x] + u) & 255
            elif f == 3: line[x] = (line[x] + (a + u) // 2) & 255
            elif f == 4:
                q = a + u - c
                pa, pb, pc = abs(q - a), abs(q - u), abs(q - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else u if pb <= pc else c)) & 255
        out += line
        prev = line
    return out


def run_client(cp, name, save=None):
    """Harness in its own game folder work/run/<name>; returns (exit code, log text, screenshot)."""
    d = fresh(name)
    if save:
        shutil.copytree(save, os.path.join(d, ".minecraft", "saves", "harness"))
    shot = os.path.join(RUN, name + ".png")
    if os.path.exists(shot):
        os.remove(shot)
    log = os.path.join(RUN, name + ".log")
    with open(log, "w", encoding="utf-8") as f:
        try:
            code = subprocess.run(["java", "-Xmx1g", "-Djava.library.path=" + os.path.join(ROOT, "libs", "natives"),
                                   "-Duser.home=" + d, "-cp", ";".join(cp), "RunToWorld", shot], cwd=d, env=dict(os.environ, APPDATA=d),
                                  stdout=f, stderr=subprocess.STDOUT, timeout=300).returncode
        except subprocess.TimeoutExpired:
            code = "timeout"
    return code, open(log, encoding="utf-8", errors="replace").read(), shot


def client():
    cp = classpath("client")
    harness = os.path.join(RUN, "harness")
    shutil.rmtree(harness, ignore_errors=True)
    os.makedirs(harness)
    subprocess.run(["javac", "-nowarn", "--release", "8", "-cp", ";".join(cp), "-d", harness,
                    os.path.join(ROOT, "scripts", "java", "RunToWorld.java")], check=True, capture_output=True)
    code, text, shot = run_client([harness] + cp, "client")
    ok = code == 0 and "HARNESS: IN WORLD" in text and os.path.exists(shot)
    print("client:", "in a new world" if ok else f"FAILED (exit {code})", *[l for l in text.splitlines() if "HARNESS" in l][:6], sep="\n  ")
    if not ok:
        return False
    # the same world and place, original bytecode against recompiled classes
    save = os.path.join(RUN, "client", ".minecraft", "saves", "harness")
    orig = [os.path.join(ROOT, "work", "remapped", "client-b1.7.3.jar")] + sorted(glob.glob(os.path.join(ROOT, "libs", "*.jar")))
    c1, t1, s1 = run_client([harness] + orig, "same-original", save)
    c2, t2, s2 = run_client([harness] + cp, "same-recompiled", save)
    if not (c1 == c2 == 0 and os.path.exists(s1) and os.path.exists(s2)):
        print(f"  comparison FAILED to run (exit {c1} and {c2})")
        return False
    a, b = pixels(s1), pixels(s2)
    diff = sum(abs(x - y) for x, y in zip(a, b)) / len(a)
    print(f"  same place, original against recompiled: mean pixel difference {diff:.2f} ->", "OK" if diff <= 2 else "FAILED")
    return diff <= 2


def server():
    d = fresh("server")
    open(os.path.join(d, "server.properties"), "w").write(
        "server-ip=127.0.0.1\nserver-port=25599\nonline-mode=false\nview-distance=4\n")
    log = os.path.join(RUN, "server.log")
    with open(log, "w", encoding="utf-8") as f:
        p = subprocess.Popen(["java", "-Xmx1g", "-cp", ";".join(classpath("server")), "net.minecraft.server.MinecraftServer", "nogui"],
                             cwd=d, stdin=subprocess.PIPE, stdout=f, stderr=subprocess.STDOUT, text=True)
        done = False
        for _ in range(240):
            time.sleep(0.5)
            done = "Done (" in open(log, encoding="utf-8", errors="replace").read()
            if done or p.poll() is not None:
                break
        try:
            p.stdin.write("stop\n")
            p.stdin.flush()
            code = p.wait(60)
        except (OSError, subprocess.TimeoutExpired):
            p.kill()
            code = "killed"
    text = open(log, encoding="utf-8", errors="replace").read()
    ok = done and code == 0 and os.path.exists(os.path.join(d, "world", "level.dat"))
    print("server:", "OK" if ok else f"FAILED (exit {code})", *text.splitlines()[:3], *text.splitlines()[-6:], sep="\n  ")
    return ok


def join(client_kind, server_kind, port):
    """One client joins one server on 127.0.0.1; original = remapped original bytecode."""
    name = f"join-{client_kind}-client-{server_kind}-server"
    d = fresh(name)
    sd, cd = os.path.join(d, "server"), os.path.join(d, "client")
    os.makedirs(sd)
    os.makedirs(cd)
    # online-mode=false: the login never leaves this machine
    open(os.path.join(sd, "server.properties"), "w").write(
        f"server-ip=127.0.0.1\nserver-port={port}\nonline-mode=false\nview-distance=4\nspawn-monsters=false\n")
    libs = sorted(glob.glob(os.path.join(ROOT, "libs", "*.jar")))
    cp = {s: classpath(s) if k == "recompiled" else [os.path.join(ROOT, "work", "remapped", f"{s}-b1.7.3.jar")] + libs
          for s, k in (("client", client_kind), ("server", server_kind))}
    slog, clog, shot = (os.path.join(d, x) for x in ("server.log", "client.log", "client.png"))
    read = lambda f: open(f, encoding="utf-8", errors="replace").read() if os.path.exists(f) else ""
    with open(slog, "w", encoding="utf-8") as sf, open(clog, "w", encoding="utf-8") as cf:
        srv = subprocess.Popen(["java", "-Xmx1g", "-cp", ";".join(cp["server"]), "net.minecraft.server.MinecraftServer", "nogui"],
                               cwd=sd, stdin=subprocess.PIPE, stdout=sf, stderr=subprocess.STDOUT, text=True)
        cli, code = None, "server did not start"
        try:
            t = time.time()
            while "Done (" not in read(slog) and srv.poll() is None and time.time() - t < 120:
                time.sleep(0.5)
            if "Done (" in read(slog):
                cli = subprocess.Popen(["java", "-Xmx1g", "-Djava.library.path=" + os.path.join(ROOT, "libs", "natives"), "-Duser.home=" + cd,
                                        "-cp", ";".join([os.path.join(RUN, "harness")] + cp["client"]), "JoinServer", "127.0.0.1", str(port), shot],
                                       cwd=cd, env=dict(os.environ, APPDATA=cd), stdout=cf, stderr=subprocess.STDOUT)
                t, given = time.time(), False
                while cli.poll() is None and time.time() - t < 150:
                    if not given and "HARNESS: JOINED" in read(clog):
                        srv.stdin.write("give Harness 3 5\n")      # dropped at the player, who has to pick it up
                        srv.stdin.flush()
                        given = True
                    time.sleep(0.5)
                code = cli.poll()
            srv.stdin.write("stop\n")
            srv.stdin.flush()
            srv.wait(60)
        except (OSError, subprocess.TimeoutExpired) as e:
            code = f"{code} ({type(e).__name__})"
        finally:
            for q in (cli, srv):
                if q is not None and q.poll() is None:
                    q.kill()
    st, ct = read(slog), read(clog)
    ok = code == 0 and "logged in with entity id" in st and "<Harness> hello from the harness" in st and "HARNESS: RECEIVED" in ct and os.path.exists(shot)
    print(f"multiplayer, {client_kind} client on {server_kind} server:", "OK" if ok else f"FAILED (exit {code})",
          *[l for l in ct.splitlines() if "HARNESS" in l or "Exception" in l][:6],
          *[l for l in st.splitlines() if "Harness" in l or "Exception" in l][:8], sep="\n  ")
    return ok


def multiplayer():
    harness = os.path.join(RUN, "harness")
    shutil.rmtree(harness, ignore_errors=True)
    os.makedirs(harness)
    subprocess.run(["javac", "-nowarn", "--release", "8", "-cp", ";".join(classpath("client")), "-d", harness,
                    *[os.path.join(ROOT, "scripts", "java", f) for f in ("RunToWorld.java", "JoinServer.java")]], check=True, capture_output=True)
    # against the original as well: a mistake made on both recompiled sides would cancel out
    return all([join("recompiled", "recompiled", 25601), join("recompiled", "original", 25602), join("original", "recompiled", 25603)])


if __name__ == "__main__":
    sides = sys.argv[1:] or ["client", "server", "multiplayer"]
    sys.exit(not all([{"client": client, "server": server, "multiplayer": multiplayer}[s]() for s in sides]))
