"""Minimal Java class-file reader: constant pool, fields, methods, decoded bytecode, Signature attributes.

Instructions are decoded to tuples (opname, operand) where operand is:
  field insn   -> (owner, name, desc)
  method insn  -> (owner, name, desc)
  type insn    -> class internal name (or array descriptor)
  ldc          -> ('s', str) | ('i', int) | ('f', float) | ('j', long) | ('d', double) | ('c', classname)
  push / iinc / var insn / newarray -> int or tuple of ints
  jumps        -> relative instruction delta sign (+1 forward / -1 backward)
  switch       -> tuple of keys
"""
import struct, zipfile

OPS = {}
_spec = """
0 nop 0;1 aconst_null 0;2 iconst_m1 0;3 iconst_0 0;4 iconst_1 0;5 iconst_2 0;6 iconst_3 0;7 iconst_4 0;8 iconst_5 0;
9 lconst_0 0;10 lconst_1 0;11 fconst_0 0;12 fconst_1 0;13 fconst_2 0;14 dconst_0 0;15 dconst_1 0;16 bipush b;17 sipush s;
18 ldc c1;19 ldc_w c2;20 ldc2_w c2;21 iload v;22 lload v;23 fload v;24 dload v;25 aload v;26 iload_0 0;27 iload_1 0;
28 iload_2 0;29 iload_3 0;30 lload_0 0;31 lload_1 0;32 lload_2 0;33 lload_3 0;34 fload_0 0;35 fload_1 0;36 fload_2 0;
37 fload_3 0;38 dload_0 0;39 dload_1 0;40 dload_2 0;41 dload_3 0;42 aload_0 0;43 aload_1 0;44 aload_2 0;45 aload_3 0;
46 iaload 0;47 laload 0;48 faload 0;49 daload 0;50 aaload 0;51 baload 0;52 caload 0;53 saload 0;54 istore v;55 lstore v;
56 fstore v;57 dstore v;58 astore v;59 istore_0 0;60 istore_1 0;61 istore_2 0;62 istore_3 0;63 lstore_0 0;64 lstore_1 0;
65 lstore_2 0;66 lstore_3 0;67 fstore_0 0;68 fstore_1 0;69 fstore_2 0;70 fstore_3 0;71 dstore_0 0;72 dstore_1 0;
73 dstore_2 0;74 dstore_3 0;75 astore_0 0;76 astore_1 0;77 astore_2 0;78 astore_3 0;79 iastore 0;80 lastore 0;81 fastore 0;
82 dastore 0;83 aastore 0;84 bastore 0;85 castore 0;86 sastore 0;87 pop 0;88 pop2 0;89 dup 0;90 dup_x1 0;91 dup_x2 0;
92 dup2 0;93 dup2_x1 0;94 dup2_x2 0;95 swap 0;96 iadd 0;97 ladd 0;98 fadd 0;99 dadd 0;100 isub 0;101 lsub 0;102 fsub 0;
103 dsub 0;104 imul 0;105 lmul 0;106 fmul 0;107 dmul 0;108 idiv 0;109 ldiv 0;110 fdiv 0;111 ddiv 0;112 irem 0;113 lrem 0;
114 frem 0;115 drem 0;116 ineg 0;117 lneg 0;118 fneg 0;119 dneg 0;120 ishl 0;121 lshl 0;122 ishr 0;123 lshr 0;124 iushr 0;
125 lushr 0;126 iand 0;127 land 0;128 ior 0;129 lor 0;130 ixor 0;131 lxor 0;132 iinc ii;133 i2l 0;134 i2f 0;135 i2d 0;
136 l2i 0;137 l2f 0;138 l2d 0;139 f2i 0;140 f2l 0;141 f2d 0;142 d2i 0;143 d2l 0;144 d2f 0;145 i2b 0;146 i2c 0;147 i2s 0;
148 lcmp 0;149 fcmpl 0;150 fcmpg 0;151 dcmpl 0;152 dcmpg 0;153 ifeq j;154 ifne j;155 iflt j;156 ifge j;157 ifgt j;
158 ifle j;159 if_icmpeq j;160 if_icmpne j;161 if_icmplt j;162 if_icmpge j;163 if_icmpgt j;164 if_icmple j;165 if_acmpeq j;
166 if_acmpne j;167 goto j;168 jsr j;169 ret v;170 tableswitch T;171 lookupswitch L;172 ireturn 0;173 lreturn 0;
174 freturn 0;175 dreturn 0;176 areturn 0;177 return 0;178 getstatic f;179 putstatic f;180 getfield f;181 putfield f;
182 invokevirtual m;183 invokespecial m;184 invokestatic m;185 invokeinterface I;186 invokedynamic D;187 new t;188 newarray b;
189 anewarray t;190 arraylength 0;191 athrow 0;192 checkcast t;193 instanceof t;194 monitorenter 0;195 monitorexit 0;
196 wide W;197 multianewarray M;198 ifnull j;199 ifnonnull j;200 goto_w J;201 jsr_w J
"""
for part in _spec.replace("\n", "").split(";"):
    part = part.strip()
    if part:
        code, name, kind = part.split()
        OPS[int(code)] = (name, kind)

