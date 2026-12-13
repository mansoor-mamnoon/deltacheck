package deltacheck;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.BitSet;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.List;
import java.util.Set;
import java.util.TreeSet;

import tla2sany.semantic.ExprNode;
import tla2sany.semantic.LetInNode;
import tla2sany.semantic.ModuleNode;
import tla2sany.semantic.OpApplNode;
import tla2sany.semantic.OpArgNode;
import tla2sany.semantic.OpDefNode;
import tla2sany.semantic.SemanticNode;
import tla2sany.semantic.SymbolNode;
import tla2sany.st.Location;
import tlc2.tool.Action;
import tlc2.tool.BuiltInOPs;
import tlc2.util.Context;
import tlc2.util.Vect;
import tlc2.value.impl.BoolValue;
import tlc2.value.impl.IntValue;
import tlc2.value.impl.ModelValue;
import tlc2.value.impl.SetEnumValue;
import tlc2.value.impl.StringValue;
import tlc2.value.impl.Value;
import util.FilenameToStream.TLAFile;

import static tla2sany.semantic.LevelConstants.ActionLevel;
import static tla2sany.semantic.LevelConstants.VariableLevel;
import static tlc2.tool.ToolGlobals.*;

final class Certificates {
    /**
     * Test-only fault injection. Each mutant weakens one obligation of the certificate compiler;
     * scripts/mutants.sh requires the differential suite to catch every one of them.
     */
    static final String MUTANT = System.getProperty("deltacheck.mutant", "");
    private static final Set<String> PURE_MODULES = Set.of("Naturals", "Integers", "Sequences", "FiniteSets", "Bags", "TLC", "TLCExt", "Json");
    /**
     * TLC's module mixes pure operators with effectful or run-dependent ones (Print, Assert,
     * TLCGet/TLCSet, RandomElement, JavaTime, ...). Importing it is allowed; only these pure,
     * deterministic operators are certified, and a group that calls any other falls back.
     */
    private static final Set<String> PURE_TLC = Set.of(":>", "@@", "Permutations", "SortSeq", "ToString");
    private final Model model;
    private final ModuleNode root;
    /** Source lines of the root and of every user module it extends, by module name. */
    private final Map<String, List<String>> texts = new HashMap<>();
    private final Set<ModuleNode> userModules = new HashSet<>();
    private final Map<String, ConfigValue> configuration;
    private final Map<String, String> overrides;
    private String configurationProblem = "";
    private final boolean factorTargets;
    private final boolean factorGuards = Boolean.parseBoolean(
        System.getProperty("deltacheck.factorGuards", "true"));
    private final boolean certifiedEnvironment;
    /** Why the revision falls back to native evaluation, or null. */
    final String environmentReason;

    record ConfigValue(String tag, Object value) {}
    record Binding(String name, ConfigValue value) {}
    record Version(String root, List<String> schema, List<Binding> constants, List<String> definitions) {}
    record RowVersion(Version action, Version targetPredicate) {}
    /** One peeled layer between an action definition and its guarded conjunction. */
    sealed interface Step permits Exists, Apply, Let {}
    /** A bounded existential; its bound symbols become part of the effect key. */
    record Exists(OpApplNode quantifier, List<SymbolNode> symbols) implements Step {}
    /** A call to a root operator; its formal parameters become part of the effect key. */
    record Apply(OpDefNode definition, List<ExprNode> arguments) implements Step {}
    /** Nullary LET definitions, bound lazily as TLC does. */
    record Let(List<OpDefNode> definitions) implements Step {}
    /**
     * A plan that evaluates the state-level guards fresh at every source and memoizes only the
     * action-level effect, keyed by its projected reads and the values of every peeled symbol.
     */
    record Witnesses(List<Step> steps, List<ExprNode> guards, List<SymbolNode> keys) {}
    /**
     * An action group. For a planned group, version/reads/residual describe the effect table and
     * whole* describe a whole-action table that is consulted first: it hits whenever guards and
     * effect are both unchanged, at the cost of one lookup per state, and the plan is used only on
     * its misses (in particular after a guard edit).
     */
    record Group(String name, Action action, Version version, RowVersion rowVersion,
                 Action targetPredicate, Witnesses witnesses, int[] reads, int[] residual,
                 Version wholeVersion, int[] wholeReads, int[] wholeResidual,
                 Version filteredVersion, int[] filteredReads, int[] filteredResidual) {
        Group(String name, Action action, Version version, RowVersion rowVersion,
              Action targetPredicate, Witnesses witnesses, int[] reads, int[] residual) {
            this(name, action, version, rowVersion, targetPredicate, witnesses, reads, residual, null, null, null);
        }

        Group(String name, Action action, Version version, RowVersion rowVersion,
              Action targetPredicate, Witnesses witnesses, int[] reads, int[] residual,
              Version wholeVersion, int[] wholeReads, int[] wholeResidual) {
            this(name, action, version, rowVersion, targetPredicate, witnesses, reads, residual,
                wholeVersion, wholeReads, wholeResidual, null, null, null);
        }

        /**
         * A table of successors already filtered by the target restriction, certified by both the
         * action and the restriction. Its key covers the action's reads and every slot the
         * restriction reads that the action copies from the source.
         */
        Group withFilter(Version version, int[] reads, int[] residual) {
            return new Group(name, action, this.version, rowVersion, targetPredicate, witnesses, this.reads,
                this.residual, wholeVersion, wholeReads, wholeResidual, version, reads, residual);
        }
    }

