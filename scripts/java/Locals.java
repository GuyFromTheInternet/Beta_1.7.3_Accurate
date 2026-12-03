import com.sun.source.tree.*;
import com.sun.source.util.*;

import javax.lang.model.element.*;
import javax.lang.model.type.*;
import javax.lang.model.util.*;
import javax.tools.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.stream.*;

/**
 * List every parameter and local variable of a source tree, with the exact text positions of its declaration and uses.
 * javac resolves the names, so two variables with the same name are never mixed up.
 *
 * usage: Locals <src dir> <out.tsv> <classpath> [lenient]     lenient: go on when the source has compile errors (dev jar)
 *
 * output (TSV, positions are UTF-16 offsets into the file):
 *   F <file>                                              following rows belong to this file
 *   M <id> <owner> <name> <desc> <start> <end> <outer>    method, constructor or initializer; outer = enclosing method id or -1
 *   S <method id> <super owner> <name> <desc>             a method this one overrides or implements
 *   N <method id> <names>                                 simple names used in it that are not local variables
 *   V <id> <method id> <kind> <type> <name> <decl> <scope start> <scope end> <uses>
 *   C <call start> <owner> <name> <desc> <arg positions start-end,...>   every call, for argument evidence
 */
public class Locals {
    static PrintWriter out;
    static int mid = 0, vid = 0;
    static Types types;
    static Elements elements;

    public static void main(String[] a) throws Exception {
        Path src = Paths.get(a[0]).toAbsolutePath();
        List<File> files;
        try (Stream<Path> s = Files.walk(src)) {
            files = s.filter(p -> p.toString().endsWith(".java")).sorted().map(Path::toFile).collect(Collectors.toList());
        }
        JavaCompiler jc = ToolProvider.getSystemJavaCompiler();
        DiagnosticCollector<JavaFileObject> dc = new DiagnosticCollector<>();
        StandardJavaFileManager fm = jc.getStandardFileManager(dc, null, StandardCharsets.UTF_8);
        JavacTask task = (JavacTask) jc.getTask(null, fm, dc, Arrays.asList("--release", "8", "-nowarn", "-proc:none", "-cp", a[2]), null,
                fm.getJavaFileObjectsFromFiles(files));
        List<CompilationUnitTree> units = new ArrayList<>();
        for (CompilationUnitTree u : task.parse()) units.add(u);
        task.analyze();
        for (Diagnostic<?> d : dc.getDiagnostics())
            if (d.getKind() == Diagnostic.Kind.ERROR && a.length < 4) throw new IOException("source does not compile: " + d);
        types = task.getTypes();
        elements = task.getElements();
        Trees trees = Trees.instance(task);
        out = new PrintWriter(new OutputStreamWriter(new FileOutputStream(a[1]), StandardCharsets.UTF_8));
        for (CompilationUnitTree u : units) {
            out.print("F\t" + src.relativize(Paths.get(u.getSourceFile().toUri())).toString().replace('\\', '/') + "\n");
            new Scan(u, trees, u.getSourceFile().getCharContent(true).toString()).scan(u, null);
        }
        out.close();
        System.out.println(files.size() + " files, " + mid + " methods, " + vid + " variables");
    }

    static class Var {
        int id, method, decl;
        String kind, type, name;
        long s, e;
        List<Integer> uses = new ArrayList<>();
    }

    static class Meth {
        int id, outer;
        String owner, name, desc;
        long s, e;
        Set<String> names = new TreeSet<>();
    }

    static class Scan extends TreePathScanner<Void, Void> {
        final CompilationUnitTree u;
        final Trees trees;
        final SourcePositions pos;
        final String text;
        final Map<Element, Var> vars = new LinkedHashMap<>();
        final Deque<Meth> stack = new ArrayDeque<>();

        Scan(CompilationUnitTree u, Trees t, String text) {
            this.u = u;
            this.trees = t;
            this.pos = t.getSourcePositions();
            this.text = text;
        }

        Meth begin(String owner, String name, String desc, Tree t) {
            Meth m = new Meth();
            m.id = mid++;
            m.outer = stack.isEmpty() ? -1 : stack.peek().id;
            m.owner = owner;
            m.name = name;
            m.desc = desc;
            m.s = pos.getStartPosition(u, t);
            m.e = pos.getEndPosition(u, t);
            out.print("M\t" + m.id + "\t" + owner + "\t" + name + "\t" + desc + "\t" + m.s + "\t" + m.e + "\t" + m.outer + "\n");
            stack.push(m);
            return m;
        }

        void end() {
            Meth m = stack.pop();
            out.print("N\t" + m.id + "\t" + String.join(",", m.names) + "\n");
            if (!stack.isEmpty()) stack.peek().names.addAll(m.names);
            for (Iterator<Var> i = vars.values().iterator(); i.hasNext(); ) {
                Var v = i.next();
                if (v.method != m.id) continue;
                out.print("V\t" + v.id + "\t" + v.method + "\t" + v.kind + "\t" + v.type + "\t" + v.name + "\t" + v.decl + "\t" + v.s + "\t" + v.e
                        + "\t" + v.uses.stream().map(String::valueOf).collect(Collectors.joining(",")) + "\n");
                i.remove();
            }
        }

        String owner() {
            TreePath p = getCurrentPath();
            while (!(p.getLeaf() instanceof ClassTree)) p = p.getParentPath();
            Element e = trees.getElement(p);
            return elements.getBinaryName((TypeElement) e).toString().replace('.', '/');
        }

