import org.objectweb.asm.*;
import org.objectweb.asm.tree.*;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.stream.*;
import java.util.zip.*;

/**
 * Variable tables for the original classes, taken from the verified source compiled with -g -parameters.
 *
 * The decompiler names variables from a LocalVariableTable. The original classes have none, so this tool copies the tables of
 * the recompiled classes onto the original bytecode: a method with the same instructions takes them as they are; for any other
 * method the two instruction lists are aligned and every variable takes the slot and range of the original instructions it
 * lines up with. Anonymous classes are paired by content, because a compiler may number them in another order.
 * javac leaves out a catch parameter that is never used; its name is read from the catch clause on the handler's source line.
 * Likewise a variable that is stored but never read: its name and type come from the declaration on the store's source line.
 *
 * Output rows (named owner, method and descriptor; positions are indexes of real instructions, as in tiny v2 "v" lines):
 *   owner  method  desc  lvIndex  startOpIdx  endOpIdx  name  descriptor  signature
 * startOpIdx is -1 for a parameter of a method without code (from MethodParameters).
 *
 * usage: LvtExport <remapped game.jar> <classes compiled with -g -parameters> <source dir> <out.tsv> <report.txt>
 *        -Ddebug=<owner>.<method> writes the alignment of that method (every instruction and what it lines up with) to the
 *        report, for when a name lands on the wrong variable.
 */
public class LvtExport {
    static int exact, aligned, missing, rows;
    static PrintWriter report;
    static Map<String, String> gToO = new HashMap<>();   // recompiled anonymous class -> original name
    static Path srcDir;
    static final java.util.regex.Pattern CATCH = java.util.regex.Pattern.compile("catch\\s*\\(\\s*(?:final\\s+)?([\\w.$]+(?:\\s*\\|\\s*[\\w.$]+)*)\\s+(\\w+)\\s*\\)");

    public static void main(String[] a) throws Exception {
        Map<String, ClassNode> orig = new TreeMap<>(), comp = new TreeMap<>();
        try (ZipFile z = new ZipFile(a[0])) {
            for (Enumeration<? extends ZipEntry> en = z.entries(); en.hasMoreElements(); ) {
                ZipEntry e = en.nextElement();
                if (e.getName().endsWith(".class")) orig.put(e.getName(), node(z.getInputStream(e).readAllBytes()));
            }
        }
        Path g = Paths.get(a[1]);
        try (Stream<Path> s = Files.walk(g)) {
            for (Path p : s.filter(p -> p.toString().endsWith(".class")).collect(Collectors.toList()))
                comp.put(g.relativize(p).toString().replace('\\', '/'), node(Files.readAllBytes(p)));
        }
        srcDir = Paths.get(a[2]);
        report = new PrintWriter(Files.newBufferedWriter(Paths.get(a[4]), StandardCharsets.UTF_8));
        Map<String, String> pair = pairClasses(orig, comp);
        try (PrintWriter out = new PrintWriter(Files.newBufferedWriter(Paths.get(a[3]), StandardCharsets.UTF_8))) {
            out.println("# owner\tmethod\tdesc\tlvIndex\tstartOpIdx\tendOpIdx\tname\tdescriptor\tsignature. Written by scripts/java/LvtExport.java");
            for (Map.Entry<String, ClassNode> e : orig.entrySet()) {
                ClassNode o = e.getValue(), c = pair.containsKey(e.getKey()) ? comp.get(pair.get(e.getKey())) : null;
                if (c == null) {
                    report.println("no recompiled class\t" + o.name);
                    continue;
                }
                for (MethodNode m : o.methods) export(o, m, c, out);
            }
        }
        String sum = String.format("methods: %d with the same instructions, %d aligned, %d without a match; %d rows", exact, aligned, missing, rows);
        report.println(sum);
        report.close();
        System.out.println(sum);
    }

