package deltacheck;

import java.io.PrintStream;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.function.UnaryOperator;

import tla2sany.semantic.ASTConstants;
import tla2sany.semantic.AtNode;
import tla2sany.semantic.DecimalNode;
import tla2sany.semantic.ExprNode;
import tla2sany.semantic.ExprOrOpArgNode;
import tla2sany.semantic.FormalParamNode;
import tla2sany.semantic.LetInNode;
import tla2sany.semantic.NumeralNode;
import tla2sany.semantic.OpApplNode;
import tla2sany.semantic.OpArgNode;
import tla2sany.semantic.OpDeclNode;
import tla2sany.semantic.OpDefNode;
import tla2sany.semantic.SemanticNode;
import tla2sany.semantic.StringNode;
import tla2sany.semantic.Subst;
import tla2sany.semantic.SubstInNode;
import tla2sany.semantic.SymbolNode;

import static deltacheck.Certificates.Group;

/**
 * Translation validation of the read/copy analysis against the Lean core (theory/lean/Core.lean).
 *
 * <p>With -Ddeltacheck.exportCore=true, every certified whole-action key is printed as a line
 * {@code DC_CORE <group> <reads> <copies> <term>}, where reads and copies are what the Java
 * analysis uses and the term is the action translated into Core's syntax:
 * {@code (G e) (A x e) (U x ...) (C a b) (D a b) (E e a)} over expressions
 * {@code (V x) (P x) (K) (F e e)}. The translation is independent of {@link Certificates}: it
 * walks SANY's tree itself, inlines user definitions (the semantics of TLA+ definitions and lazy
 * LET), applies INSTANCE substitutions, and encodes IF/CASE as guarded disjunctions. Constructs
 * outside the core are not translated: the line is {@code DC_CORE_SKIP <group> <reason>}.
 * theory/lean/Validate.lean then recomputes Core's R and C on each term and checks that the Java
 * sets satisfy the conditions of {@code DeltaCheck.Core.projectable_widen}.
 */
final class CoreExport {
    private static final int DEPTH = 64;
    private final List<String> schema;
    /** Configuration overrides: the replacing definition, or null for a configured value. */
    private final UnaryOperator<OpDefNode> resolve;

    /** Thrown for constructs outside the Lean core. */
    static final class Outside extends RuntimeException {
        Outside(String reason) {
            super(reason, null, false, false);
        }
    }

    /** What a formal parameter or substituted variable stands for: an argument in its own scope. */
    private record Binding(ExprOrOpArgNode argument, Map<SymbolNode, Binding> scope) {}

    CoreExport(List<String> schema, UnaryOperator<OpDefNode> resolve) {
        this.schema = schema;
        this.resolve = resolve;
    }

    static void export(Model model, List<Group> groups, UnaryOperator<OpDefNode> resolve, PrintStream out) {
        var exporter = new CoreExport(model.schema, resolve);
        for (Group group : groups) {
            if (group.version() == null) {
                continue;
            }
            var plan = group.witnesses();
            // Whole-action key. A planned group's action is the inner conjunction, so its peeled
            // existentials, calls and LETs are rebuilt around it: their domains and arguments are read.
            int[] reads = plan == null ? group.reads() : group.wholeReads();
            int[] residual = plan == null ? group.residual() : group.wholeResidual();
            if (reads == null || residual == null) {
                out.println("DC_CORE_SKIP " + group.name() + " no-whole-key");
            } else {
                exporter.emit(out, group.name(), reads, residual,
                    () -> plan == null ? exporter.action(group.action().pred, new HashMap<>(), List.of(), 0)
                        : exporter.wrap(plan.steps(), 0, new HashMap<>(), List.of(), group.action().pred));
            }
            // Effect key of a plan: the effect conjuncts, with every peeled key symbol free. Core's
            // theorem holds in any environment, i.e. for every value of the keys.
            if (plan != null) {
                exporter.emit(out, "plan:" + group.name(), group.reads(), group.residual(),
                    () -> exporter.effect(group.action().pred, plan));
            }
            // Filtered-row key: the transition, restricted to targets satisfying the predicate.
            if (group.filteredVersion() != null && group.targetPredicate() != null) {
                exporter.emit(out, "filtered:" + group.name(), group.filteredReads(), group.filteredResidual(),
                    () -> "(C " + (plan == null ? exporter.action(group.action().pred, new HashMap<>(), List.of(), 0)
                        : exporter.wrap(plan.steps(), 0, new HashMap<>(), List.of(), group.action().pred))
                        + " (G " + exporter.expression(group.targetPredicate().pred, true, new HashMap<>(), List.of(), 0)
                        + "))");
            }
        }
    }

