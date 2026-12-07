package deltacheck;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import tlc2.tool.EvalControl;
import tlc2.tool.TLCState;
import tlc2.util.Context;
import tlc2.value.impl.BoolValue;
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
    private final Mode mode;
    private final int capacity;
    private final boolean resetMemo = Boolean.getBoolean("deltacheck.resetMemo");
    private Map<String, Bucket> buckets = Map.of();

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
        long entries;

        Revision(Model model, List<Group> groups) {
            this.model = model;
            this.groups = groups.toArray(Group[]::new);
            tables = new Bucket[groups.size()];
            var nextBuckets = new HashMap<String, Bucket>();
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
                Bucket previous = switch (mode) {
                    case FRESH_EXACT, FRESH_PROJECTED -> null;
                    default -> resetMemo ? null : buckets.get(group.name());
                };
                if (previous != null && previous.version.equals(group.version())
                        && Arrays.equals(previous.slots, read)
                        && Arrays.equals(previous.residual, group.residual())) {
                    tables[i] = previous;
                    entries += previous.entries.size();
                    keptGroups++;
                } else {
                    tables[i] = new Bucket(group.version(), read, group.residual(), new HashMap<>());
                }
                nextBuckets.put(group.name(), tables[i]);
            }
            for (var entry : buckets.entrySet()) {
                if (nextBuckets.get(entry.getKey()) != entry.getValue()) {
                    droppedEntries += entry.getValue().entries.size();
                }
            }
            buckets = nextBuckets;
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
                enumerate(i, state, bound, witnesses, 0, Context.Empty, targets);
            }
            var predicate = groups[i].targetPredicate();
            if (predicate == null || targets.isEmpty()) {
                return targets;
            }
            return targets.stream().filter(target -> model.tool.isValid(predicate, model.bind(target))).toList();
        }

        private void enumerate(int i, State state, TLCState bound, Certificates.Witnesses witnesses,
                               int depth, Context context, List<State> targets) {
            if (depth < witnesses.quantifiers().size()) {
                var cases = model.tool.contexts(witnesses.quantifiers().get(depth), context, bound,
                    TLCState.Empty, EvalControl.Clear);
                for (Context next; (next = cases.nextElement()) != null;) {
                    enumerate(i, state, bound, witnesses, depth + 1, next, targets);
                }
                return;
            }
            var outcome = model.tool.eval(witnesses.guard(), context, bound);
            if (!(outcome instanceof BoolValue condition)) {
                throw new IllegalArgumentException("Expected a Boolean source guard");
            }
            if (!condition.val) {
                return;
            }
            var arguments = new Value[witnesses.arguments().size()];
            Context effect = Context.Empty;
            var parameters = witnesses.effect().getParams();
            for (int a = 0; a < arguments.length; a++) {
                Value value = FiniteValues.freeze((Value) context.lookup(witnesses.arguments().get(a)));
                arguments[a] = value;
                effect = effect.cons(parameters[a], value);
            }
            targets.addAll(generate(i, state, bound, arguments, effect));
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