    Certificates(Model model, Path file) throws IOException {
        this.model = model;
        root = model.tool.getSpecProcessor().getRootModule();
        texts.put(root.getName().toString(), Files.readAllLines(file));
        userModules.add(root);
        var cfg = model.tool.getModelConfig();
        overrides = Map.copyOf(cfg.getOverrides());
        configuration = readConfiguration(cfg.getConstants());
        factorTargets = Boolean.parseBoolean(System.getProperty("deltacheck.factorTargets", "true"));
        var modules = model.tool.getSpecProcessor().getModuleTbl().getModuleNodes();
        String reason = null;
        if (configuration == null) {
            reason = "configuration: " + configurationProblem;
        } else if (!cfg.getModOverrides().isEmpty() || !cfg.getModConstants().isEmpty()) {
            reason = "configuration overrides an operator of another module";
        } else if (cfg.getOverrides().values().stream().anyMatch(target -> root.getOpDef(target) == null)) {
            reason = "configuration overrides with an unknown definition";
        } else {
            for (var module : modules) {
                if (module != root && !officialModule(module) && !userModule(module, file)) {
                    reason = "module " + module.getName() + " is neither standard nor certifiable";
                    break;
                }
            }
        }
        environmentReason = reason;
        certifiedEnvironment = reason == null;
    }

    private Map<String, ConfigValue> readConfiguration(Vect<?> assignments) {
        var declared = new HashSet<String>();
        var overridden = model.tool.getModelConfig().getOverrides().keySet();
        // Constants may be declared in any module the root extends or instantiates.
        var all = new ArrayList<>(Arrays.asList(root.getConstantDecls()));
        for (var module : model.tool.getSpecProcessor().getModuleTbl().getModuleNodes()) {
            all.addAll(Arrays.asList(module.getConstantDecls()));
        }
        for (var constant : all) {
            if (constant.getArity() != 0 && !overridden.contains(constant.getName().toString())) {
                configurationProblem = "constant " + constant.getName() + " takes arguments";
                return null;
            }
            declared.add(constant.getName().toString());
        }
        var bindings = new HashMap<String, ConfigValue>();
        for (int i = 0; i < assignments.size(); i++) {
            // TLC also lets a configuration replace a nullary definition with a value.
            if (!(assignments.elementAt(i) instanceof Vect<?> fields) || fields.size() != 2
                    || !(fields.elementAt(0) instanceof String name)
                    || !(declared.contains(name) || (root.getOpDef(name) != null && root.getOpDef(name).getArity() == 0))
                    || !(fields.elementAt(1) instanceof Value value)) {
                configurationProblem = "assignment " + assignments.elementAt(i) + " is not to a declared constant";
                return null;
            }
            ConfigValue encoded = encode(value);
            if (encoded == null || bindings.putIfAbsent(name, encoded) != null) {
                configurationProblem = "constant " + name + " cannot be encoded or is assigned twice";
                return null;
            }
        }
        return Map.copyOf(bindings);
    }

    private static ConfigValue encode(Value value) {
        return switch (value) {
            case IntValue atom -> new ConfigValue("int", atom.val);
            case BoolValue atom -> new ConfigValue("bool", atom.val);
            case StringValue atom -> new ConfigValue("string", atom.val.toString());
            case ModelValue atom -> new ConfigValue("model", atom.val.toString());
            case SetEnumValue set -> {
                var values = new ArrayList<ConfigValue>();
                for (Value child : set.elems.toArray()) {
                    ConfigValue encoded = encode(child);
                    if (encoded == null) {
                        yield null;
                    }
                    values.add(encoded);
                }
                yield new ConfigValue("set", List.copyOf(values));
            }
            // Tuples, records and functions: TLC's printed form, which is injective on values.
            default -> new ConfigValue("printed:" + value.getClass().getSimpleName(), value.toString());
        };
    }