    private void emit(PrintStream out, String name, int[] reads, int[] residual, java.util.function.Supplier<String> term) {
        String text;
        try {
            text = term.get();
        } catch (Outside outside) {
            out.println("DC_CORE_SKIP " + name + " " + outside.getMessage().replace(' ', '_'));
            return;
        }
        var written = new java.util.BitSet();
        for (int slot : residual) {
            written.set(slot);
        }
        var copies = new ArrayList<String>();
        for (int slot = 0; slot < schema.size(); slot++) {
            if (!written.get(slot)) {
                copies.add(schema.get(slot));
            }
        }
        var readNames = new ArrayList<String>();
        for (int slot : reads) {
            readNames.add(schema.get(slot));
        }
        out.println("DC_CORE " + name + " " + list(readNames) + " " + list(copies) + " " + text);
    }

    /** Rebuilds the layers a plan peeled (existentials, root calls, LETs) around its conjunction. */
    private String wrap(List<Certificates.Step> steps, int index, Map<SymbolNode, Binding> scope,
                        List<SymbolNode> binders, SemanticNode body) {
        if (index == steps.size()) {
            return action(body, scope, binders, 0);
        }
        var step = steps.get(index);
        if (step instanceof Certificates.Exists exists) {
            var apply = exists.quantifier();
            var symbols = apply.getBdedQuantSymbolLists();
            var bounds = apply.getBdedQuantBounds();
            var domains = new ArrayList<String>();
            var inner = new ArrayList<>(binders);
            for (int i = 0; i < symbols.length; i++) {
                for (FormalParamNode symbol : symbols[i]) {
                    domains.add(expression(bounds[i], false, scope, shifted(binders, inner.size() - binders.size()), 0));
                    inner.add(symbol);
                }
            }
            String result = wrap(steps, index + 1, scope, inner, body);
            for (int i = domains.size() - 1; i >= 0; i--) {
                result = "(E " + domains.get(i) + " " + result + ")";
            }
            return result;
        }
        if (step instanceof Certificates.Apply call) {
            var inner = new HashMap<>(scope);
            var params = call.definition().getParams();
            for (int i = 0; i < params.length; i++) {
                inner.put(params[i], new Binding(call.arguments().get(i), scope));
            }
            return wrap(steps, index + 1, inner, binders, body);
        }
        return wrap(steps, index + 1, scope, binders, body);
    }

    /** The effect conjuncts of a plan (its conjunction without the guards), keys free. */
    private String effect(SemanticNode body, Certificates.Witnesses plan) {
        var conjuncts = new ArrayList<ExprOrOpArgNode>();
        flatten(body, conjuncts);
        var guards = java.util.Collections.newSetFromMap(new java.util.IdentityHashMap<Object, Boolean>());
        guards.addAll(plan.guards());
        var effects = conjuncts.stream().filter(conjunct -> !guards.contains(conjunct)).toArray(ExprOrOpArgNode[]::new);
        return fold("C", effects, new HashMap<>(), List.copyOf(plan.keys()), 0);
    }

    private static void flatten(SemanticNode node, List<ExprOrOpArgNode> conjuncts) {
        if (node instanceof OpApplNode call && (call.getOperator().getName().toString().equals("\\land")
                || call.getOperator().getName().toString().equals("$ConjList"))) {
            for (var argument : call.getArgs()) {
                flatten(argument, conjuncts);
            }
            return;
        }
        conjuncts.add((ExprOrOpArgNode) node);
    }

    private static String list(List<String> names) {
        return names.isEmpty() ? "-" : String.join(",", names);
    }

    // ---- action level

