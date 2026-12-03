import org.objectweb.asm.*;
import org.objectweb.asm.commons.ClassRemapper;
import org.objectweb.asm.commons.Remapper;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.jar.*;
import java.util.zip.*;

/**
 * Remap an obfuscated jar with a mappings TSV (CLASS/FIELD/METHOD rows: owner name desc -> named).
 * Member references are resolved through the class hierarchy, so a call made through a subclass
 * resolves to the declaring class's mapping.
 * Optional extras file (TSV): SIG <kind> <owner> <name> <desc> <signature> - generic signatures to add (named space).
 *
 * usage: Remap <in.jar> <mappings.tsv> <out.jar> [extras.tsv]
 */
public class Remap {
    static Map<String, String> cls = new HashMap<>();
    static Map<String, String> fld = new HashMap<>();   // owner.name:desc -> named
    static Map<String, String> mth = new HashMap<>();   // owner.name desc -> named
    static Map<String, String[]> supers = new HashMap<>();
    static Set<String> inJar = new HashSet<>();
    static Map<String, Set<String>> declaredF = new HashMap<>(), declaredM = new HashMap<>();
    static Map<String, String> sigs = new HashMap<>();   // kind|owner|name|desc (named) -> signature
    static Map<String, String[]> inner = new LinkedHashMap<>();  // named inner -> {outer, simple, flags}
    static Map<String, String[]> encl = new HashMap<>();    // named inner -> {owner, name, desc}
    static Map<String, String[]> excs = new HashMap<>();    // owner|name|desc (named) -> exception classes
    static Map<String, String[]> pars = new HashMap<>();    // owner|name|desc (named) -> exception classes

