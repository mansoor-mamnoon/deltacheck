package deltacheck;

import java.io.IOException;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashSet;
import java.util.List;

import tlc2.tool.Action;
import tlc2.tool.StateVec;
import tlc2.tool.TLCState;
import tlc2.tool.impl.FastTool;
import tlc2.util.Context;
import tlc2.value.impl.Value;
import util.SimpleFilenameToStream;
import util.UniqueString;

final class Model {
    final FastTool tool;
    final List<String> schema;
    final UniqueString[] slots;
    /** Whether a TLC CONSTRAINT restricts which states are admitted. */
    final boolean constrained;

    Model(Path file, Path config) throws IOException {
        State.recent.remove();
        Path directory = file.toRealPath().getParent();
        String module = file.getFileName().toString().replaceFirst("\\.tla$", "");
        // TLC stores definition and slot indexes on globally interned names. Each
        // FastTool build needs an unassigned index table, while names retain identity.
        UniqueString.internTbl.toMap().values().forEach(name -> name.setLoc(-1));
        tool = new FastTool(directory + "/", module, config.toRealPath().toString().replaceFirst("\\.cfg$", ""),
            new SimpleFilenameToStream(directory.toString()));
        var cfg = tool.getModelConfig();
        if (cfg.getInit().isEmpty() || cfg.getNext().isEmpty()
                || cfg.getCheckDeadlock() || !cfg.getSymmetry().isEmpty()
                || !cfg.getView().isEmpty() || !cfg.getAlias().isEmpty()
                || !cfg.getProperties().isEmpty() || tool.getPostConditionSpecs().length != 0
                || tool.getPeriodic() != null || tool.getRLReward() != null
                || !cfg.getActionConstraints().isEmpty()) {
            throw new IllegalArgumentException(
                "Expected INIT/NEXT, invariants, optional state constraints, and CHECK_DEADLOCK FALSE");
        }
        constrained = !cfg.getConstraints().isEmpty();
        if (tool.checkAssumptions() != 0) {
            throw new IllegalArgumentException("TLC rejected a model assumption");
        }
        slots = Arrays.stream(tool.getSpecProcessor().getVariablesNodes())
            .map(node -> node.getName()).toArray(UniqueString[]::new);
        schema = Arrays.stream(slots).map(UniqueString::toString).toList();
    }

    static final class State {
        final Value[] values;
        private int hash;

        // Hashing TLC values recursively walks their contents. Copied slots
        // and projected keys frequently reference the same frozen objects.
        private static final ThreadLocal<Hashes> recent = ThreadLocal.withInitial(Hashes::new);

        private static final class Hashes {
            private final Value[] refs = new Value[2048];
            private final int[] hashes = new int[refs.length];

            int of(Value value) {
                int slot = System.identityHashCode(value) & (refs.length - 1);
                if (refs[slot] != value) {
                    hashes[slot] = value.hashCode();
                    refs[slot] = value;
                }
                return hashes[slot];
            }
        }

        State(Value[] values) {
            this.values = values;
        }

        @Override public int hashCode() {
            // TLC hashes walk entire value trees. Compact and interned paths often
            // consume the values without ever using the State as a hash key.
            if (hash == 0) {
                Hashes cache = recent.get();
                int h = 1;
                for (Value value : values) {
                    h = 31 * h + cache.of(value);
                }
                hash = h;
            }
            return hash;
        }

        @Override public boolean equals(Object other) {
            return this == other || other instanceof State state && hashCode() == state.hashCode()
                && Arrays.equals(values, state.values);
        }
    }

    TLCState bind(State state) {
        TLCState result = TLCState.Empty.createEmpty();
        for (int i = 0; i < slots.length; i++) {
            result.bind(slots[i], state.values[i]);
        }
        return result;
    }

    private State extract(TLCState state, TLCState input) {
        if (!tool.isGoodState(state)) {
            throw new IllegalArgumentException("TLC produced a partial state");
        }
        Value[] values = new Value[slots.length];
        for (int i = 0; i < slots.length; i++) {
            Value value = (Value) state.lookup(slots[i]);
            // Input values have already been normalized and frozen. Only skip
            // the walk for an actual reference copy, never on a hash match.
            if (input == null || value != input.lookup(slots[i])) {
                value.deepNormalize();
                value = FiniteValues.freeze(value);
            }
            values[i] = value;
        }
        return new State(values);
    }

    private List<State> extract(StateVec states, TLCState input) {
        if (states.size() == 0) {
            return List.of();
        }
        if (states.size() == 1) {
            return List.of(extract(states.elementAt(0), input));
        }
        var distinct = new LinkedHashSet<State>();
        for (int i = 0; i < states.size(); i++) {
            distinct.add(extract(states.elementAt(i), input));
        }
        return new ArrayList<>(distinct);
    }

    List<State> initial() {
        return extract(tool.getInitStates(), null);
    }

    List<State> successors(Action action, TLCState input) {
        return extract(tool.getNextStates(action, input), input);
    }

    List<State> successors(Action action, TLCState input, Context context) {
        return context == null ? successors(action, input)
            : extract(tool.getNextStates(action, context, input), input);
    }

    /**
     * TLC's CONSTRAINT semantics: an initial state or successor that violates a state constraint
     * is discarded, so a constraint acts as a target restriction on Init and on every action.
     */
    boolean admit(State state) {
        return !constrained || tool.isInModel(bind(state));
    }

    boolean safe(TLCState state) {
        for (Action invariant : tool.getInvariants()) {
            if (!tool.isValid(invariant, state)) {
                return false;
            }
        }
        return true;
    }

    String label(State state) {
        return bind(state).toString();
    }

}