    /**
     * A module the root EXTENDS from its own directory. Its definitions are certified by source
     * text, like the root's, keyed by module name. Instances and inner modules stay rejected.
     */
    private boolean userModule(ModuleNode module, Path rootFile) {
        Path candidate = localFile(module, rootFile);
        if (candidate == null) {
            return false;
        }
        try {
            texts.put(module.getName().toString(), Files.readAllLines(candidate));
        } catch (IOException | RuntimeException ex) {
            return false;
        }
        userModules.add(module);
        return true;
    }

    private Path localFile(ModuleNode module, Path rootFile) {
        String name = module.getName().toString();
        Path candidate = rootFile.toAbsolutePath().getParent().resolve(name + ".tla");
        var input = model.tool.getResolver().resolve(name + ".tla", true);
        try {
            if (!(input instanceof TLAFile resource) || resource.isLibraryModule()
                    || !Files.isSameFile(resource.toPath(), candidate)) {
                return null;
            }
            return candidate;
        } catch (IOException | RuntimeException ex) {
            return null;
        }
    }

    private boolean user(ModuleNode module) {
        return module != null && userModules.contains(module);
    }

    private boolean officialModule(ModuleNode module) {
        String name = module.getName().toString();
        if (!PURE_MODULES.contains(name)) {
            return false;
        }
        var input = model.tool.getResolver().resolve(name + ".tla", true);
        return input instanceof TLAFile resource && resource.isLibraryModule()
            && resource.hasLibraryPath()
            && resource.getLibraryPath().toString().endsWith("!/tla2sany/StandardModules/" + name + ".tla");
    }

    /**
     * Certificates of the configured state constraints, or null if one cannot be certified.
     * An unconstrained model has an empty list.
     */
    List<Version> constraints() {
        return certify(model.tool.getModelConfig().getConstraints());
    }

    /** Certificates of the configured invariants, or null if one cannot be certified. */
    List<Version> invariants() {
        return certify(model.tool.getModelConfig().getInvariants());
    }

    /** Certificate of the initial predicate, or null. */
    List<Version> init() {
        var names = new Vect<String>();
        names.addElement(model.tool.getModelConfig().getInit());
        return certify(names);
    }

    private List<Version> certify(Vect<?> names) {
        var result = new ArrayList<Version>();
        for (int i = 0; i < names.size(); i++) {
            var def = names.elementAt(i) instanceof String name ? root.getOpDef(name) : null;
            var scan = new Scan();
            if (!certifiedEnvironment || def == null || !scan.definition(def, false)) {
                return null;
            }
            result.add(scan.version());
        }
        return List.copyOf(result);
    }

    /**
     * Concurrent fresh evaluations need no read/copy proof or cross-revision
     * identity. Check the reachable operator bodies for nonlocal effects only.
     * This never authorizes a cache hit or changes a group certificate.
     */
    boolean parallelSafe(Path source) {
        var cfg = model.tool.getModelConfig();
        if (!overrides.isEmpty() || !cfg.getModOverrides().isEmpty() || !cfg.getModConstants().isEmpty()) {
            return false;
        }
        // An uncertifiable configuration can have stopped module discovery early.
        var modules = new HashSet<>(userModules);
        for (var module : model.tool.getSpecProcessor().getModuleTbl().getModuleNodes()) {
            if (!modules.contains(module) && !officialModule(module)) {
                if (localFile(module, source) == null) {
                    return false;
                }
                modules.add(module);
            }
        }
        var scan = new Effects(modules);
        if (!scan.operator(root.getOpDef(cfg.getNext()))) {
            return false;
        }
        for (var names : List.of(cfg.getInvariants(), cfg.getConstraints())) {
            for (int i = 0; i < names.size(); i++) {
                if (!(names.elementAt(i) instanceof String name) || !scan.operator(root.getOpDef(name))) {
                    return false;
                }
            }
        }
        return true;
    }

    private final class Effects {
        private final Set<ModuleNode> modules;
        private final Set<OpDefNode> visited = new HashSet<>();

        Effects(Set<ModuleNode> modules) {
            this.modules = modules;
        }

        boolean operator(SymbolNode symbol) {
            if (symbol == null) {
                return false;
            }
            if (!(symbol instanceof OpDefNode def) || def.getKind() == BuiltInKind) {
                return switch (symbol.getKind()) {
                    case BuiltInKind, VariableDeclKind, FormalParamKind, BoundSymbolKind -> true;
                    case ConstantDeclKind -> symbol.getArity() == 0;
                    default -> false;
                };
            }
            if (!visited.add(def)) {
                return true;
            }
            ModuleNode origin = def.getOriginallyDefinedInModuleNode();
            if (modules.contains(origin)) {
                return def.getBody() != null && expression(def.getBody());
            }
            if (origin == null || !officialModule(origin)) {
                return false;
            }
            return switch (origin.getName().toString()) {
                case "TLC" -> PURE_TLC.contains(def.getName().toString());
                case "TLCExt", "Json" -> false;
                default -> true;
            };
        }

