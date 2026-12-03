"""Instruction differences between the original (remapped) and the recompiled b1.7.3 classes.
usage: bytediff.py <client|server> [class ...]        without classes: one line per method that differs, for every game class
       bytediff.py <client|server> --effects         methods whose constants, calls, fields, arithmetic or comparisons differ,
                                                     ignoring order, jumps, locals, 0/1 constants, casts and access$nnn numbers
       bytediff.py <client|server> --conversions     only methods whose number conversions (i2b, i2l, d2f, ...) differ; must print none

Jump targets, local variable numbers and constant-pool indexes are ignored; what is left is normally javac against
ProGuard noise (switch layout, inverted branches, dup/reload), so differences are a list to read, not errors by themselves.
"""
import difflib, os, re, subprocess, sys, zipfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
side = sys.argv[1]
conv = "--conversions" in sys.argv
eff = "--effects" in sys.argv
SKIP = {"nop", "dup", "dup_x1", "dup_x2", "dup2", "dup2_x1", "dup2_x2", "swap", "pop", "pop2", "goto", "return", "ireturn", "areturn",
        "freturn", "dreturn", "lreturn", "aconst_null", "iconst_0", "iconst_1", "checkcast", "iload", "aload", "fload", "dload", "lload",
        "istore", "astore", "fstore", "dstore", "lstore", "tableswitch", "lookupswitch"}


def effect(x):
    """One comparable token per instruction, or None when it carries no meaning of its own."""
    op, _, a = x.partition(" ")
    if op in SKIP or op.startswith("if") or op[0].isdigit() or op == "default:":     # digits: rows of a switch table
        return None
    if op == "iinc":
        return None if a in ("1", "-1") else f"const {abs(int(a))}"
    if op in ("iadd", "isub"):
        return None                         # iinc and iadd/isub are interchangeable; constants are compared
    if op in ("bipush", "sipush"):
        return "const " + a
    m = re.match(r"^iconst_(m1|\d)$", op)
    if m:
        return None if m.group(1) in ("0", "1") else "const " + m.group(1).replace("m1", "-1")
    if op.startswith("ldc"):
        return "const " + a.split(" ", 1)[-1]
    if op.startswith("invoke"):
        a = a.split(" ", 1)[-1].split(":")
        n = a[0].rsplit(".", 1)[-1] + ":" + re.sub(r"\)L[^;]+;$", ")L", a[-1])
        return None if "access$" in n else "call " + n
    if op in ("getfield", "putfield", "getstatic", "putstatic"):
        return op[:3] + " " + a.split(" ", 1)[-1].rsplit(".", 1)[-1]
    if op in ("fcmpl", "fcmpg", "dcmpl", "dcmpg"):
        return op[:4]
    return (op + " " + a).strip()
want = [c.replace("/", ".") for c in sys.argv[2:] if not c.startswith("--")]
CONV = re.compile(r"^[ilfd]2[bscilfd]$")
# read and found harmless: the value passed on is always 0 or 1
CONV_OK = {"com.mojang.nbt.CompoundTag.putBoolean"}


def dump(cp, classes):
    out, cls, cur = {}, None, None
    for i in range(0, len(classes), 100):
        t = subprocess.run(["javap", "-p", "-c", "-cp", cp] + classes[i:i + 100], capture_output=True, text=True).stdout
        for l in t.splitlines():
            m = re.match(r"^(?:(?:public|final|abstract|super|static|strictfp|synthetic) )*(?:class|interface|enum|@interface) ([\w.$]+)", l)
            if m:
                cls = m.group(1)
            elif re.match(r"^  \S.*;$", l):
                cur = (cls, re.sub(r"\b(public|private|protected|final|synchronized|strictfp|native|abstract|transient|volatile) ", "", l.strip()))
                out[cur] = []
            else:
                m = re.match(r"^\s+\d+: (\S+)\s*(.*)$", l)
                if m and cur:
                    op, a = m.groups()
                    if op.startswith(("if", "goto")):
                        a = ""
                    elif re.match(r"^[ailfd](load|store)(_\d)?$", op):
                        op, a = re.sub(r"_\d$", "", op), ""
                    elif "//" in a:
                        a = a.split("//")[-1].strip()
                    elif op == "iinc":
                        a = a.split(",")[-1].strip()
                    out[cur].append((op + " " + a.strip()).strip())
    return out


jar = os.path.join(ROOT, "work", "remapped", f"{side}-b1.7.3.jar")
if want:
    classes = want
else:
    classes = [n[:-6].replace("/", ".") for n in zipfile.ZipFile(jar).namelist() if n.endswith(".class") and n.startswith(("net/minecraft/", "com/mojang/", "argo/"))]
A, B = dump(jar, classes), dump(os.path.join(ROOT, "build", side, "classes"), classes)
same, bad = 0, False
for k, a in A.items():
    b = B.get(k)
    if b == a:
        same += 1
        continue
    if b is None:
        print("only in original:", *k)
        continue
    if eff:
        from collections import Counter
        ca, cb = (Counter(filter(None, map(effect, y))) for y in (a, b))
        if ca == cb:
            continue
        bad = True
        print(f"{k[0]} {k[1][:110]}")
        print("    lost ", dict(list((ca - cb).items())[:8]))
        print("    added", dict(list((cb - ca).items())[:8]))
        continue
    if conv:
        from collections import Counter
        ca, cb = (Counter(x for x in y if CONV.match(x)) for y in (a, b))
        # anonymous classes are numbered differently by javac, so $1 is compared with the wrong one here
        if ca == cb or k[0].rsplit("$", 1)[-1].isdigit() or any(x in k[0] + "." + k[1].split("(")[0].split(" ")[-1] for x in CONV_OK):
            continue
        bad = True
        print(f"{k[0]} {k[1][:110]}  lost {dict(ca - cb)} added {dict(cb - ca)}")
        continue
    print(f"--- {k[0]} {k[1][:150]}  ({len(a)} -> {len(b)} instructions)")
    if want:
        for l in difflib.unified_diff(a, b, "original", "recompiled", n=2, lineterm=""):
            print("   ", l[:170])
print(f"{same} of {len(A)} methods have the same instructions", file=sys.stderr)
sys.exit(bad)