ACC_PUBLIC, ACC_PRIVATE, ACC_PROTECTED, ACC_STATIC, ACC_FINAL = 1, 2, 4, 8, 16
ACC_SYNCHRONIZED, ACC_BRIDGE, ACC_VARARGS, ACC_NATIVE = 0x20, 0x40, 0x80, 0x100
ACC_INTERFACE, ACC_ABSTRACT, ACC_SYNTHETIC, ACC_ENUM = 0x200, 0x400, 0x1000, 0x4000


class Member:
    __slots__ = ("access", "name", "desc", "signature", "code", "const", "exceptions", "owner", "handlers")

    def __init__(self, owner, access, name, desc):
        self.owner, self.access, self.name, self.desc = owner, access, name, desc
        self.signature = None
        self.code = None
        self.const = None
        self.exceptions = ()
        self.handlers = ()

    @property
    def static(self):
        return bool(self.access & ACC_STATIC)

    def key(self):
        return self.name + " " + self.desc


class ClassInfo:
    __slots__ = ("name", "super", "interfaces", "access", "fields", "methods", "signature", "inner", "outer", "version")

    def __init__(self):
        self.fields, self.methods, self.inner = [], [], []
        self.signature = None
        self.outer = None


def _mutf8(b):
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        out, i = [], 0
        while i < len(b):
            c = b[i]
            if c < 0x80:
                out.append(chr(c)); i += 1
            elif c & 0xE0 == 0xC0:
                out.append(chr(((c & 0x1F) << 6) | (b[i + 1] & 0x3F))); i += 2
            else:
                out.append(chr(((c & 0x0F) << 12) | ((b[i + 1] & 0x3F) << 6) | (b[i + 2] & 0x3F))); i += 3
        return "".join(out)


def parse(data, with_code=True):
    u2 = struct.Struct(">H").unpack_from
    u4 = struct.Struct(">I").unpack_from
    if data[:4] != b"\xca\xfe\xba\xbe":
        raise ValueError("not a class")
    minor, major = struct.unpack_from(">HH", data, 4)
    n = u2(data, 8)[0]
    cp = [None] * n
    p = 10
    i = 1
    while i < n:
        tag = data[p]
        if tag == 1:
            ln = u2(data, p + 1)[0]
            cp[i] = (1, _mutf8(data[p + 3:p + 3 + ln])); p += 3 + ln
        elif tag in (3, 4):
            v = struct.unpack_from(">i" if tag == 3 else ">f", data, p + 1)[0]
            cp[i] = (tag, v); p += 5
        elif tag in (5, 6):
            v = struct.unpack_from(">q" if tag == 5 else ">d", data, p + 1)[0]
            cp[i] = (tag, v); p += 9; i += 1
        elif tag in (7, 8, 16, 19, 20):
            cp[i] = (tag, u2(data, p + 1)[0]); p += 3
        elif tag in (9, 10, 11, 12, 17, 18):
            cp[i] = (tag, u2(data, p + 1)[0], u2(data, p + 3)[0]); p += 5
        elif tag == 15:
            cp[i] = (tag, data[p + 1], u2(data, p + 2)[0]); p += 4
        else:
            raise ValueError("bad cp tag %d" % tag)
        i += 1

    def utf(idx):
        return cp[idx][1]

    def cls(idx):
        return utf(cp[idx][1])

    def ref(idx):
        e = cp[idx]
        nt = cp[e[2]]
        return (cls(e[1]), utf(nt[1]), utf(nt[2]))

    def ldc(idx):
        e = cp[idx]
        t = e[0]
        if t == 8:
            return ("s", utf(e[1]))
        if t == 3:
            return ("i", e[1])
        if t == 4:
            return ("f", e[1])
        if t == 5:
            return ("j", e[1])
        if t == 6:
            return ("d", e[1])
        if t == 7:
            return ("c", utf(e[1]))
        return ("?", None)

    c = ClassInfo()
    c.version = major
    c.access = u2(data, p)[0]
    c.name = cls(u2(data, p + 2)[0])
    sup = u2(data, p + 4)[0]
    c.super = cls(sup) if sup else None
    ni = u2(data, p + 6)[0]
    p += 8
    c.interfaces = [cls(u2(data, p + 2 * k)[0]) for k in range(ni)]
    p += 2 * ni

    def attrs(p, m):
        na = u2(data, p)[0]; p += 2
        for _ in range(na):
            an = utf(u2(data, p)[0]); ln = u4(data, p + 2)[0]; s = p + 6
            if an == "Signature":
                m.signature = utf(u2(data, s)[0])
            elif an == "ConstantValue" and isinstance(m, Member):
                m.const = ldc(u2(data, s)[0])
            elif an == "Exceptions" and isinstance(m, Member):
                ne = u2(data, s)[0]
                m.exceptions = tuple(cls(u2(data, s + 2 + 2 * k)[0]) for k in range(ne))
            elif an == "Code" and isinstance(m, Member) and with_code:
                cl = u4(data, s + 4)[0]
                m.code, pos = decode(data, s + 8, cl, cls, ref, ldc, u2, u4, with_pos=True)
                q = s + 8 + cl
                ne = u2(data, q)[0]
                hs = []
                for k in range(ne):
                    sp, ep, hp, ct = struct.unpack_from(">HHHH", data, q + 2 + 8 * k)
                    end_idx = pos.get(ep, len(m.code))
                    hs.append((pos.get(sp, 0), end_idx, pos.get(hp, 0), cls(ct) if ct else None))
                m.handlers = hs
            elif an == "InnerClasses" and isinstance(m, ClassInfo):
                nc = u2(data, s)[0]
                for k in range(nc):
                    ii, oi, nn, fl = struct.unpack_from(">HHHH", data, s + 2 + 8 * k)
                    m.inner.append((cls(ii) if ii else None, cls(oi) if oi else None, utf(nn) if nn else None, fl))
            elif an == "EnclosingMethod" and isinstance(m, ClassInfo):
                m.outer = cls(u2(data, s)[0])
            p = s + ln
        return p

    for kind in ("f", "m"):
        cnt = u2(data, p)[0]; p += 2
        for _ in range(cnt):
            acc, ni_, di = struct.unpack_from(">HHH", data, p)
            m = Member(c.name, acc, utf(ni_), utf(di))
            p = attrs(p + 6, m)
            (c.fields if kind == "f" else c.methods).append(m)
    attrs(p, c)
    return c