    private String action(SemanticNode node, Map<SymbolNode, Binding> scope, List<SymbolNode> binders, int depth) {
        if (depth > DEPTH) {
            throw new Outside("recursion");
        }
        if (node instanceof LetInNode let) {
            return action(let.getBody(), scope, binders, depth + 1);
        }
        if (node instanceof SubstInNode subst) {
            return action(subst.getBody(), substituted(subst, scope), binders, depth + 1);
        }
        if (!(node instanceof OpApplNode apply)) {
            return "(G " + expression(node, false, scope, binders, depth) + ")";
        }
        SymbolNode operator = apply.getOperator();
        String name = operator.getName().toString();
        if (operator instanceof FormalParamNode parameter && scope.containsKey(parameter)) {
            var bound = scope.get(parameter);
            return action(bound.argument(), bound.scope(), binders, depth + 1);
        }
        if (operator instanceof OpDefNode original && original.getKind() == ASTConstants.UserDefinedOpKind) {
            OpDefNode def = resolve.apply(original);
            if (def == null) {
                return "(G (K))";
            }
            return action(def.getBody(), inline(def, apply, scope), binders, depth + 1);
        }
        var args = apply.getArgs();
        switch (name) {
            case "\\land", "$ConjList" -> {
                return fold("C", args, scope, binders, depth);
            }
            case "\\lor", "$DisjList" -> {
                return fold("D", args, scope, binders, depth);
            }
            case "$BoundedExists" -> {
                return exists(apply, scope, binders, depth);
            }
            case "$UnboundedExists", "$TemporalExists", "$TemporalForall", "ENABLED", "\\cdot",
                 "$SquareAct", "$AngleAct", "$WF", "$SF", "[]", "<>", "~>", "-+->" -> throw new Outside(name);
            case "UNCHANGED" -> {
                return "(U " + String.join(" ", unchangedVariables(args[0], scope, depth)) + ")";
            }
            case "$IfThenElse" -> {
                String condition = expression(args[0], false, scope, binders, depth);
                return "(D (C (G " + condition + ") " + action(args[1], scope, binders, depth + 1) + ") (C (G "
                    + condition + ") " + action(args[2], scope, binders, depth + 1) + "))";
            }
            case "$Case" -> {
                return caseAction(args, scope, binders, depth);
            }
            case "=" -> {
                String variable = primedVariable(args[0], scope);
                if (variable != null) {
                    return "(A " + variable + " " + expression(args[1], false, scope, binders, depth) + ")";
                }
                return "(G " + expression(node, false, scope, binders, depth) + ")";
            }
            default -> {
                return "(G " + expression(node, false, scope, binders, depth) + ")";
            }
        }
    }

    private String fold(String constructor, ExprOrOpArgNode[] args, Map<SymbolNode, Binding> scope,
                        List<SymbolNode> binders, int depth) {
        if (args.length == 0) {
            throw new Outside("empty-junction");
        }
        String result = action(args[args.length - 1], scope, binders, depth + 1);
        for (int i = args.length - 2; i >= 0; i--) {
            result = "(" + constructor + " " + action(args[i], scope, binders, depth + 1) + " " + result + ")";
        }
        return result;
    }

    private String exists(OpApplNode apply, Map<SymbolNode, Binding> scope, List<SymbolNode> binders, int depth) {
        if (apply.getUnbdedQuantSymbols() != null && apply.getUnbdedQuantSymbols().length > 0) {
            throw new Outside("unbounded-exists");
        }
        var symbols = apply.getBdedQuantSymbolLists();
        var bounds = apply.getBdedQuantBounds();
        var tuples = apply.isBdedQuantATuple();
        var domains = new ArrayList<String>();
        var inner = new ArrayList<>(binders);
        for (int i = 0; i < symbols.length; i++) {
            if (tuples != null && tuples[i]) {
                throw new Outside("tuple-binder");
            }
            // \E x, y \in S : each symbol ranges over S, evaluated in the scope outside the quantifier
            // (SANY rejects bounds that mention a symbol of the same quantifier).
            for (FormalParamNode symbol : symbols[i]) {
                domains.add(expression(bounds[i], false, scope, shifted(binders, inner.size() - binders.size()), depth));
                inner.add(symbol);
            }
        }
        String body = action(apply.getArgs()[0], scope, inner, depth + 1);
        for (int i = domains.size() - 1; i >= 0; i--) {
            body = "(E " + domains.get(i) + " " + body + ")";
        }
        return body;
    }

    /** The outer binders seen from n binders deeper: same symbols, indices shifted by n. */
    private static List<SymbolNode> shifted(List<SymbolNode> binders, int n) {
        var result = new ArrayList<SymbolNode>(binders);
        for (int i = 0; i < n; i++) {
            result.add(null);
        }
        return result;
    }

