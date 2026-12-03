import org.objectweb.asm.*;
import org.objectweb.asm.tree.*;

import java.io.*;
import java.nio.file.*;
import java.util.*;
import java.util.stream.*;
import java.util.zip.*;

/**
 * Checks classes the RetroMCP fork reobfuscated, as they run: the original jar with these classes in place of its own.
 *  - every class has the name of a class of the original;
 *  - every member the source declares has the name and descriptor of a member of that class (members javac generates -
 *    synthetic accessors and fields, $values() of enums, a default constructor the obfuscator had removed - are counted apart);
 *  - every class, field and method that these classes use, and that the original classes use from these, resolves and is
 *    accessible as the JVM checks it (public; protected from a subclass; package-private from the same package).
 *
 * usage: ReobfCheck <original.jar> <reobfuscated classes: a jar or a directory>     exit 1 on a problem
 */
public class ReobfCheck {
    static final Map<String, ClassNode> run = new HashMap<>();
    static final Set<String> replaced = new TreeSet<>();
    static final List<String> problems = new ArrayList<>();

    static void read(String name, InputStream in, Map<String, ClassNode> into) throws IOException {
        ClassNode n = new ClassNode();
        new ClassReader(in.readAllBytes()).accept(n, ClassReader.SKIP_DEBUG | ClassReader.SKIP_FRAMES);
        into.put(n.name, n);
    }

    static Map<String, ClassNode> read(Path p) throws IOException {
        Map<String, ClassNode> m = new TreeMap<>();
        if (Files.isDirectory(p)) {
            try (Stream<Path> s = Files.walk(p)) {
                for (Path f : s.filter(f -> f.toString().endsWith(".class")).collect(Collectors.toList()))
                    try (InputStream in = Files.newInputStream(f)) { read(f.toString(), in, m); }
            }
        } else {
            try (ZipFile z = new ZipFile(p.toFile())) {
                for (Enumeration<? extends ZipEntry> en = z.entries(); en.hasMoreElements(); ) {
                    ZipEntry e = en.nextElement();
                    if (e.getName().endsWith(".class")) try (InputStream in = z.getInputStream(e)) { read(e.getName(), in, m); }
                }
            }
        }
        return m;
    }

    static boolean generated(int access, String name, String desc, ClassNode c) {
        if ((access & Opcodes.ACC_SYNTHETIC) != 0) return true;
        if (name.equals("$values") && (c.access & Opcodes.ACC_ENUM) != 0) return true;
        return name.equals("<init>") && desc.equals("()V");
    }

    static int memberAccess(ClassNode c, String key, boolean field) {
        if (field) { for (FieldNode f : c.fields) if (key.equals(f.name + ":" + f.desc)) return f.access; }
        else { for (MethodNode m : c.methods) if (key.equals(m.name + m.desc)) return m.access; }
        return -1;
    }

    /** The declaring class of a member, "" when the owner is outside the jar, null when it does not resolve */
    static String declaring(String owner, String key, boolean field, Set<String> seen) {
        ClassNode c = run.get(owner);
        if (c == null) return "";
        if (!seen.add(owner)) return null;
        if (memberAccess(c, key, field) != -1) return owner;
        if (c.superName != null) { String d = declaring(c.superName, key, field, seen); if (d != null) return d; }
        for (String i : c.interfaces) { String d = declaring(i, key, field, seen); if (d != null) return d; }
        return null;
    }

    static String pkg(String n) { int i = n.lastIndexOf('/'); return i < 0 ? "" : n.substring(0, i); }

    static boolean subclass(String c, String of) {
        for (String s = c; s != null; ) {
            if (s.equals(of)) return true;
            ClassNode n = run.get(s);
            s = n == null ? null : n.superName;
        }
        return false;
    }

    static String element(String t) {
        if (!t.startsWith("[")) return t;
        Type e = Type.getType(t).getElementType();
        return e.getSort() == Type.OBJECT ? e.getInternalName() : null;
    }