    static ClassNode node(byte[] b) {
        ClassNode n = new ClassNode();
        new ClassReader(b).accept(n, 0);
        return n;
    }

    /** Pair classes by name; classes left over in the same outer class by content (anonymous classes). */
    static Map<String, String> pairClasses(Map<String, ClassNode> orig, Map<String, ClassNode> comp) {
        Map<String, String> pair = new HashMap<>();
        List<String> lo = new ArrayList<>(), lc = new ArrayList<>();
        for (String n : orig.keySet()) if (comp.containsKey(n) && !anonymous(n)) pair.put(n, n); else lo.add(n);
        for (String n : comp.keySet()) if (!orig.containsKey(n) || anonymous(n)) lc.add(n);
        // same outer class, super class and interfaces; then the most similar method bodies
        List<Object[]> cand = new ArrayList<>();
        for (String x : lo)
            for (String y : lc) {
                ClassNode o = orig.get(x), c = comp.get(y);
                if (!outer(x).equals(outer(y)) || !Objects.equals(o.superName, c.superName) || !new HashSet<>(o.interfaces).equals(new HashSet<>(c.interfaces))) continue;
                Set<String> mo = methods(o), mc = methods(c);
                if (!mo.equals(mc)) continue;
                double score = 0;
                for (MethodNode m : o.methods) {
                    MethodNode r = find(c, m);
                    if (r != null) score += similarity(tokens(real(m.instructions), false, Collections.emptyMap()), tokens(real(r.instructions), false, Collections.emptyMap()));
                }
                cand.add(new Object[]{score + (x.equals(y) ? 1e-6 : 0), x, y});
            }
        cand.sort((p, q) -> Double.compare((double) q[0], (double) p[0]));
        Set<String> used = new HashSet<>();
        for (Object[] c : cand) {
            String x = (String) c[1], y = (String) c[2];
            if (pair.containsKey(x) || used.contains(y)) continue;
            pair.put(x, y);
            used.add(y);
            if (!x.equals(y)) gToO.put(y.substring(0, y.length() - 6), x.substring(0, x.length() - 6));
            if (!x.equals(y)) report.println("paired by content\t" + x + "\t" + y);
        }
        for (String x : lo) if (!pair.containsKey(x)) report.println("no class\t" + x);
        return pair;
    }

    static boolean anonymous(String n) {
        return n.substring(n.lastIndexOf('$') + 1).matches("\\d+\\.class");
    }

    static String outer(String n) {
        int i = n.lastIndexOf('$');
        return i < 0 ? n : n.substring(0, i);
    }

    static Set<String> methods(ClassNode c) {
        Set<String> s = new TreeSet<>();
        for (MethodNode m : c.methods) if ((m.access & Opcodes.ACC_SYNTHETIC) == 0 && !m.name.equals("<init>")) s.add(m.name + m.desc);
        return s;
    }

    static MethodNode find(ClassNode c, MethodNode m) {
        for (MethodNode r : c.methods) if (r.name.equals(m.name) && r.desc.equals(m.desc)) return r;
        if (m.name.equals("<init>")) {      // a constructor of an anonymous class takes the captured values: the only one there is
            List<MethodNode> l = c.methods.stream().filter(r -> r.name.equals("<init>")).collect(Collectors.toList());
            if (l.size() == 1) return l.get(0);
        }
        return null;
    }

    static List<AbstractInsnNode> real(InsnList l) {
        List<AbstractInsnNode> r = new ArrayList<>();
        for (AbstractInsnNode n : l) if (n.getOpcode() >= 0) r.add(n);
        return r;
    }

    static String cls(String s) {
        for (Map.Entry<String, String> e : gToO.entrySet()) if (s.contains(e.getKey())) s = s.replace(e.getKey() + ";", e.getValue() + ";").replace(e.getKey() + ".", e.getValue() + ".");
        String r = gToO.get(s);
        return r != null ? r : s;
    }