        boolean expression(SemanticNode node) {
            if (node == null) {
                return false;
            }
            if (node instanceof LetInNode let) {
                return Arrays.stream(let.getLets()).allMatch(this::operator) && expression(let.getBody());
            }
            // Formal operators are safe only because all actual operators are
            // checked here and configuration substitutions are excluded.
            if (node instanceof OpArgNode arg) {
                return operator(arg.getOp());
            }
            if (node instanceof OpApplNode call) {
                var bounds = call.getBdedQuantBounds();
                return operator(call.getOperator())
                    && (bounds == null || Arrays.stream(bounds).allMatch(this::expression))
                    && Arrays.stream(call.getArgs()).allMatch(this::expression);
            }
            return switch (node.getKind()) {
                case NumeralKind, StringKind, AtNodeKind -> true;
                default -> false;
            };
        }
    }

    List<Group> groups() {
        var next = root.getOpDef(model.tool.getModelConfig().getNext());
        var disjuncts = new ArrayList<ExprNode>();
        if (!certifiedEnvironment || next == null || replaced(next.getName().toString())
                || !split(next.getBody(), disjuncts)) {
            var nativeActions = model.tool.getActions();
            var fresh = new ArrayList<Group>(nativeActions.length);
            for (int i = 0; i < nativeActions.length; i++) {
                fresh.add(new Group("uncached-" + i, nativeActions[i], null, null, null, null, null, null));
            }
            return fresh;
        }
        var groups = new ArrayList<Group>();
        var names = new HashSet<String>();
        for (int i = 0; i < disjuncts.size(); i++) {
            var disjunct = disjuncts.get(i);
            OpDefNode def = rootNullary(disjunct);
            Group group = def != null && names.add(def.getName().toString()) ? group(def)
                : expressionGroup(next.getName() + "#" + i, disjunct, next);
            groups.add(group);
        }
        return groups;
    }

    /** Splits a disjunction into its disjuncts; every disjunct must be an expression. */
    private boolean split(SemanticNode node, List<ExprNode> disjuncts) {
        if (node instanceof OpApplNode call && (opcode(call) == OPCODE_dl || opcode(call) == OPCODE_lor)) {
            return Arrays.stream(call.getArgs()).allMatch(argument -> split(argument, disjuncts));
        }
        if (node instanceof ExprNode expression) {
            disjuncts.add(expression);
            return true;
        }
        return false;
    }

    /**
     * A disjunct of Next that is not a named nullary definition, e.g. \E self \in ProcSet : p(self).
     * It is certified by its own text and the definitions it reaches, like a definition body.
     */
    private Group expressionGroup(String name, ExprNode body, OpDefNode owner) {
        var scan = new Scan();
        boolean sliced;
        try {
            scan.sources.add("disjunct:" + slice(body.getLocation()));
            sliced = true;
        } catch (IndexOutOfBoundsException | IllegalArgumentException ex) {
            sliced = false;
        }
        var action = new Action(model.tool, body, Context.Empty, owner);
        if (!sliced || !scan.expression(body, true)) {
            return new Group(name, action, null, null, null, null, scan.reads.stream().toArray(), residual(scan));
        }
        return executableGroup(name, body, action, null, scan, null, null);
    }

    private Group group(OpDefNode def) {
        return factorTargets ? factoredGroup(def) : wholeGroup(def);
    }

    private Group factoredGroup(OpDefNode def) {
        if (def.getBody() instanceof OpApplNode conjunction && conjunction.getArgs().length == 2
                && (opcode(conjunction) == OPCODE_land || opcode(conjunction) == OPCODE_cl)
                && conjunction.getArgs()[1] instanceof OpApplNode primed
                && opcode(primed) == OPCODE_prime) {
            OpDefNode action = rootNullary(conjunction.getArgs()[0]);
            OpDefNode predicate = rootNullary(primed.getArgs()[0]);
            if (action != null && predicate != null && predicate.getLevel() <= VariableLevel) {
                var transitionScan = new Scan();
                var predicateScan = new Scan();
                if (transitionScan.definition(action, true) && predicateScan.definition(predicate, false)) {
                    var group = executableGroup(def.getName().toString(), action, transitionScan,
                        predicateScan.version(), executable(predicate));
                    return filtered(group, transitionScan, predicateScan);
                }
            }
        }
        return wholeGroup(def);
    }

