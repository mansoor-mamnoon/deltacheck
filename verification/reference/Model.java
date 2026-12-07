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
        private final int hash;

        State(Value[] values) {
            this.values = values;
            hash = Arrays.hashCode(values);
        }

        @Override public int hashCode() {
            return hash;
        }

        @Override public boolean equals(Object other) {
            return other instanceof State state && hash == state.hash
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

    State extract(TLCState state) {
        if (!tool.isGoodState(state)) {
            throw new IllegalArgumentException("TLC produced a partial state");
        }
        state.deepNormalize();
        Value[] values = new Value[slots.length];
        for (int i = 0; i < slots.length; i++) {
            values[i] = FiniteValues.freeze((Value) state.lookup(slots[i]));
        }
        return new State(values);
    }

    private List<State> extract(StateVec states) {
        var distinct = new LinkedHashSet<State>();
        for (int i = 0; i < states.size(); i++) {
            distinct.add(extract(states.elementAt(i)));
        }
        return new ArrayList<>(distinct);
    }

    List<State> initial() {
        return extract(tool.getInitStates());
    }

    List<State> successors(Action action, TLCState input) {
        return extract(tool.getNextStates(action, input));
    }

    List<State> successors(Action action, TLCState input, Context context) {
        return context == null ? successors(action, input)
            : extract(tool.getNextStates(action, context, input));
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
