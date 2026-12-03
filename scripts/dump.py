"""Dump class/method bytecode. Usage: dump.py <side:id> <class> [methodname[desc]] [-s]  (-s = summary only)"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import match_pair

def show_method(c, m, out):
    out.append(f"  {m.access:#06x} {m.name}{m.desc}" + (f"  sig={m.signature}" if m.signature else ""))
    for i, (op, arg) in enumerate(m.code or ()):
        out.append(f"      {i:4} {op} {'' if arg is None else arg}")

def main():
    J = match_pair.load(sys.argv[1])
    c = J.classes[sys.argv[2]]
    sel = sys.argv[3] if len(sys.argv) > 3 and not sys.argv[3].startswith("-") else None
    summ = "-s" in sys.argv
    out = [f"class {c.name} extends {c.super} implements {c.interfaces} access={c.access:#x}" + (f" sig={c.signature}" if c.signature else "")]
    for f in (c.fields if not sel else []):
        out.append(f"  F {f.access:#06x} {f.name}:{f.desc}" + (f" = {f.const}" if f.const else "") + (f" sig={f.signature}" if f.signature else ""))
    for m in c.methods:
        if sel and not (m.name + m.desc).startswith(sel):
            continue
        if summ:
            out.append(f"  M {m.access:#06x} {m.name}{m.desc} [{len(m.code or ())}]")
        else:
            show_method(c, m, out)
    print("\n".join(out))

main()