    /** Instruction tokens. Exception handler starts get a mark, so a handler only lines up with a handler. */
    static String[] tokens(List<AbstractInsnNode> l, boolean slots, Map<AbstractInsnNode, String> marks) {
        String[] t = new String[l.size()];
        for (int i = 0; i < t.length; i++) {
            AbstractInsnNode n = l.get(i);
            StringBuilder s = new StringBuilder(marks.getOrDefault(n, "")).append(n.getOpcode());
            if (n instanceof IincInsnNode) s.append(' ').append(((IincInsnNode) n).incr);
            if (var(n) >= 0) s.append(slots ? " " : "#").append(var(n));
            if (n instanceof IntInsnNode) s.append(' ').append(((IntInsnNode) n).operand);
            if (n instanceof LdcInsnNode) s.append(' ').append(((LdcInsnNode) n).cst);
            if (n instanceof FieldInsnNode) { FieldInsnNode f = (FieldInsnNode) n; s.append(' ').append(cls(f.owner)).append('.').append(f.name); }
            if (n instanceof MethodInsnNode) { MethodInsnNode f = (MethodInsnNode) n; s.append(' ').append(cls(f.owner)).append('.').append(f.name).append(cls(f.desc)); }
            if (n instanceof TypeInsnNode) s.append(' ').append(cls(((TypeInsnNode) n).desc));
            t[i] = s.toString();
        }
        return t;
    }

    static Map<AbstractInsnNode, String> handlerMarks(MethodNode m) {
        Map<AbstractInsnNode, String> r = new HashMap<>();
        for (TryCatchBlockNode t : m.tryCatchBlocks) {
            AbstractInsnNode n = t.handler;
            while (n != null && n.getOpcode() < 0) n = n.getNext();
            if (n != null) r.put(n, "H" + t.type + ":");
        }
        return r;
    }

    static double similarity(String[] x, String[] y) {
        if (x.length == 0 && y.length == 0) return 1;
        if ((long) x.length * y.length > 4_000_000L) return 0;
        return 2.0 * lcs(x, y, null) / (x.length + y.length);
    }

    /** Longest common subsequence; fills map[i] = j for the pairs it keeps. */
    static int lcs(String[] x, String[] y, int[] map) {
        // a load or store of the same slot counts twice: compilers mostly agree on slots, and short runs like
        // "iconst_0, istore" occur often enough to line up with the wrong variable otherwise
        String[] bx = Arrays.stream(x).map(LvtExport::base).toArray(String[]::new), by = Arrays.stream(y).map(LvtExport::base).toArray(String[]::new);
        int[][] d = new int[x.length + 1][y.length + 1];
        for (int i = x.length - 1; i >= 0; i--)
            for (int j = y.length - 1; j >= 0; j--) {
                int v = Math.max(d[i + 1][j], d[i][j + 1]);
                if (bx[i].equals(by[j])) v = Math.max(v, d[i + 1][j + 1] + (x[i].equals(y[j]) ? 2 : 1));
                d[i][j] = v;
            }
        int i = 0, j = 0, n = 0;
        while (i < x.length && j < y.length) {
            if (bx[i].equals(by[j]) && d[i][j] == d[i + 1][j + 1] + (x[i].equals(y[j]) ? 2 : 1)) {
                if (map != null) map[i] = j;
                i++; j++; n++;
            } else if (d[i + 1][j] >= d[i][j + 1]) i++;
            else j++;
        }
        return n;
    }

    static String base(String t) {
        int k = t.indexOf('#');
        return k < 0 ? t : t.substring(0, k);
    }

    static final java.util.regex.Pattern DECL = java.util.regex.Pattern.compile("(?:^|[;({]\\s*|final\\s+)([A-Za-z_][\\w.$]*(?:\\[\\])*)\\s+([A-Za-z_]\\w*)\\s*=(?!=)");