        @Override
        public Void visitMethod(MethodTree t, Void x) {
            ExecutableElement e = (ExecutableElement) trees.getElement(getCurrentPath());
            if (pos.getEndPosition(u, t) < 0 || elements.getOrigin(e) != Elements.Origin.EXPLICIT) return null;
            Meth m = begin(owner(), t.getName().toString(), desc(e), t);
            TypeElement c = (TypeElement) e.getEnclosingElement();
            if (!e.getModifiers().contains(Modifier.STATIC) && !e.getModifiers().contains(Modifier.PRIVATE) && e.getKind() == ElementKind.METHOD)
                supers(m, e, c, c.asType(), new HashSet<>());
            super.visitMethod(t, x);
            end();
            return null;
        }

        void supers(Meth m, ExecutableElement e, TypeElement c, TypeMirror at, Set<String> seen) {
            for (TypeMirror s : types.directSupertypes(at)) {
                TypeElement se = (TypeElement) types.asElement(s);
                if (!seen.add(se.getQualifiedName().toString())) continue;
                for (ExecutableElement o : ElementFilter.methodsIn(se.getEnclosedElements()))
                    if (o.getSimpleName().contentEquals(e.getSimpleName()) && elements.overrides(e, o, c))
                        out.print("S\t" + m.id + "\t" + elements.getBinaryName(se).toString().replace('.', '/') + "\t" + o.getSimpleName() + "\t" + desc(o) + "\n");
                supers(m, e, c, s, seen);
            }
        }

        @Override
        public Void visitBlock(BlockTree t, Void x) {
            boolean init = getCurrentPath().getParentPath().getLeaf() instanceof ClassTree;
            if (init) begin(owner(), t.isStatic() ? "<clinit>" : "<instance>", "()V", t);
            super.visitBlock(t, x);
            if (init) end();
            return null;
        }

        @Override
        public Void visitVariable(VariableTree t, Void x) {
            Element e = trees.getElement(getCurrentPath());
            if (e != null && e.getKind() != ElementKind.FIELD && e.getKind() != ElementKind.ENUM_CONSTANT && !stack.isEmpty()) {
                Var v = new Var();
                v.id = vid++;
                v.method = stack.peek().id;
                v.name = t.getName().toString();
                Tree parent = getCurrentPath().getParentPath().getLeaf();
                v.kind = e.getKind() == ElementKind.PARAMETER ? "param" : e.getKind() == ElementKind.EXCEPTION_PARAMETER ? "catch"
                        : parent instanceof ForLoopTree ? "for" : parent instanceof EnhancedForLoopTree ? "each" : "local";
                v.type = e.asType().toString();
                int from = (int) pos.getEndPosition(u, t.getType());
                while (!word(from, v.name)) from++;
                v.decl = from;
                v.s = from;
                v.e = pos.getEndPosition(u, parent instanceof CaseTree ? getCurrentPath().getParentPath().getParentPath().getLeaf() : parent);
                vars.put(e, v);
            }
            return super.visitVariable(t, x);
        }

        boolean word(int i, String w) {
            return text.startsWith(w, i) && !Character.isJavaIdentifierPart(text.charAt(i + w.length()))
                    && !Character.isJavaIdentifierPart(text.charAt(i - 1));
        }

        @Override
        public Void visitIdentifier(IdentifierTree t, Void x) {
            Element e = trees.getElement(getCurrentPath());
            Var v = e == null ? null : vars.get(e);
            if (v != null) {
                int p = (int) pos.getStartPosition(u, t);
                if (!word(p, v.name)) throw new IllegalStateException("position of " + v.name + " in " + u.getSourceFile());
                v.uses.add(p);
            } else if (!stack.isEmpty()) {
                stack.peek().names.add(t.getName().toString());
            }
            return super.visitIdentifier(t, x);
        }

        void call(Tree t, List<? extends ExpressionTree> args) {
            Element e = trees.getElement(getCurrentPath());
            if (!(e instanceof ExecutableElement) || args.isEmpty()) return;
            out.print("C\t" + pos.getStartPosition(u, t) + "\t" + elements.getBinaryName((TypeElement) e.getEnclosingElement()).toString().replace('.', '/')
                    + "\t" + e.getSimpleName() + "\t" + desc((ExecutableElement) e) + "\t"
                    + args.stream().map(z -> pos.getStartPosition(u, z) + "-" + pos.getEndPosition(u, z)).collect(Collectors.joining(",")) + "\n");
        }

        @Override
        public Void visitMethodInvocation(MethodInvocationTree t, Void x) {
            call(t, t.getArguments());
            return super.visitMethodInvocation(t, x);
        }

        @Override
        public Void visitNewClass(NewClassTree t, Void x) {
            call(t, t.getArguments());
            return super.visitNewClass(t, x);
        }
    }

    static String desc(ExecutableElement e) {
        StringBuilder sb = new StringBuilder("(");
        for (VariableElement p : e.getParameters()) sb.append(d(p.asType()));
        return sb.append(")").append(d(e.getReturnType())).toString();
    }

    static String d(TypeMirror t) {
        t = types.erasure(t);
        switch (t.getKind()) {
            case BOOLEAN: return "Z";
            case BYTE: return "B";
            case SHORT: return "S";
            case CHAR: return "C";
            case INT: return "I";
            case LONG: return "J";
            case FLOAT: return "F";
            case DOUBLE: return "D";
            case VOID: return "V";
            case ARRAY: return "[" + d(((ArrayType) t).getComponentType());
            default: return "L" + elements.getBinaryName((TypeElement) types.asElement(t)).toString().replace('.', '/') + ";";
        }
    }
}