    /**
     * For translation validation: how the configuration replaces a definition. Returns the
     * definition itself if not replaced, the replacing definition for {@code Op <- Other}, and
     * null when it is replaced by a configured value (a constant to TLC).
     */
    OpDefNode resolveOverride(OpDefNode def) {
        String name = def.getName().toString();
        if (overrides.containsKey(name)) {
            var replacement = root.getOpDef(overrides.get(name));
            if (replacement == null) {
                throw new IllegalStateException("unknown override target " + overrides.get(name));
            }
            return replacement;
        }
        if (configuration != null && configuration.containsKey(name)) {
            return null;
        }
        return def;
    }

    /** Whether the configuration replaces this definition, by another definition or by a value. */
    private boolean replaced(String name) {
        return overrides.containsKey(name) || (configuration != null && configuration.containsKey(name));
    }

    /** A nullary user definition referenced by node, unless the configuration overrides it. */
    private OpDefNode rootNullary(SemanticNode node) {
        if (node instanceof OpApplNode call && call.getOperator() instanceof OpDefNode def
                && def.getArity() == 0 && user(def.getOriginallyDefinedInModuleNode())
                && def.getSource() == def && !replaced(def.getName().toString())) {
            return def;
        }
        return null;
    }

    private Group wholeGroup(OpDefNode def) {
        var scan = new Scan();
        if (!scan.definition(def, true)) {
            return new Group(def.getName().toString(), executable(def), null, null, null, null,
                scan.reads.stream().toArray(), residual(scan));
        }
        return executableGroup(def.getName().toString(), def, scan, null, null);
    }

    private Group filtered(Group group, Scan action, Scan predicate) {
        if (Boolean.getBoolean("deltacheck.noFilteredRows")) {
            return group;
        }
        var bindings = new TreeSet<String>(action.constants);
        bindings.addAll(predicate.constants);
        var definitions = new ArrayList<>(action.sources);
        definitions.add("restricted-by:");
        definitions.addAll(predicate.sources);
        var version = new Version(root.getName().toString(), model.schema,
            bindings.stream().map(name -> new Binding(name, configuration.get(name))).toList(), List.copyOf(definitions));
        int[] residual = residual(action);
        var keyed = (BitSet) action.reads.clone();
        if (!MUTANT.equals("filtered-without-predicate-reads")) {
            var predicateReads = (BitSet) predicate.reads.clone();
            for (int slot : residual) {
                predicateReads.clear(slot);
            }
            keyed.or(predicateReads);
        }
        var viaCopy = (BitSet) action.primed.clone();
        viaCopy.and(action.copies);
        keyed.or(viaCopy);
        return group.withFilter(version, keyed.stream().toArray(), residual);
    }

    private Group executableGroup(String name, OpDefNode definition, Scan whole,
                                  Version predicateVersion, Action predicate) {
        return executableGroup(name, definition.getBody(), executable(definition), definition, whole,
            predicateVersion, predicate);
    }

    private Group executableGroup(String name, ExprNode body, Action executable, OpDefNode definition,
                                  Scan whole, Version predicateVersion, Action predicate) {
        Version version = whole.version();
        var row = new RowVersion(version, MUTANT.equals("filtered-rows") ? null : predicateVersion);
        var plan = factorGuards ? new Planner().plan(body, definition) : null;
        if (plan != null) {
            var effect = new Scan();
            // The certificate names how each key position is bound and carries the exact text of
            // every effect conjunct; referenced definitions are added by the scan itself.
            if (!MUTANT.equals("no-key-descriptors")) {
                effect.sources.add("witness-keys:" + plan.descriptors);
            }
            boolean sliced = true;
            for (var conjunct : plan.effects) {
                try {
                    String text = slice(conjunct.getLocation());
                    if (!MUTANT.equals("no-effect-text")) {
                        effect.sources.add("effect:" + text);
                    }
                } catch (IndexOutOfBoundsException | IllegalArgumentException ex) {
                    sliced = false;
                }
            }
            if (sliced && plan.effects.stream().allMatch(conjunct -> effect.expression(conjunct, true))) {
                var conjunction = new Action(model.tool, plan.body, Context.Empty, definition);
                boolean twoLevel = !Boolean.getBoolean("deltacheck.planOnly");
                return new Group(name, conjunction, effect.version(), row, predicate,
                    new Witnesses(List.copyOf(plan.steps), List.copyOf(plan.guards), List.copyOf(plan.keys)),
                    reads(effect), residual(effect),
                    twoLevel ? (MUTANT.equals("whole-without-guards") ? effect.version() : version) : null,
                    twoLevel ? reads(whole) : null, twoLevel ? residual(whole) : null);
            }
        }
        return new Group(name, executable, version, row, predicate, null,
            reads(whole), residual(whole));
    }