    /** Name and descriptor of a variable a store defines, from the one declaration on the store's source line that fits it. */
    static String[] declared(ClassNode c, AbstractInsnNode st) {
        int line = -1;
        for (AbstractInsnNode n = st; n != null && line < 0; n = n.getPrevious()) if (n instanceof LineNumberNode) line = ((LineNumberNode) n).line;
        List<String> lines = source(c);
        if (line < 0 || lines == null || line > lines.size()) return null;
        java.util.regex.Matcher mt = DECL.matcher(lines.get(line - 1).trim());
        String[] found = null;
        while (mt.find()) {
            String d = descriptor(mt.group(1), lines, c);
            if (d == null || Type.getType(d).getOpcode(Opcodes.ISTORE) != st.getOpcode()) continue;
            if (found != null) return null;
            found = new String[]{mt.group(2), d};
        }
        return found;
    }

    static Map<String, List<String>> sources = new HashMap<>();

    static List<String> source(ClassNode c) {
        if (c.sourceFile == null) return null;
        String pkg = c.name.contains("/") ? c.name.substring(0, c.name.lastIndexOf('/') + 1) : "";
        return sources.computeIfAbsent(pkg + c.sourceFile, f -> {
            try {
                return Files.readAllLines(srcDir.resolve(f), StandardCharsets.UTF_8);
            } catch (IOException e) {
                return null;
            }
        });
    }

    /** Descriptor of a type written in the source: primitives, arrays, imported classes, classes of the same package, java.lang. */
    static String descriptor(String t, List<String> lines, ClassNode c) {
        int dims = 0;
        while (t.endsWith("[]")) { dims++; t = t.substring(0, t.length() - 2); }
        String p = "[".repeat(dims);
        switch (t) {
            case "int": return p + "I";
            case "boolean": return p + "Z";
            case "byte": return p + "B";
            case "char": return p + "C";
            case "short": return p + "S";
            case "long": return p + "J";
            case "float": return p + "F";
            case "double": return p + "D";
            case "var": return null;
        }
        if (t.contains(".")) return null;      // a nested or qualified name: not needed so far
        for (String l : lines) {
            l = l.trim();
            if (l.startsWith("import ") && l.endsWith("." + t + ";")) return p + "L" + l.substring(7, l.length() - 1).replace('.', '/') + ";";
        }
        String pkg = c.name.contains("/") ? c.name.substring(0, c.name.lastIndexOf('/') + 1) : "";
        if (Files.exists(srcDir.resolve(pkg + t + ".java"))) return p + "L" + pkg + t + ";";
        try {
            Class.forName("java.lang." + t, false, null);
            return p + "Ljava/lang/" + t + ";";
        } catch (ClassNotFoundException e) {
            return null;
        }
    }

    /** The name in the catch clause on the source line of the handler (javac writes a line number there). */
    static String catchName(ClassNode c, TryCatchBlockNode t) {
        int line = -1;
        for (AbstractInsnNode n = t.handler; n != null && line < 0; n = n.getNext()) {
            if (n instanceof LineNumberNode) line = ((LineNumberNode) n).line;
            else if (n.getOpcode() >= 0) break;
        }
        if (line < 0 || c.sourceFile == null) return null;
        String pkg = c.name.contains("/") ? c.name.substring(0, c.name.lastIndexOf('/') + 1) : "";
        try {
            List<String> lines = Files.readAllLines(srcDir.resolve(pkg + c.sourceFile), StandardCharsets.UTF_8);
            String simple = t.type.substring(Math.max(t.type.lastIndexOf('/'), t.type.lastIndexOf('$')) + 1);
            java.util.regex.Matcher mt = CATCH.matcher(lines.get(line - 1));
            String found = null;
            while (mt.find())
                for (String ty : mt.group(1).split("\\|")) {
                    ty = ty.trim();
                    if (ty.substring(ty.lastIndexOf('.') + 1).equals(simple)) {
                        if (found != null && !found.equals(mt.group(2))) return null;
                        found = mt.group(2);
                    }
                }
            return found;
        } catch (IOException | IndexOutOfBoundsException e) {
            return null;
        }
    }

