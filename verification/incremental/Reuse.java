package deltacheck;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.IdentityHashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import tlc2.tool.EvalControl;
import tlc2.tool.TLCState;
import tlc2.util.Context;
import tlc2.tool.coverage.CostModel;
import tlc2.value.impl.BoolValue;
import tlc2.value.impl.LazyValue;
import tlc2.value.impl.Value;

import static deltacheck.Certificates.Group;
import static deltacheck.Certificates.Version;
import static deltacheck.Model.State;

final class Reuse {
    enum Mode {
        FULL, FRESH_EXACT, EXACT, FRESH_PROJECTED, PROJECTED, PROJECTED_COARSE, PROJECTED_BOUNDED,
        ROWS, REPAIR, COMBINED
    }

    private record Bucket(Version version, int[] slots, int[] residual, Map<State, List<State>> entries) {}
    /** Tables are addressed by what determines their contents, not by the name of the group using them. */
    private record TableKey(Version version, List<Integer> slots, List<Integer> residual) {
        static TableKey of(Version version, int[] slots, int[] residual) {
            return new TableKey(version, slots == null ? null : Arrays.stream(slots).boxed().toList(),
                Arrays.stream(residual).boxed().toList());
        }
    }
    private final Mode mode;
    private final int capacity;
    private final boolean resetMemo = Boolean.getBoolean("deltacheck.resetMemo");
    private final boolean contentAddressed = Boolean.parseBoolean(
        System.getProperty("deltacheck.contentAddressed", "true"));
    private final long retiredBudget = Long.getLong("deltacheck.retiredEntries", 300_000L);
    private Map<TableKey, Bucket> buckets = Map.of();
    private Map<String, TableKey> named = Map.of();
    /** Tables unused by the latest revision, oldest first, kept within an entry budget for reverts. */
    private final LinkedHashMap<TableKey, Bucket> retired = new LinkedHashMap<>(16, 0.75f, true);
    private long retiredEntries;

    Reuse(Mode mode) {
        this.mode = mode;
        capacity = mode == Mode.PROJECTED_BOUNDED ? 1_024 : 300_000;
    }

    final class Revision implements Explore.Successors {
        private final Model model;
        private final Group[] groups;
        private final Bucket[] tables;
        long hits;
        long misses;
        long evaluations;
        long projectedGroups;
        long certifiedGroups;
        long keptGroups;
        long droppedEntries;
        long revivedGroups;
        long entries;
        /** Certificates of the revision's state constraints; null when uncertified. */
        List<Version> constraints = List.of();

        Revision(Model model, List<Group> groups) {
            this.model = model;
            this.groups = groups.toArray(Group[]::new);
            tables = new Bucket[groups.size()];
            var nextBuckets = new HashMap<TableKey, Bucket>();
            var nextNamed = new HashMap<String, TableKey>();
            for (int i = 0; i < tables.length; i++) {
                Group group = groups.get(i);
                if (group.version() == null) {
                    continue;
                }
                certifiedGroups++;
                if (mode == Mode.FULL || mode == Mode.REPAIR || mode == Mode.ROWS) {
                    continue;
                }
                int[] read = switch (mode) {
                    case PROJECTED, FRESH_PROJECTED, PROJECTED_BOUNDED, COMBINED -> group.reads();
                    case PROJECTED_COARSE -> coarse(group);
                    default -> null;
                };
                if (read != null && read.length >= model.schema.size()) {
                    read = null;
                }
                if (read != null) {
                    projectedGroups++;
                }
                var key = TableKey.of(group.version(), read, group.residual());
                boolean fresh = mode == Mode.FRESH_EXACT || mode == Mode.FRESH_PROJECTED || resetMemo;
                Bucket previous = null;
                if (!fresh) {
                    previous = nextBuckets.get(key);
                    if (previous == null && contentAddressed) {
                        previous = buckets.get(key);
                        if (previous == null) {
                            previous = retired.remove(key);
                            if (previous != null) {
                                retiredEntries -= previous.entries.size();
                                revivedGroups++;
                            }
                        }
                    } else if (previous == null && key.equals(named.get(group.name()))) {
                        previous = buckets.get(key);
                    }
                    if (previous == null && Certificates.MUTANT.equals("revive-by-name")
                            && named.containsKey(group.name())) {
                        previous = buckets.get(named.get(group.name()));
                    }
                }
                if (previous != null) {
                    tables[i] = previous;
                    if (!nextBuckets.containsKey(key)) {
                        entries += previous.entries.size();
                    }
                    keptGroups++;
                } else {
                    tables[i] = new Bucket(group.version(), read, group.residual(), new HashMap<>());
                }
                nextBuckets.put(key, tables[i]);
                nextNamed.put(group.name(), key);
            }
            var live = new IdentityHashMap<Bucket, Boolean>();
            nextBuckets.values().forEach(bucket -> live.put(bucket, true));
            for (var entry : buckets.entrySet()) {
                if (!live.containsKey(entry.getValue())) {
                    droppedEntries += entry.getValue().entries.size();
                    if (contentAddressed && !fresh() && retiredBudget > 0) {
                        retired.put(entry.getKey(), entry.getValue());
                        retiredEntries += entry.getValue().entries.size();
                    }
                }
            }
            var oldest = retired.entrySet().iterator();
            while (retiredEntries > retiredBudget && oldest.hasNext()) {
                retiredEntries -= oldest.next().getValue().entries.size();
                oldest.remove();
            }
            buckets = nextBuckets;
            named = nextNamed;
        }