    private String caseAction(ExprOrOpArgNode[] arms, Map<SymbolNode, Binding> scope, List<SymbolNode> binders,
                              int depth) {
        var guards = new ArrayList<String>();
        var terms = new ArrayList<String>();
        for (var armNode : arms) {
            var pair = ((OpApplNode) armNode).getArgs();
            String body = action(pair[1], scope, binders, depth + 1);
            if (pair[0] != null) {
                guards.add(expression(pair[0], false, scope, binders, depth));
            }
            String condition = guards.isEmpty() ? "(K)" : guards.get(0);
            for (int i = 1; i < guards.size(); i++) {
                condition = "(F " + guards.get(i) + " " + condition + ")";
            }
            terms.add("(C (G " + condition + ") " + body + ")");
        }
        if (terms.isEmpty()) {
            throw new Outside("empty-case");
        }
        String result = terms.get(terms.size() - 1);
        for (int i = terms.size() - 2; i >= 0; i--) {
            result = "(D " + terms.get(i) + " " + result + ")";
        }
        return result;
    }

    private List<String> unchangedVariables(ExprOrOpArgNode node, Map<SymbolNode, Binding> scope, int depth) {
        if (depth > DEPTH) {
            throw new Outside("recursion");
        }
        if (node instanceof OpApplNode apply) {
            SymbolNode operator = apply.getOperator();
            if (operator instanceof OpDeclNode decl && decl.getKind() == ASTConstants.VariableDeclKind) {
                return List.of(variable(decl));
            }
            if (operator instanceof FormalParamNode parameter && scope.containsKey(parameter)) {
                var bound = scope.get(parameter);
                return unchangedVariables(bound.argument(), bound.scope(), depth + 1);
            }
            if (operator instanceof OpDeclNode decl && scope.containsKey(decl)) {
                var bound = scope.get(decl);
                return unchangedVariables(bound.argument(), bound.scope(), depth + 1);
            }
            if (operator.getName().toString().equals("$Tuple")) {
                var variables = new ArrayList<String>();
                for (var arg : apply.getArgs()) {
                    variables.addAll(unchangedVariables(arg, scope, depth + 1));
                }
                return variables;
            }
            if (operator instanceof OpDefNode original && original.getKind() == ASTConstants.UserDefinedOpKind
                    && resolve.apply(original) != null) {
                OpDefNode def = resolve.apply(original);
                return unchangedVariables(def.getBody(), inline(def, apply, scope), depth + 1);
            }
        }
        if (node instanceof SubstInNode subst) {
            return unchangedVariables(subst.getBody(), substituted(subst, scope), depth + 1);
        }
        throw new Outside("unchanged-of-expression");
    }

    private String primedVariable(ExprOrOpArgNode node, Map<SymbolNode, Binding> scope) {
        if (node instanceof OpApplNode apply && apply.getOperator().getName().toString().equals("'")
                && apply.getArgs()[0] instanceof OpApplNode inner
                && inner.getOperator() instanceof OpDeclNode decl
                && decl.getKind() == ASTConstants.VariableDeclKind && !scope.containsKey(decl)) {
            return variable(decl);
        }
        return null;
    }

    // ---- expressions: only which variables occur, unprimed or primed, matters to R and C