    /**
     * Basic blocks with the same instructions that occur once in each method are paired first, wherever they stand: when the
     * decompiler turned an if/else around or put switch cases in another order, two similar branches would otherwise line up
     * with each other's twin. A block that is not unique alone is tried together with the one or two blocks after it.
     */
    static int sameBlocks(MethodNode r, List<AbstractInsnNode> ri, String[] x, MethodNode m, List<AbstractInsnNode> oi, String[] y, int[] map) {
        List<int[]> bx = blocks(r, ri), by = blocks(m, oi);
        int[] pairedX = new int[bx.size()], pairedY = new int[by.size()];
        Arrays.fill(pairedX, -1);
        Arrays.fill(pairedY, -1);
        int n = 0;
        for (int w = 1; w <= 3; w++) {
            Map<String, List<Integer>> kx = windows(bx, x, w), ky = windows(by, y, w);
            for (Map.Entry<String, List<Integer>> e : kx.entrySet()) {
                List<Integer> o = ky.get(e.getKey());
                if (e.getValue().size() != 1 || o == null || o.size() != 1) continue;
                int a = e.getValue().get(0), b = o.get(0);
                boolean free = true;
                for (int k = 0; k < w; k++) free &= (pairedX[a + k] < 0 || pairedX[a + k] == b + k) && (pairedY[b + k] < 0 || pairedY[b + k] == a + k);
                if (!free) continue;
                for (int k = 0; k < w; k++) {
                    if (pairedX[a + k] >= 0) continue;
                    pairedX[a + k] = b + k;
                    pairedY[b + k] = a + k;
                    int[] p = bx.get(a + k), q = by.get(b + k);
                    for (int t = 0; t < p[1] - p[0] && t < q[1] - q[0]; t++)
                        if (base(x[p[0] + t]).equals(base(y[q[0] + t]))) { map[p[0] + t] = q[0] + t; n++; }
                }
            }
        }
        return n;
    }

    /** Keys of w blocks in a row: their instructions without the jump at the end of each; only for blocks of 3+ instructions. */
    static Map<String, List<Integer>> windows(List<int[]> b, String[] t, int w) {
        Map<String, List<Integer>> r = new HashMap<>();
        for (int i = 0; i + w <= b.size(); i++) {
            if (b.get(i)[1] - b.get(i)[0] < 3) continue;
            StringBuilder k = new StringBuilder();
            for (int j = i; j < i + w; j++) k.append(Arrays.stream(t, b.get(j)[0], b.get(j)[1]).map(LvtExport::base).collect(Collectors.joining("\n"))).append("\n--\n");
            r.computeIfAbsent(k.toString(), z -> new ArrayList<>()).add(i);
        }
        return r;
    }

    /** Basic blocks in order: {start, end without the jump at the end}. */
    static List<int[]> blocks(MethodNode mn, List<AbstractInsnNode> l) {
        Set<LabelNode> targets = new HashSet<>();
        for (AbstractInsnNode n : l) {
            if (n instanceof JumpInsnNode) targets.add(((JumpInsnNode) n).label);
            if (n instanceof TableSwitchInsnNode) { targets.add(((TableSwitchInsnNode) n).dflt); targets.addAll(((TableSwitchInsnNode) n).labels); }
            if (n instanceof LookupSwitchInsnNode) { targets.add(((LookupSwitchInsnNode) n).dflt); targets.addAll(((LookupSwitchInsnNode) n).labels); }
        }
        for (TryCatchBlockNode tc : mn.tryCatchBlocks) targets.add(tc.handler);
        List<int[]> r = new ArrayList<>();
        int start = 0;
        for (int i = 1; i <= l.size(); i++) {
            boolean cut = i == l.size();
            if (!cut) {
                for (AbstractInsnNode p = l.get(i).getPrevious(); p != null && p.getOpcode() < 0 && !cut; p = p.getPrevious()) cut = targets.contains(p);
                AbstractInsnNode q = l.get(i - 1);
                int op = q.getOpcode();
                cut |= q instanceof JumpInsnNode || q instanceof TableSwitchInsnNode || q instanceof LookupSwitchInsnNode
                        || (op >= Opcodes.IRETURN && op <= Opcodes.RETURN) || op == Opcodes.ATHROW;
            }
            if (cut) {
                r.add(new int[]{start, l.get(i - 1) instanceof JumpInsnNode ? i - 1 : i});
                start = i;
            }
        }
        return r;
    }

