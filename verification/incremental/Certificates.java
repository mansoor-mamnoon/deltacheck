package deltacheck;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.BitSet;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

import tla2sany.semantic.LetInNode;
import tla2sany.semantic.ModuleNode;
import tla2sany.semantic.OpApplNode;
import tla2sany.semantic.OpDefNode;
import tla2sany.semantic.SemanticNode;
import tla2sany.st.Location;
import tlc2.tool.Action;
import tlc2.tool.BuiltInOPs;
import tlc2.util.Context;
import util.FilenameToStream.TLAFile;

import static tlc2.tool.ToolGlobals.*;

final class Certificates {
    private static final Set<String> PURE_MODULES = Set.of("Naturals", "Integers", "Sequences", "FiniteSets");
    private final Model model;
    private final ModuleNode root;
    private final List<String> lines;
    private final List<String> configuration;
    private final boolean certifiedEnvironment;

    record Version(String root, List<String> schema, List<String> constants, List<String> definitions) {}
    record Group(String name, Action action, Version version, int[] reads, int[] residual) {}

    Certificates(Model model, Path file) throws IOException {
        this.model = model;
        root = model.tool.getSpecProcessor().getRootModule();
        lines = Files.readAllLines(file);
        var cfg = model.tool.getModelConfig();
        configuration = new ArrayList<>(cfg.getRawConstants());
        var modules = model.tool.getSpecProcessor().getModuleTbl().getModuleNodes();
        certifiedEnvironment = root.getInstances().length == 0 && root.getInnerModules().length == 0
            && cfg.getOverrides().isEmpty() && cfg.getModOverrides().isEmpty() && cfg.getModConstants().isEmpty()
            && Arrays.stream(modules).allMatch(module -> module == root || officialModule(module))
            && lines.stream().allMatch(line -> line.chars().allMatch(c -> c >= 32 && c < 127));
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
                fresh.add(new Group("uncached-" + i, nativeActions[i], null, null, null));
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
        var scan = new Scan();
        boolean reusable = scan.definition(def, true);
        var action = new Action(model.tool, def.getBody(), Context.Empty, def);
        Version version = reusable ? new Version(root.getName().toString(), model.schema,
            List.copyOf(configuration), List.copyOf(scan.sources)) : null;
        var written = new BitSet(model.schema.size());
        written.set(0, model.schema.size());
        written.andNot(scan.copies);
        return new Group(def.getName().toString(), action, version,
            scan.reads.stream().toArray(), written.stream().toArray());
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
                    && expression(let.getBody(), false);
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
                if (copySlots(call.getArgs()[0], slots)) {
                    copies.or(slots);
                    return true;
                }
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
                case FormalParamKind, BoundSymbolKind, ConstantDeclKind -> {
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

        boolean copySlots(SemanticNode node, BitSet result) {
            if (!(node instanceof OpApplNode call)) {
                return false;
            }
            if (opcode(call) == OPCODE_tup) {
                return Arrays.stream(call.getArgs()).allMatch(arg -> copySlots(arg, result));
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