        private boolean fresh() {
            return mode == Mode.FRESH_EXACT || mode == Mode.FRESH_PROJECTED || resetMemo;
        }

        private int[] coarse(Group group) {
            // This ablation includes each potentially updated slot in the key, even if it is unread.
            return java.util.stream.IntStream.concat(Arrays.stream(group.residual()), Arrays.stream(group.reads()))
                .distinct().sorted().toArray();
        }

        @Override public List<State> get(State state, TLCState bound) {
            var targets = new ArrayList<State>();
            for (int i = 0; i < groups.length; i++) {
                targets.addAll(getGroup(i, state, bound));
            }
            return targets;
        }

        List<State> getGroup(int i, State state, TLCState bound) {
            var witnesses = groups[i].witnesses();
            List<State> targets;
            if (witnesses == null) {
                targets = generate(i, state, bound, null, null);
            } else {
                targets = new ArrayList<>();
                enumerate(i, state, bound, witnesses, 0, Context.Empty, List.of(), targets);
            }
            var predicate = groups[i].targetPredicate();
            if (predicate == null || targets.isEmpty()) {
                return targets;
            }
            return targets.stream().filter(target -> model.tool.isValid(predicate, model.bind(target))).toList();
        }

        private void enumerate(int i, State state, TLCState bound, Certificates.Witnesses plan,
                               int depth, Context context, List<Value> key, List<State> targets) {
            if (depth == plan.steps().size()) {
                for (var guard : Certificates.MUTANT.equals("skip-last-guard")
                        ? plan.guards().subList(0, plan.guards().size() - 1) : plan.guards()) {
                    if (!(model.tool.eval(guard, context, bound) instanceof BoolValue condition)) {
                        throw new IllegalArgumentException("Expected a Boolean source guard");
                    }
                    if (!condition.val) {
                        return;
                    }
                }
                targets.addAll(generate(i, state, bound, key.toArray(Value[]::new), context));
                return;
            }
            switch (plan.steps().get(depth)) {
                case Certificates.Exists exists -> {
                    var cases = model.tool.contexts(exists.quantifier(), context, bound,
                        TLCState.Empty, EvalControl.Clear);
                    for (Context next; (next = cases.nextElement()) != null;) {
                        var extended = new ArrayList<>(key);
                        for (var symbol : exists.symbols()) {
                            extended.add(FiniteValues.freeze((Value) next.lookup(symbol)));
                        }
                        enumerate(i, state, bound, plan, depth + 1, next, extended, targets);
                    }
                }
                case Certificates.Apply apply -> {
                    var parameters = apply.definition().getParams();
                    var extended = new ArrayList<>(key);
                    Context inner = context;
                    for (int a = 0; a < parameters.length; a++) {
                        Value value = FiniteValues.freeze(
                            (Value) model.tool.eval(apply.arguments().get(a), context, bound));
                        extended.add(value);
                        inner = inner.cons(parameters[a], value);
                    }
                    enumerate(i, state, bound, plan, depth + 1, inner, extended, targets);
                }
                case Certificates.Let let -> {
                    Context inner = context;
                    for (var definition : let.definitions()) {
                        inner = inner.cons(definition,
                            new LazyValue(definition.getBody(), inner, CostModel.DO_NOT_RECORD));
                    }
                    enumerate(i, state, bound, plan, depth + 1, inner, key, targets);
                }
            }
        }

        private List<State> generate(int i, State state, TLCState bound, Value[] arguments, Context context) {
            Bucket table = tables[i];
            if (table == null) {
                evaluations++;
                return model.successors(groups[i].action(), bound, context);
            }
            State projectedInput = table.slots == null ? state : select(state, table.slots);
            State key = projectedInput;
            if (arguments != null && arguments.length > 0) {
                var values = Arrays.copyOf(projectedInput.values, projectedInput.values.length + arguments.length);
                System.arraycopy(arguments, 0, values, projectedInput.values.length, arguments.length);
                key = new State(values);
            }
            List<State> targets = table.entries.get(key);
            if (targets != null) {
                hits++;
                return table.slots == null ? targets : restore(state, table.residual, targets);
            }
            misses++;
            evaluations++;
            targets = model.successors(groups[i].action(), bound, context);
            if (entries < capacity) {
                List<State> retained = table.slots == null ? targets
                    : targets.stream().map(target -> select(target, table.residual)).toList();
                table.entries.put(key, retained);
                entries++;
            }
            return targets;
        }

        int count() {
            return groups.length;
        }

        Group group(int i) {
            return groups[i];
        }
    }

    private static State select(State state, int[] slots) {
        var result = new Value[slots.length];
        for (int i = 0; i < slots.length; i++) {
            result[i] = state.values[slots[i]];
        }
        return new State(result);
    }

    private static List<State> restore(State input, int[] residual, List<State> stored) {
        if (stored.isEmpty()) {
            return List.of();
        }
        var outputs = new ArrayList<State>(stored.size());
        for (State item : stored) {
            var values = input.values.clone();
            for (int i = 0; i < residual.length; i++) {
                values[residual[i]] = item.values[i];
            }
            outputs.add(new State(values));
        }
        return outputs;
    }
}
