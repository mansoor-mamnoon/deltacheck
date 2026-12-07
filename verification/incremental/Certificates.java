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
    private static final Set<String> PURE_MODULES = Set.of("Naturals", "Integers", "Sequences", "FiniteSets");
    private final Model model;
    private final ModuleNode root;
    private final List<String> lines;
    private final Map<String, ConfigValue> configuration;
    private final boolean factorTargets;
    private final boolean factorGuards = Boolean.parseBoolean(
        System.getProperty("deltacheck.factorGuards", "true"));
    private final boolean certifiedEnvironment;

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
    record Group(String name, Action action, Version version, RowVersion rowVersion,
                 Action targetPredicate, Witnesses witnesses, int[] reads, int[] residual) {}

    Certificates(Model model, Path file) throws IOException {
        this.model = model;
        root = model.tool.getSpecProcessor().getRootModule();
        lines = Files.readAllLines(file);
        var cfg = model.tool.getModelConfig();
        configuration = readConfiguration(cfg.getConstants());
        factorTargets = Boolean.parseBoolean(System.getProperty("deltacheck.factorTargets", "true"));
        var modules = model.tool.getSpecProcessor().getModuleTbl().getModuleNodes();
        certifiedEnvironment = configuration != null && root.getInstances().length == 0 && root.getInnerModules().length == 0
            && cfg.getOverrides().isEmpty() && cfg.getModOverrides().isEmpty() && cfg.getModConstants().isEmpty()
            && Arrays.stream(modules).allMatch(module -> module == root || officialModule(module))
            && lines.stream().allMatch(line -> line.chars().allMatch(c -> c >= 32 && c < 127));
    }

    private Map<String, ConfigValue> readConfiguration(Vect<?> assignments) {
        var declared = new HashSet<String>();
        for (var constant : root.getConstantDecls()) {
            if (constant.getArity() != 0) {
                return null;
            }
            declared.add(constant.getName().toString());
        }
        var bindings = new HashMap<String, ConfigValue>();
        for (int i = 0; i < assignments.size(); i++) {
            if (!(assignments.elementAt(i) instanceof Vect<?> fields) || fields.size() != 2
                    || !(fields.elementAt(0) instanceof String name) || !declared.contains(name)
                    || !(fields.elementAt(1) instanceof Value value)) {
                return null;
            }
            ConfigValue encoded = encode(value);
            if (encoded == null || bindings.putIfAbsent(name, encoded) != null) {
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
            default -> null;
        };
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

    List<Group> groups() {
        var next = root.getOpDef(model.tool.getModelConfig().getNext());
        var definitions = new ArrayList<OpDefNode>();
        if (!certifiedEnvironment || next == null || !split(next.getBody(), definitions)
                || definitions.stream().map(OpDefNode::getName).distinct().count() != definitions.size()) {
            var nativeActions = model.tool.getActions();
            var fresh = new ArrayList<Group>(nativeActions.length);
            for (int i = 0; i < nativeActions.length; i++) {
                fresh.add(new Group("uncached-" + i, nativeActions[i], null, null, null, null, null, null));
            }
            return fresh;
        }
        return definitions.stream().map(this::group).toList();
    }

    private boolean split(SemanticNode node, List<OpDefNode> definitions) {
        if (!(node instanceof OpApplNode call)) {
            return false;
        }
        int opcode = opcode(call);
        if (opcode == OPCODE_dl || opcode == OPCODE_lor) {
            return Arrays.stream(call.getArgs()).allMatch(argument -> split(argument, definitions));
        }
        if (call.getOperator() instanceof OpDefNode def && def.getArity() == 0
                && def.getOriginallyDefinedInModuleNode() == root) {
            definitions.add(def);
            return true;
        }
        return false;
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
                    return executableGroup(def.getName().toString(), action, transitionScan,
                        predicateScan.version(), executable(predicate));
                }
            }
        }
        return wholeGroup(def);
    }

    private OpDefNode rootNullary(SemanticNode node) {
        if (node instanceof OpApplNode call && call.getOperator() instanceof OpDefNode def
                && def.getArity() == 0 && def.getOriginallyDefinedInModuleNode() == root
                && def.getSource() == def) {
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

    private Group executableGroup(String name, OpDefNode definition, Scan whole,
                                  Version predicateVersion, Action predicate) {
        Version version = whole.version();
        var row = new RowVersion(version, predicateVersion);
        var plan = factorGuards ? new Planner().plan(definition) : null;
        if (plan != null) {
            var effect = new Scan();
            // The certificate names how each key position is bound and carries the exact text of
            // every effect conjunct; referenced definitions are added by the scan itself.
            effect.sources.add("witness-keys:" + plan.descriptors);
            boolean sliced = true;
            for (var conjunct : plan.effects) {
                try {
                    effect.sources.add("effect:" + slice(conjunct.getLocation()));
                } catch (IndexOutOfBoundsException | IllegalArgumentException ex) {
                    sliced = false;
                }
            }
            if (sliced && plan.effects.stream().allMatch(conjunct -> effect.expression(conjunct, true))) {
                var conjunction = new Action(model.tool, plan.body, Context.Empty, definition);
                return new Group(name, conjunction, effect.version(), row, predicate,
                    new Witnesses(List.copyOf(plan.steps), List.copyOf(plan.guards), List.copyOf(plan.keys)),
                    effect.reads.stream().toArray(), residual(effect));
            }
        }
        return new Group(name, executable(definition), version, row, predicate, null,
            whole.reads.stream().toArray(), residual(whole));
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

        Planner plan(OpDefNode definition) {
            expanding.add(definition);
            return peel(definition.getBody()) && !guards.isEmpty() && !effects.isEmpty()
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
                    && def.getOriginallyDefinedInModuleNode() == root && def.getSource() == def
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
            boolean inEffect = false;
            for (var argument : call.getArgs()) {
                if (!(argument instanceof ExprNode conjunct)) {
                    return false;
                }
                inEffect |= conjunct.getLevel() > VariableLevel;
                (inEffect ? effects : guards).add(conjunct);
            }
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
        return written.stream().toArray();
    }

    private static int opcode(OpApplNode call) {
        return call.getOperator().getKind() == BuiltInKind ? BuiltInOPs.getOpCode(call.getOperator().getName()) : 0;
    }

    private String slice(Location location) {
        if (!location.source().equals(root.getName().toString())) {
            throw new IllegalArgumentException("Foreign source location " + location);
        }
        int first = location.beginLine() - 1;
        int last = location.endLine() - 1;
        if (first == last) {
            return lines.get(first).substring(location.beginColumn() - 1, location.endColumn());
        }
        return lines.get(first).substring(location.beginColumn() - 1) + "\n"
            + String.join("\n", lines.subList(first + 1, last)) + "\n"
            + lines.get(last).substring(0, location.endColumn());
    }

    private final class Scan {
        final List<String> sources = new ArrayList<>();
        record Visit(OpDefNode definition, boolean conjunct) {}
        final Set<Visit> visited = new HashSet<>();
        final BitSet reads = new BitSet();
        final BitSet copies = new BitSet();
        final Set<String> constants = new TreeSet<>();

        Version version() {
            return new Version(root.getName().toString(), model.schema,
                constants.stream().map(name -> new Binding(name, configuration.get(name))).toList(),
                List.copyOf(sources));
        }

        boolean definition(OpDefNode def, boolean top) {
            var origin = def.getOriginallyDefinedInModuleNode();
            if (origin != root) {
                if (origin == null || !officialModule(origin)) {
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
                return model.schema.contains(referenced.getOperator().getName().toString());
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
                    if (!definition((OpDefNode) call.getOperator(), conjunct)) {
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
                    if (call.getOperator().getArity() != 0 || !configuration.containsKey(name)) {
                        return false;
                    }
                    constants.add(name);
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