def decode(data, start, length, cls, ref, ldc, u2, u4, with_pos=False):
    out = []
    pos_index = {}
    raw_jumps = []
    p = start
    end = start + length
    while p < end:
        off = p - start
        op = data[p]
        name, kind = OPS[op]
        pos_index[off] = len(out)
        operand = None
        if kind == "0":
            p += 1
        elif kind == "b":
            operand = struct.unpack_from(">b", data, p + 1)[0] if name == "bipush" else data[p + 1]; p += 2
        elif kind == "s":
            operand = struct.unpack_from(">h", data, p + 1)[0]; p += 3
        elif kind == "c1":
            operand = ldc(data[p + 1]); p += 2
        elif kind == "c2":
            operand = ldc(u2(data, p + 1)[0]); p += 3
        elif kind == "v":
            operand = data[p + 1]; p += 2
        elif kind == "ii":
            operand = (data[p + 1], struct.unpack_from(">b", data, p + 2)[0]); p += 3
        elif kind == "j":
            raw_jumps.append((len(out), off + struct.unpack_from(">h", data, p + 1)[0])); p += 3
        elif kind == "J":
            raw_jumps.append((len(out), off + struct.unpack_from(">i", data, p + 1)[0])); p += 5
        elif kind == "f":
            operand = ref(u2(data, p + 1)[0]); p += 3
        elif kind == "m":
            operand = ref(u2(data, p + 1)[0]); p += 3
        elif kind == "I":
            operand = ref(u2(data, p + 1)[0]); p += 5
        elif kind == "D":
            p += 5
        elif kind == "t":
            operand = cls(u2(data, p + 1)[0]); p += 3
        elif kind == "M":
            operand = (cls(u2(data, p + 1)[0]), data[p + 3]); p += 4
        elif kind == "W":
            op2 = data[p + 1]
            name = "w_" + OPS[op2][0]
            if op2 == 132:
                operand = (u2(data, p + 2)[0], struct.unpack_from(">h", data, p + 4)[0]); p += 6
            else:
                operand = u2(data, p + 2)[0]; p += 4
        elif kind == "T":
            q = p + 1 + ((4 - (off + 1) % 4) % 4)
            lo, hi = struct.unpack_from(">ii", data, q + 4)
            operand = (lo, hi); p = q + 12 + 4 * (hi - lo + 1)
        elif kind == "L":
            q = p + 1 + ((4 - (off + 1) % 4) % 4)
            npairs = struct.unpack_from(">i", data, q + 4)[0]
            operand = tuple(struct.unpack_from(">i", data, q + 8 + 8 * k)[0] for k in range(npairs)); p = q + 8 + 8 * npairs
        out.append([name, operand])
    for idx, target in raw_jumps:
        t = pos_index.get(target, idx)
        out[idx][1] = 1 if t > idx else -1
    res = [tuple(x) for x in out]
    if with_pos:
        pos_index[length] = len(res)
        return res, pos_index
    return res


def read_jar(path, with_code=True):
    classes = {}
    other = []
    with zipfile.ZipFile(path) as z:
        for n in z.namelist():
            if n.endswith(".class"):
                c = parse(z.read(n), with_code)
                classes[c.name] = c
            elif not n.endswith("/"):
                other.append(n)
    return classes, other