    /**
     * Peels existentials, root operator calls and nullary LETs down to a conjunction whose leading
     * state-level conjuncts are guards and whose remaining conjuncts form the effect. A source
     * evaluates guards first, as TLC would, so an effect is only computed when all guards hold.
     */
    private final class Planner {
        final List<Step> steps = new ArrayList<>();
        final List<SymbolNode> keys = new ArrayList<>();
        final List<String> descriptors = new ArrayList<>();
        final List<ExprNode> guards = new ArrayList<>();
        final List<ExprNode> effects = new ArrayList<>();
        final Set<OpDefNode> expanding = new HashSet<>();
        ExprNode body;

        Planner plan(ExprNode body, OpDefNode owner) {
            expanding.add(owner);
            return peel(body) && !guards.isEmpty() && !effects.isEmpty()
                && (steps.stream().anyMatch(step -> !(step instanceof Let))) ? this : null;
        }

        private boolean peel(ExprNode node) {
            if (node instanceof LetInNode let) {
                var definitions = Arrays.asList(let.getLets());
                if (definitions.stream().anyMatch(def -> def.getArity() != 0 || def.getInRecursive())) {
                    return false;
                }
                steps.add(new Let(List.copyOf(definitions)));
                return peel(let.getBody());
            }
            if (!(node instanceof OpApplNode call)) {
                return false;
            }
            int opcode = opcode(call);
            if (opcode == OPCODE_be) {
                var tuples = call.isBdedQuantATuple();
                for (int t = 0; tuples != null && t < tuples.length; t++) {
                    if (tuples[t]) {
                        return false;
                    }
                }
                if (Arrays.stream(call.getBdedQuantBounds()).anyMatch(b -> b.getLevel() > VariableLevel)
                        || !(call.getArgs()[0] instanceof ExprNode inner)) {
                    return false;
                }
                var symbols = new ArrayList<SymbolNode>();
                for (var list : call.getBdedQuantSymbolLists()) {
                    symbols.addAll(Arrays.asList(list));
                }
                steps.add(new Exists(call, List.copyOf(symbols)));
                keys.addAll(symbols);
                symbols.forEach(symbol -> descriptors.add("exists:" + symbol.getName()));
                return peel(inner);
            }
            if (call.getOperator() instanceof OpDefNode def && call.getOperator().getKind() == UserDefinedOpKind
                    && user(def.getOriginallyDefinedInModuleNode()) && def.getSource() == def
                    && !replaced(def.getName().toString())
                    && !def.getInRecursive() && def.getBody() != null && def.getLevel() == ActionLevel
                    && expanding.add(def)) {
                var arguments = new ArrayList<ExprNode>();
                for (var argument : call.getArgs()) {
                    if (!(argument instanceof ExprNode expression) || expression.getLevel() > VariableLevel) {
                        return false;
                    }
                    arguments.add(expression);
                }
                steps.add(new Apply(def, List.copyOf(arguments)));
                keys.addAll(Arrays.asList(def.getParams()));
                Arrays.stream(def.getParams()).forEach(
                    parameter -> descriptors.add("param:" + def.getName() + "." + parameter.getName()));
                return peel(def.getBody());
            }
            if (opcode != OPCODE_land && opcode != OPCODE_cl) {
                return false;
            }
            body = call;
            var conjuncts = new ArrayList<ExprNode>();
            if (!flatten(call, conjuncts)) {
                return false;
            }
            boolean inEffect = false;
            for (var conjunct : conjuncts) {
                inEffect |= conjunct.getLevel() > VariableLevel;
                (inEffect ? effects : guards).add(conjunct);
            }
            return true;
        }

        /** Infix conjunction is binary and nests; junction lists may also nest. Both flatten in order. */
        private boolean flatten(ExprNode node, List<ExprNode> conjuncts) {
            if (node instanceof OpApplNode call && (opcode(call) == OPCODE_land || opcode(call) == OPCODE_cl)) {
                for (var argument : call.getArgs()) {
                    if (!(argument instanceof ExprNode conjunct) || !flatten(conjunct, conjuncts)) {
                        return false;
                    }
                }
                return true;
            }
            conjuncts.add(node);
            return true;
        }
    }

    private Action executable(OpDefNode def) {
        return new Action(model.tool, def.getBody(), Context.Empty, def);
    }

    private int[] residual(Scan scan) {
        var written = new BitSet(model.schema.size());
        written.set(0, model.schema.size());
        written.andNot(scan.copies);
        if (MUTANT.equals("extra-copy") && written.cardinality() > 1) {
            written.clear(written.length() - 1);
        }
        return written.stream().toArray();
    }