    public static void main(String[] a) throws Exception {
        for (String line : Files.readAllLines(Paths.get(a[1]), StandardCharsets.UTF_8)) {
            if (line.startsWith("#") || line.isEmpty()) continue;
            String[] p = line.split("\t", -1);
            switch (p[0]) {
                case "CLASS": cls.put(p[1], p[4]); break;
                case "FIELD": fld.put(p[1] + "." + p[2] + ":" + p[3], p[4]); break;
                case "METHOD": mth.put(p[1] + "." + p[2] + p[3], p[4]); break;
            }
        }
        if (a.length > 3 && Files.exists(Paths.get(a[3]))) {
            for (String line : Files.readAllLines(Paths.get(a[3]), StandardCharsets.UTF_8)) {
                String[] p = line.split("\t", -1);
                if (p[0].equals("SIG")) sigs.put(p[1] + "|" + p[2] + "|" + p[3] + "|" + p[4], p[5]);
                if (p[0].equals("INNER")) inner.put(p[1], new String[]{p[2], p[3], p[4]});
                if (p[0].equals("ENCL")) encl.put(p[1], new String[]{p[2], p[3], p[4]});
                if (p[0].equals("EXC")) excs.put(p[1] + "|" + p[2] + "|" + p[3], p[4].split(","));
                if (p[0].equals("PAR")) pars.put(p[1] + "|" + p[2] + "|" + p[3], p[4].split(","));
            }
        }
        Map<String, byte[]> classes = new LinkedHashMap<>();
        Map<String, byte[]> other = new LinkedHashMap<>();
        // central directory, not a stream: some build jars have data a ZipInputStream stops at
        try (ZipFile z = new ZipFile(a[0])) {
            for (Enumeration<? extends ZipEntry> en = z.entries(); en.hasMoreElements(); ) {
                ZipEntry e = en.nextElement();
                if (e.isDirectory()) continue;
                byte[] b = z.getInputStream(e).readAllBytes();
                if (e.getName().endsWith(".class")) classes.put(e.getName(), b);
                else if (!e.getName().startsWith("META-INF/")) other.put(e.getName(), b);
            }
        }
        if (classes.isEmpty()) throw new IOException("no classes in " + a[0]);
        for (byte[] b : classes.values()) {
            ClassReader cr = new ClassReader(b);
            String n = cr.getClassName();
            inJar.add(n);
            String[] itf = cr.getInterfaces();
            String[] s = new String[itf.length + 1];
            s[0] = cr.getSuperName();
            System.arraycopy(itf, 0, s, 1, itf.length);
            supers.put(n, s);
            Set<String> df = new HashSet<>(), dm = new HashSet<>();
            cr.accept(new ClassVisitor(Opcodes.ASM9) {
                public FieldVisitor visitField(int acc, String name, String desc, String sig, Object v) { df.add(name + ":" + desc); return null; }
                public MethodVisitor visitMethod(int acc, String name, String desc, String sig, String[] ex) { dm.add(name + desc); return null; }
            }, ClassReader.SKIP_CODE);
            declaredF.put(n, df);
            declaredM.put(n, dm);
        }
        Remapper rm = new Remapper() {
            public String map(String internalName) { return cls.getOrDefault(internalName, internalName); }
            public String mapFieldName(String owner, String name, String desc) {
                String o = resolve(owner, name + ":" + desc, declaredF, new HashSet<>());
                if (o == null) return name;
                return fld.getOrDefault(o + "." + name + ":" + desc, name);
            }
            public String mapMethodName(String owner, String name, String desc) {
                if (name.startsWith("<")) return name;
                if (owner.startsWith("[")) return name;
                String o = resolve(owner, name + desc, declaredM, new HashSet<>());
                if (o == null) return name;
                return mth.getOrDefault(o + "." + name + desc, name);
            }
            public String mapRecordComponentName(String owner, String name, String desc) { return name; }
        };
        try (JarOutputStream out = new JarOutputStream(new FileOutputStream(a[2]))) {
            Manifest mf = new Manifest();
            mf.getMainAttributes().put(Attributes.Name.MANIFEST_VERSION, "1.0");
            out.putNextEntry(new JarEntry("META-INF/MANIFEST.MF"));
            mf.write(out);
            out.closeEntry();
            for (byte[] b : classes.values()) {
                ClassReader cr = new ClassReader(b);
                ClassWriter cw = new ClassWriter(0);
                final String[] cur = new String[1];
                ClassVisitor sigAdder = new ClassVisitor(Opcodes.ASM9, cw) {
                    public void visit(int v, int acc, String name, String sig, String sup, String[] itf) {
                        cur[0] = name;
                        String s = sigs.get("c|" + name + "||");
                        super.visit(v, acc, name, s != null ? s : sig, sup, itf);
                        String[] e = encl.get(name);
                        if (e != null) super.visitOuterClass(e[0], e[1].isEmpty() ? null : e[1], e[2].isEmpty() ? null : e[2]);
                    }
                    public void visitEnd() {
                        // InnerClasses: this class's own entry, its outer chain, and its direct nested classes
                        Set<String> want = new LinkedHashSet<>();
                        for (String n = cur[0]; inner.containsKey(n); ) {
                            want.add(n);
                            String o = inner.get(n)[0];
                            if (o.isEmpty()) o = n.substring(0, n.lastIndexOf('$'));
                            n = o;
                        }
                        for (String n : inner.keySet()) {
                            String o = inner.get(n)[0];
                            if (o.isEmpty()) o = n.substring(0, n.lastIndexOf('$'));
                            if (o.equals(cur[0])) want.add(n);
                        }
                        for (String n : want) {
                            String[] e = inner.get(n);
                            super.visitInnerClass(n, e[0].isEmpty() ? null : e[0], e[1].isEmpty() ? null : e[1], Integer.parseInt(e[2]));
                        }
                        super.visitEnd();
                    }
                    public FieldVisitor visitField(int acc, String name, String desc, String sig, Object val) {
                        String s = sigs.get("f|" + cur[0] + "|" + name + "|" + desc);
                        return super.visitField(acc, name, desc, s != null ? s : sig, val);
                    }
                    public MethodVisitor visitMethod(int acc, String name, String desc, String sig, String[] ex) {
                        String s = sigs.get("m|" + cur[0] + "|" + name + "|" + desc);
                        String[] e = excs.get(cur[0] + "|" + name + "|" + desc);
                        MethodVisitor mv = super.visitMethod(acc, name, desc, s != null ? s : sig, e != null ? e : ex);
                        String[] ps = pars.get(cur[0] + "|" + name + "|" + desc);
                        if (ps == null) return mv;
                        if ((acc & (Opcodes.ACC_ABSTRACT | Opcodes.ACC_NATIVE)) != 0) {
                            for (String n : ps) mv.visitParameter(n, 0);      // no body: only the declaration is printed
                            return mv;
                        }
                        // a LocalVariableTable: Vineflower uses these names in the declaration and the body alike
                        return new MethodVisitor(Opcodes.ASM9, mv) {
                            final Label start = new Label(), end = new Label();
                            public void visitCode() { super.visitCode(); super.visitLabel(start); }
                            public void visitMaxs(int st, int lo) {
                                super.visitLabel(end);
                                int slot = (acc & Opcodes.ACC_STATIC) != 0 ? 0 : 1;
                                Type[] ts = Type.getArgumentTypes(desc);
                                for (int i = 0; i < ts.length; i++) {
                                    super.visitLocalVariable(ps[i], ts[i].getDescriptor(), null, start, end, slot);
                                    slot += ts[i].getSize();
                                }
                                super.visitMaxs(st, lo);
                            }
                        };
                    }
                };
                cr.accept(new ClassRemapper(sigAdder, rm), 0);
                String n = rm.map(cr.getClassName());
                out.putNextEntry(new JarEntry(n + ".class"));
                out.write(cw.toByteArray());
                out.closeEntry();
            }
            for (Map.Entry<String, byte[]> e : other.entrySet()) {
                out.putNextEntry(new JarEntry(e.getKey()));
                out.write(e.getValue());
                out.closeEntry();
            }
        }
        System.out.println("remapped " + classes.size() + " classes -> " + a[2]);
    }

    /** Find the in-jar class declaring the member, walking supers then interfaces. */
    static String resolve(String owner, String key, Map<String, Set<String>> decl, Set<String> seen) {
        if (owner == null || !seen.add(owner)) return null;
        Set<String> d = decl.get(owner);
        if (d == null) return null;           // outside the jar
        if (d.contains(key)) return owner;
        for (String s : supers.get(owner)) {
            String r = resolve(s, key, decl, seen);
            if (r != null) return r;
        }
        return null;
    }
}