    /**
     * The decompiler may turn an if/else around or put switch cases in another order, so a block can stand elsewhere in the
     * recompiled method. The first alignment keeps the instructions in order and leaves such a block out; here every run of
     * instructions left out is aligned with the run left out on the original side that fits it best.
     */
    static int realignBlocks(String[] x, String[] y, int[] map) {
        boolean[] usedY = new boolean[y.length];
        for (int v : map) if (v >= 0) usedY[v] = true;
        List<int[]> rx = runs(map.length, i -> map[i] < 0);
        rx.sort((p, q) -> (q[1] - q[0]) - (p[1] - p[0]));
        int added = 0;
        for (int[] a : rx) {
            if (a[1] - a[0] < 2) continue;
            List<int[]> ry = runs(y.length, j -> !usedY[j]);
            int best = 0;
            int[] bm = null, by = null;
            for (int[] b : ry) {
                if ((long) (a[1] - a[0]) * (b[1] - b[0]) > 4_000_000L) continue;
                String[] xs = Arrays.copyOfRange(x, a[0], a[1]), ys = Arrays.copyOfRange(y, b[0], b[1]);
                int[] mm = new int[xs.length];
                Arrays.fill(mm, -1);
                int k = lcs(xs, ys, mm);
                if (k > best) { best = k; bm = mm; by = b; }
            }
            if (best < 2 || best * 2 < a[1] - a[0]) continue;     // half of the run at least, or it is not the same block
            for (int i = 0; i < bm.length; i++)
                if (bm[i] >= 0) {
                    map[a[0] + i] = by[0] + bm[i];
                    usedY[by[0] + bm[i]] = true;
                }
            added += best;
        }
        return added;
    }

    static List<int[]> runs(int n, java.util.function.IntPredicate free) {
        List<int[]> r = new ArrayList<>();
        for (int i = 0; i < n; ) {
            if (!free.test(i)) { i++; continue; }
            int j = i;
            while (j < n && free.test(j)) j++;
            r.add(new int[]{i, j});
            i = j;
        }
        return r;
    }

    static int var(AbstractInsnNode n) {
        if (n instanceof VarInsnNode) return ((VarInsnNode) n).var;
        if (n instanceof IincInsnNode) return ((IincInsnNode) n).var;
        return -1;
    }

    static int idx(LabelNode l, Map<AbstractInsnNode, Integer> pos, int size) {
        for (AbstractInsnNode n = l; n != null; n = n.getNext()) {
            Integer p = pos.get(n);
            if (p != null) return p;
        }
        return size;
    }