    private static int[] reads(Scan scan) {
        var reads = (BitSet) scan.reads.clone();
        if (!MUTANT.equals("primed-copy-not-read")) {
            var viaCopy = (BitSet) scan.primed.clone();
            viaCopy.and(scan.copies);
            reads.or(viaCopy);
        }
        if (MUTANT.equals("drop-read") && reads.cardinality() > 1) {
            reads.clear(reads.length() - 1);
        }
        return reads.stream().toArray();
    }

    private static int opcode(OpApplNode call) {
        return call.getOperator().getKind() == BuiltInKind ? BuiltInOPs.getOpCode(call.getOperator().getName()) : 0;
    }

    private String slice(Location location) {
        var lines = texts.get(location.source());
        if (lines == null) {
            throw new IllegalArgumentException("Foreign source location " + location);
        }
        int first = location.beginLine() - 1;
        int last = location.endLine() - 1;
        String text;
        // SANY's columns match string offsets only on printable-ASCII lines (a tab may advance
        // its column to a tab stop). Elsewhere take whole lines: a superset of the definition's
        // text, which can only make the certificate more conservative.
        boolean exactFirst = plainAscii(lines.get(first));
        boolean exactLast = plainAscii(lines.get(last));
        String head = exactFirst ? lines.get(first).substring(location.beginColumn() - 1) : lines.get(first);
        if (first == last) {
            text = exactFirst ? lines.get(first).substring(location.beginColumn() - 1, location.endColumn())
                : lines.get(first);
        } else {
            text = head + "\n" + String.join("\n", lines.subList(first + 1, last)) + "\n"
                + (exactLast ? lines.get(last).substring(0, location.endColumn()) : lines.get(last));
        }
        // Qualify by module so equal text in different modules stays distinct.
        return MUTANT.equals("no-module-qualifier") ? text : location.source() + "|" + text;
    }

    private static boolean plainAscii(String line) {
        return line.chars().allMatch(c -> c >= 32 && c < 127);
    }

    private final class Scan {
        final List<String> sources = new ArrayList<>();
        record Visit(OpDefNode definition, boolean conjunct) {}
        final Set<Visit> visited = new HashSet<>();
        final BitSet reads = new BitSet();
        final BitSet copies = new BitSet();
        /** Variables that occur primed outside an UNCHANGED copy constraint. */
        final BitSet primed = new BitSet();
        final Set<String> constants = new TreeSet<>();

        Version version() {
            var bindings = MUTANT.equals("no-constants") ? List.<Binding>of()
                : constants.stream().map(name -> new Binding(name, configuration.get(name))).toList();
            var text = MUTANT.equals("names-only")
                ? sources.stream().map(source -> source.split(":", 2)[0]).toList() : List.copyOf(sources);
            return new Version(root.getName().toString(), model.schema, bindings, text);
        }

        /**
         * A configuration override `name <- target` makes TLC evaluate target wherever name occurs.
         * Returns false when name is not overridden (the caller then treats it normally) or when
         * the target cannot be certified; true after scanning the target.
         */
        boolean overridden(String name) {
            String target = overrides.get(name);
            if (target == null) {
                return false;
            }
            var replacement = root.getOpDef(target);
            if (replacement == null || !definition(replacement, false)) {
                return false;
            }
            sources.add("override:" + name + "<-" + target);
            return true;
        }

        boolean definition(OpDefNode def, boolean top) {
            var origin = def.getOriginallyDefinedInModuleNode();
            if (!user(origin)) {
                if (origin == null || !officialModule(origin)) {
                    return false;
                }
                if (origin.getName().toString().equals("TLC") && !PURE_TLC.contains(def.getName().toString())) {
                    return false;
                }
                // TLCExt's operators (AssertError, Trace, TLCDefer, ...) are effectful or run-dependent.
                if (origin.getName().toString().equals("TLCExt") || origin.getName().toString().equals("Json")) {
                    return false;
                }
                sources.add("standard:" + origin.getName() + "!" + def.getName());
                return true;
            }
            if (def.getInRecursive() || def.getSource() != def || def.getBody() == null) {
                return false;
            }
            if (!visited.add(new Visit(def, top))) {
                return true;
            }
            try {
                sources.add(def.getName() + "/" + def.getArity() + ":" + slice(def.getLocation()));
            } catch (IndexOutOfBoundsException | IllegalArgumentException ex) {
                return false;
            }
            return expression(def.getBody(), top);
        }