    static void useClass(ClassNode from, String type) {
        if (type == null) return;
        ClassNode t = run.get(type);
        if (t == null || !(replaced.contains(from.name) || replaced.contains(type))) return;
        if ((t.access & Opcodes.ACC_PUBLIC) == 0 && !pkg(type).equals(pkg(from.name)))
            problems.add(from.name + " cannot access class " + type + " (not public, another package)");
    }

    static void useMember(ClassNode from, String owner, String name, String desc, boolean field) {
        String key = field ? name + ":" + desc : name + desc;
        String d = declaring(owner, key, field, new HashSet<>());
        if (d == null) {
            if (replaced.contains(from.name) || replaced.contains(owner))
                problems.add((field ? "field " : "method ") + owner + "." + key + " used in " + from.name + " does not resolve");
            return;
        }
        if (d.isEmpty() || !(replaced.contains(from.name) || replaced.contains(d))) return;
        int a = memberAccess(run.get(d), key, field);
        boolean ok = (a & Opcodes.ACC_PUBLIC) != 0 || d.equals(from.name)
                || (a & Opcodes.ACC_PRIVATE) == 0 && pkg(d).equals(pkg(from.name))
                || (a & Opcodes.ACC_PROTECTED) != 0 && subclass(from.name, d);
        if (!ok) problems.add(from.name + " cannot access " + d + "." + key);
    }

    public static void main(String[] args) throws Exception {
        Map<String, ClassNode> orig = read(Paths.get(args[0]));
        Map<String, ClassNode> reobf = read(Paths.get(args[1]));
        run.putAll(orig);
        run.putAll(reobf);
        replaced.addAll(reobf.keySet());
        int generated = 0, refs = 0;
        for (ClassNode n : reobf.values()) {
            ClassNode o = orig.get(n.name);
            if (o == null) { problems.add("class not in the original jar: " + n.name); continue; }
            for (FieldNode f : n.fields)
                if (memberAccess(o, f.name + ":" + f.desc, true) == -1) {
                    if (generated(f.access, f.name, f.desc, n)) generated++; else problems.add("field not in the original " + n.name + ": " + f.name + ":" + f.desc);
                }
            for (MethodNode m : n.methods)
                if (memberAccess(o, m.name + m.desc, false) == -1) {
                    if (generated(m.access, m.name, m.desc, n)) generated++; else problems.add("method not in the original " + n.name + ": " + m.name + m.desc);
                }
        }
        for (ClassNode c : run.values()) {
            useClass(c, c.superName);
            for (String i : c.interfaces) useClass(c, i);
            for (MethodNode m : c.methods) {
                for (TryCatchBlockNode t : m.tryCatchBlocks) useClass(c, t.type);
                for (AbstractInsnNode i : m.instructions) {
                    if (i instanceof TypeInsnNode) useClass(c, element(((TypeInsnNode) i).desc));
                    else if (i instanceof MultiANewArrayInsnNode) useClass(c, element(((MultiANewArrayInsnNode) i).desc));
                    else if (i instanceof LdcInsnNode && ((LdcInsnNode) i).cst instanceof Type) {
                        Type t = (Type) ((LdcInsnNode) i).cst;
                        if (t.getSort() == Type.OBJECT || t.getSort() == Type.ARRAY) useClass(c, element(t.getInternalName()));
                    } else if (i instanceof FieldInsnNode) {
                        FieldInsnNode f = (FieldInsnNode) i;
                        refs++;
                        useClass(c, element(f.owner));
                        useMember(c, f.owner, f.name, f.desc, true);
                    } else if (i instanceof MethodInsnNode) {
                        MethodInsnNode f = (MethodInsnNode) i;
                        if (f.owner.startsWith("[")) continue;
                        refs++;
                        useClass(c, f.owner);
                        useMember(c, f.owner, f.name, f.desc, false);
                    }
                }
            }
        }
        System.out.printf("%d classes in place of the original's (it has %d), %d references, %d members javac generated, %d problems%n",
                reobf.size(), orig.size(), refs, generated, problems.size());
        problems.stream().limit(30).forEach(p -> System.out.println("  " + p));
        if (!problems.isEmpty()) System.exit(1);
    }
}