    static void export(ClassNode o, MethodNode m, ClassNode c, PrintWriter out) {
        String key = o.name + "\t" + m.name + "\t" + m.desc;
        MethodNode r = find(c, m);
        if (m.instructions.size() == 0) {       // abstract or native: only the parameter names
            if (r != null && r.parameters != null)
                for (int i = 0, slot = (m.access & Opcodes.ACC_STATIC) != 0 ? 0 : 1; i < r.parameters.size(); i++) {
                    Type t = Type.getArgumentTypes(m.desc)[i];
                    out.println(key + "\t" + slot + "\t-1\t-1\t" + r.parameters.get(i).name + "\t" + t.getDescriptor() + "\t");
                    slot += t.getSize();
                    rows++;
                }
            return;
        }
        if ((m.access & Opcodes.ACC_SYNTHETIC) != 0) return;       // accessors and bridges: the decompiler hides them
        if (r == null || r.localVariables == null) {
            report.println("no recompiled method\t" + o.name + "." + m.name + m.desc);
            missing++;
            return;
        }
        List<AbstractInsnNode> oi = real(m.instructions), ri = real(r.instructions);
        Map<AbstractInsnNode, Integer> rpos = new HashMap<>();
        for (int i = 0; i < ri.size(); i++) rpos.put(ri.get(i), i);
        int[] map = new int[ri.size()];
        Arrays.fill(map, -1);
        boolean same = Arrays.equals(tokens(ri, true, Collections.emptyMap()), tokens(oi, true, Collections.emptyMap()));
        if (same) {
            for (int i = 0; i < map.length; i++) map[i] = i;
            exact++;
        } else {
            if ((long) ri.size() * oi.size() > 80_000_000L) {
                report.println("too long to align\t" + o.name + "." + m.name + m.desc);
                missing++;
                return;
            }
            String[] x = tokens(ri, false, handlerMarks(r)), y = tokens(oi, false, handlerMarks(m));
            int n = sameBlocks(r, ri, x, m, oi, y, map);
            // the rest in order
            int[] fx = IntStream.range(0, x.length).filter(i -> map[i] < 0).toArray();
            boolean[] usedY = new boolean[y.length];
            for (int v : map) if (v >= 0) usedY[v] = true;
            int[] fy = IntStream.range(0, y.length).filter(j -> !usedY[j]).toArray();
            int[] sub = new int[fx.length];
            Arrays.fill(sub, -1);
            n += lcs(Arrays.stream(fx).mapToObj(i -> x[i]).toArray(String[]::new), Arrays.stream(fy).mapToObj(j -> y[j]).toArray(String[]::new), sub);
            for (int i = 0; i < fx.length; i++) if (sub[i] >= 0) map[fx[i]] = fy[sub[i]];
            n += realignBlocks(x, y, map);
            if ((o.name + "." + m.name).equals(System.getProperty("debug")))
                for (int i = 0; i < x.length; i++)
                    report.printf("debug %3d %-40s %3s %s%n", i, x[i] + (var(ri.get(i)) >= 0 ? " " + var(ri.get(i)) : ""), map[i] < 0 ? "" : String.valueOf(map[i]), map[i] < 0 ? "" : y[map[i]] + (var(oi.get(map[i])) >= 0 ? " " + var(oi.get(map[i])) : ""));
            aligned++;
            report.printf("aligned\t%s.%s%s\t%d of %d/%d instructions%n", o.name, m.name, m.desc, n, ri.size(), oi.size());
        }
        List<LocalVariableNode> lvs = new ArrayList<>(r.localVariables);
        for (TryCatchBlockNode t : r.tryCatchBlocks) {
            AbstractInsnNode h = t.handler;
            while (h.getOpcode() < 0) h = h.getNext();
            if (t.type == null || h.getOpcode() != Opcodes.ASTORE || !rpos.containsKey(h)) continue;
            int slot = ((VarInsnNode) h).var, after = rpos.get(h) + 1;
            boolean named = false;
            for (LocalVariableNode lv : lvs) named |= lv.index == slot && idx(lv.start, rpos, ri.size()) <= after && after < idx(lv.end, rpos, ri.size());
            if (named || after >= ri.size()) continue;
            String name = catchName(c, t);
            if (name == null) {
                report.printf("no catch name	%s.%s%s	%s%n", o.name, m.name, m.desc, t.type);
                continue;
            }
            LabelNode ls = new LabelNode(), le = new LabelNode();
            r.instructions.insertBefore(ri.get(after), ls);
            if (after + 1 < ri.size()) r.instructions.insertBefore(ri.get(after + 1), le); else r.instructions.add(le);
            lvs.add(new LocalVariableNode(name, "L" + t.type + ";", null, ls, le, slot));
        }
        for (int i = 0; i + 1 < ri.size(); i++) {
            AbstractInsnNode st = ri.get(i);
            int op = st.getOpcode();
            if (op < Opcodes.ISTORE || op > Opcodes.ASTORE) continue;
            int slot = var(st), after = i + 1;
            boolean named = false;
            for (LocalVariableNode lv : lvs) named |= lv.index == slot && idx(lv.start, rpos, ri.size()) <= after && after < idx(lv.end, rpos, ri.size());
            if (named) continue;
            String[] d = declared(c, st);
            if (d == null) {
                boolean handler = false;
                for (TryCatchBlockNode t : r.tryCatchBlocks) {
                    AbstractInsnNode h = t.handler;
                    while (h.getOpcode() < 0) h = h.getNext();
                    handler |= h == st;
                }
                if (!handler) report.printf("store without a name	%s.%s%s	%d%n", o.name, m.name, m.desc, i);
                continue;
            }
            LabelNode ls = new LabelNode(), le = new LabelNode();
            r.instructions.insertBefore(ri.get(after), ls);
            if (after + 1 < ri.size()) r.instructions.insertBefore(ri.get(after + 1), le); else r.instructions.add(le);
            lvs.add(new LocalVariableNode(d[0], d[1], null, ls, le, slot));
        }
        for (LocalVariableNode lv : lvs) {
            int s = idx(lv.start, rpos, ri.size()), e = idx(lv.end, rpos, ri.size()), slot = lv.index, os, oe;
            int argSlots = (Type.getArgumentsAndReturnSizes(m.desc) >> 2) - ((m.access & Opcodes.ACC_STATIC) != 0 ? 1 : 0);
            if (same) { os = s; oe = e; }
            else if (lv.index < argSlots && s == 0) { os = 0; oe = oi.size(); }     // a parameter: the descriptor fixes its slot
            else {
                int k = s;
                while (k < ri.size() && map[k] < 0) k++;
                os = s == 0 ? 0 : k < ri.size() ? map[k] : oi.size();
                // a variable starts right after the store that defines it: when the original has the same kind of store
                // in front of the start, that store gives the slot
                AbstractInsnNode def = s > 0 && os > 0 ? oi.get(os - 1) : null, rdef = s > 0 ? ri.get(s - 1) : null;
                if (def != null && def.getOpcode() >= Opcodes.ISTORE && def.getOpcode() <= Opcodes.ASTORE && def.getOpcode() == rdef.getOpcode())
                    slot = var(def);
                else {
                    // otherwise the slot of the original loads and stores this variable's own loads and stores line up with
                    Map<Integer, Integer> votes = new HashMap<>();
                    for (int q = Math.max(0, s - 1); q < e; q++)
                        if (var(ri.get(q)) == lv.index && map[q] >= 0 && var(oi.get(map[q])) >= 0) votes.merge(var(oi.get(map[q])), q == s - 1 ? 3 : 1, Integer::sum);
                    if (!votes.isEmpty()) slot = Collections.max(votes.entrySet(), Map.Entry.comparingByValue()).getKey();
                    else if (s > 0) report.printf("no aligned use	%s.%s%s	%s%n", o.name, m.name, m.desc, lv.name);
                }
                k = e - 1;
                while (k >= s && map[k] < 0) k--;
                oe = e >= ri.size() ? oi.size() : k >= s ? map[k] + 1 : os;
                if (oe < os) oe = os;
            }
            out.println(key + "\t" + slot + "\t" + os + "\t" + oe + "\t" + lv.name + "\t" + cls(lv.desc) + "\t" + (lv.signature == null ? "" : cls(lv.signature)));
            rows++;
        }
    }
}