        boolean expression(SemanticNode node, boolean conjunct) {
            if (node instanceof LetInNode let) {
                return Arrays.stream(let.getLets()).allMatch(def -> definition(def, false))
                    && expression(let.getBody(), conjunct);
            }
            if (!(node instanceof OpApplNode call)) {
                return switch (node.getKind()) {
                    case NumeralKind, StringKind, AtNodeKind -> true;
                    default -> false;
                };
            }
            // Treat direct top-level UNCHANGED variables as constraints on copied slots.
            int opcode = opcode(call);
            if (conjunct && opcode == OPCODE_unchanged) {
                var slots = new BitSet();
                var aliases = new ArrayList<String>();
                if (copySlots(call.getArgs()[0], slots, aliases, new HashSet<>())) {
                    copies.or(slots);
                    sources.addAll(aliases);
                    return true;
                }
            }
            if (opcode == OPCODE_prime && call.getArgs()[0] instanceof OpApplNode referenced
                    && referenced.getOperator().getKind() == VariableDeclKind) {
                int index = model.schema.indexOf(referenced.getOperator().getName().toString());
                if (index < 0) {
                    return false;
                }
                // A primed occurrence reads nothing by itself, but if the same action copies the
                // variable (UNCHANGED v), then v' denotes the source value of v: x' = v' reads v.
                primed.set(index);
                return true;
            }
            switch (call.getOperator().getKind()) {
                case VariableDeclKind -> {
                    int index = model.schema.indexOf(call.getOperator().getName().toString());
                    if (index < 0) {
                        return false;
                    }
                    reads.set(index);
                }
                case UserDefinedOpKind -> {
                    String name = call.getOperator().getName().toString();
                    if (configuration.containsKey(name) && call.getOperator().getArity() == 0
                            && user(((OpDefNode) call.getOperator()).getOriginallyDefinedInModuleNode())
                            && !MUTANT.equals("ignore-value-overrides")) {
                        // A definition the configuration replaces with a value: certify the value.
                        constants.add(name);
                    } else if (overrides.containsKey(name) && !MUTANT.equals("ignore-overrides") ? !overridden(name)
                            : !definition((OpDefNode) call.getOperator(), conjunct)) {
                        // An overridden definition is certified by its replacement only.
                        return false;
                    }
                }
                case BuiltInKind -> {
                    // These builtins inspect an action or a temporal behavior, rather than only current/next values.
                    if (opcode == OPCODE_enabled || opcode == OPCODE_cdot || opcode == OPCODE_box
                            || opcode == OPCODE_diamond) {
                        return false;
                    }
                }
                case ConstantDeclKind -> {
                    String name = call.getOperator().getName().toString();
                    if (overrides.containsKey(name) && MUTANT.equals("ignore-overrides")) {
                        constants.add(name);
                    } else if (overrides.containsKey(name)) {
                        if (!overridden(name)) {
                            return false;
                        }
                    } else if (call.getOperator().getArity() != 0 || !configuration.containsKey(name)) {
                        return false;
                    } else {
                        constants.add(name);
                    }
                }
                case FormalParamKind, BoundSymbolKind -> {
                    if (call.getOperator().getArity() != 0) {
                        return false;
                    }
                }
                default -> {
                    return false;
                }
            }
            boolean nestedConjunct = conjunct && (opcode == OPCODE_cl || opcode == OPCODE_land || opcode == OPCODE_be);
            var bounds = call.getBdedQuantBounds();
            return (bounds == null || Arrays.stream(bounds).allMatch(bound -> expression(bound, false)))
                && Arrays.stream(call.getArgs()).allMatch(arg -> expression(arg, nestedConjunct));
        }

        boolean copySlots(SemanticNode node, BitSet result, List<String> aliases, Set<OpDefNode> expanding) {
            if (!(node instanceof OpApplNode call)) {
                return false;
            }
            if (opcode(call) == OPCODE_tup) {
                return Arrays.stream(call.getArgs()).allMatch(arg -> copySlots(arg, result, aliases, expanding));
            }
            var alias = rootNullary(call);
            if (alias != null) {
                if (alias.getInRecursive() || !expanding.add(alias)) {
                    return false;
                }
                try {
                    aliases.add("copy:" + alias.getName() + ":" + slice(alias.getLocation()));
                    return copySlots(alias.getBody(), result, aliases, expanding);
                } catch (IndexOutOfBoundsException | IllegalArgumentException ex) {
                    return false;
                } finally {
                    expanding.remove(alias);
                }
            }
            if (call.getOperator().getKind() != VariableDeclKind) {
                return false;
            }
            int index = model.schema.indexOf(call.getOperator().getName().toString());
            if (index < 0) {
                return false;
            }
            result.set(index);
            return true;
        }
    }
}