    private String expression(SemanticNode node, boolean primed, Map<SymbolNode, Binding> scope,
                              List<SymbolNode> binders, int depth) {
        if (depth > DEPTH) {
            throw new Outside("recursion");
        }
        if (node == null || node instanceof NumeralNode || node instanceof StringNode
                || node instanceof DecimalNode || node instanceof AtNode) {
            return "(K)";
        }
        if (node instanceof LetInNode let) {
            return expression(let.getBody(), primed, scope, binders, depth + 1);
        }
        if (node instanceof SubstInNode subst) {
            return expression(subst.getBody(), primed, substituted(subst, scope), binders, depth + 1);
        }
        if (node instanceof OpArgNode argument) {
            SymbolNode operator = argument.getOp();
            if (operator instanceof OpDefNode def && def.getKind() == ASTConstants.UserDefinedOpKind) {
                // An operator passed as an argument: everything its body may read.
                return expression(def.getBody(), primed, scope, binders, depth + 1);
            }
            return "(K)";
        }
        if (!(node instanceof OpApplNode apply)) {
            throw new Outside("node-" + node.getClass().getSimpleName());
        }
        SymbolNode operator = apply.getOperator();
        String name = operator.getName().toString();
        var parts = new ArrayList<String>();
        if (operator instanceof OpDeclNode decl) {
            if (scope.containsKey(decl)) {
                var bound = scope.get(decl);
                return expression(bound.argument(), primed, bound.scope(), binders, depth + 1);
            }
            if (decl.getKind() == ASTConstants.VariableDeclKind) {
                return (primed ? "(P " : "(V ") + variable(decl) + ")";
            }
            return "(K)";
        }
        if (operator instanceof FormalParamNode parameter && binders.contains(parameter)
                && !scope.containsKey(parameter)) {
            return "(B " + (binders.size() - 1 - binders.lastIndexOf(parameter)) + ")";
        }
        if (operator instanceof FormalParamNode parameter) {
            if (scope.containsKey(parameter)) {
                var bound = scope.get(parameter);
                parts.add(expression(bound.argument(), primed, bound.scope(), binders, depth + 1));
            }
        } else if (operator instanceof OpDefNode original && original.getKind() == ASTConstants.UserDefinedOpKind
                && !standard(original)) {
            OpDefNode def = resolve.apply(original);
            if (def == null) {
                // Replaced by a configured value: a constant, whatever the arguments.
                return "(K)";
            }
            parts.add(expression(def.getBody(), primed, inline(def, apply, scope), binders, depth + 1));
        } else {
            switch (name) {
                case "'" -> {
                    return expression(apply.getArgs()[0], true, scope, binders, depth + 1);
                }
                case "UNCHANGED" -> {
                    for (String variable : unchangedVariables(apply.getArgs()[0], scope, depth + 1)) {
                        parts.add("(F (P " + variable + ") (V " + variable + "))");
                    }
                }
                case "ENABLED", "\\cdot", "$SquareAct", "$AngleAct", "$WF", "$SF", "[]", "<>", "~>", "-+->",
                     "$TemporalExists", "$TemporalForall" -> throw new Outside(name);
                default -> { }
            }
        }
        // Builtins, and the arguments of any application: everything they may read.
        if (!(operator instanceof OpDefNode def && def.getKind() == ASTConstants.UserDefinedOpKind && !standard(def))
                && !(operator instanceof FormalParamNode)) {
            for (var arg : apply.getArgs()) {
                parts.add(expression(arg, primed, scope, binders, depth + 1));
            }
        }
        if (apply.getBdedQuantBounds() != null) {
            for (var bound : apply.getBdedQuantBounds()) {
                parts.add(expression(bound, primed, scope, binders, depth + 1));
            }
        }
        if (parts.isEmpty()) {
            return "(K)";
        }
        String result = parts.get(parts.size() - 1);
        for (int i = parts.size() - 2; i >= 0; i--) {
            result = "(F " + parts.get(i) + " " + result + ")";
        }
        return result;
    }

    private static final java.util.Set<String> STANDARD = java.util.Set.of("Naturals", "Integers", "Reals",
        "Sequences", "FiniteSets", "Bags", "TLC", "TLCExt", "Json", "Randomization", "Functions",
        "SequencesExt", "FiniteSetsExt", "Folds", "Relation", "Graphs");

    /** A definition from a standard or community module: a pure function of its arguments. */
    private static boolean standard(OpDefNode def) {
        var module = def.getOriginallyDefinedInModuleNode();
        return module != null && STANDARD.contains(module.getName().toString());
    }

    // ---- scopes

    private Map<SymbolNode, Binding> inline(OpDefNode def, OpApplNode apply, Map<SymbolNode, Binding> scope) {
        if (def.getInRecursive()) {
            throw new Outside("recursive-" + def.getName());
        }
        var inner = new HashMap<>(scope);
        var params = def.getParams();
        var args = apply.getArgs();
        for (int i = 0; i < params.length; i++) {
            inner.put(params[i], new Binding(args[i], scope));
        }
        return inner;
    }

    private Map<SymbolNode, Binding> substituted(SubstInNode subst, Map<SymbolNode, Binding> scope) {
        var inner = new HashMap<>(scope);
        for (Subst substitution : subst.getSubsts()) {
            inner.put(substitution.getOp(), new Binding((ExprNode) substitution.getExpr(), scope));
        }
        return inner;
    }

    private String variable(OpDeclNode decl) {
        String name = decl.getName().toString();
        if (!schema.contains(name)) {
            throw new Outside("unknown-variable-" + name);
        }
        return name;
    }
}
