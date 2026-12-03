"""Compare the chunks two b1.7.3 saves have in common. usage: compare_worlds.py <save A> <save B>   (folders with region/*.mcr)

Terrain (stone, air, liquids, surface) depends only on the seed and the chunk position; trees, ores and flowers also depend
on the order in which neighbouring chunks were generated, and a few ticks may have run. So per chunk it reports how many of
the 32768 blocks differ, and how many differ when only solid/liquid/air is looked at.
"""
import glob, gzip, os, re, struct, sys, zlib


def nbt(data):
    pos = 0

    def take(fmt):
        nonlocal pos
        v = struct.unpack_from(">" + fmt, data, pos)
        pos += struct.calcsize(">" + fmt)
        return v[0]

    def string():
        nonlocal pos
        n = take("H")
        s = data[pos:pos + n].decode("utf-8", "replace")
        pos += n
        return s

    def payload(t):
        nonlocal pos
        if t in (1, 2, 3, 4, 5, 6):
            return take("bhiqfd"[t - 1])
        if t == 7:
            n = take("i")
            v = data[pos:pos + n]
            pos += n
            return v
        if t == 8:
            return string()
        if t == 9:
            et, n = take("b"), take("i")
            return [payload(et) for _ in range(n)]
        if t == 10:
            o = {}
            while True:
                tt = take("b")
                if tt == 0:
                    return o
                k = string()
                o[k] = payload(tt)
        raise ValueError(t)

    t = take("b")
    string()
    return payload(t)


def chunks(save):
    out = {}
    for f in glob.glob(os.path.join(save, "region", "*.mcr")):
        d = open(f, "rb").read()
        for i in range(1024):
            o = struct.unpack_from(">I", d, i * 4)[0]
            if o == 0:
                continue
            p = (o >> 8) * 4096
            n, kind = struct.unpack_from(">IB", d, p)
            raw = d[p + 5:p + 4 + n]
            lv = nbt(zlib.decompress(raw) if kind == 2 else gzip.decompress(raw))["Level"]
            out[(lv["xPos"], lv["zPos"])] = lv
    return out


def coarse(b):
    return 0 if b in (0, 6, 17, 18, 31, 32, 37, 38, 39, 40, 50, 78, 81, 83, 86) else 1 if b in (8, 9) else 2 if b in (10, 11) else 3


A, B = chunks(sys.argv[1]), chunks(sys.argv[2])
common = sorted(set(A) & set(B))
tot = same = diff = cdiff = 0
worst = []
for k in common:
    a, b = A[k]["Blocks"], B[k]["Blocks"]
    d = sum(x != y for x, y in zip(a, b))
    c = sum(coarse(x) != coarse(y) for x, y in zip(a, b))
    tot += len(a)
    same += d == 0
    diff += d
    cdiff += c
    worst.append((c, d, k, A[k]["TerrainPopulated"], B[k]["TerrainPopulated"]))
print(f"chunks A {len(A)} B {len(B)} common {len(common)}; identical {same}; blocks differing {diff}/{tot}; differing in kind {cdiff}/{tot}")
for c, d, k, pa, pb in sorted(worst, reverse=True)[:6]:
    print(f"  chunk {k}: {d} blocks differ, {c} in kind; populated {pa}/{pb}")
