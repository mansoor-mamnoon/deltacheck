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
        ROWS, REPAIR, COMBINED, GRAPH,
        /** Adaptive: reuse the whole graph when no certificate changed, else retained projection. */
        AUTO
    }

    private record Bucket(Version version, int[] slots, int[] residual, Map<Object, List<State>> entries) {}
    /** An effect key: the projected source (hash cached) plus the witness values. */
    record WitnessKey(State input, List<Value> witness) {}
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
    /** Tables persisted across processes (-Ddeltacheck.cacheDir), or null. */
    PersistentTables persistence;
    private final IdentityHashMap<Bucket, Integer> savedSize = new IdentityHashMap<>();
    long persistedTables;
    private long retiredEntries;
    /** Keys and rows as interned value ids in int chunks (-Ddeltacheck.internedTables=true). */
    private final boolean interned = Boolean.getBoolean("deltacheck.internedTables");
    private final InternedTable.Values pool = new InternedTable.Values();
    private final java.nio.file.Path tableDir = System.getProperty("deltacheck.tableDir") == null ? null
        : java.nio.file.Path.of(System.getProperty("deltacheck.tableDir"));

    private Map<Object, List<State>> newEntries() {
        return interned ? new InternedTable(pool, tableDir) : new HashMap<>();
    }

    /** Distinct interned values, or -1 when tables hold live values. */
    long internedValues() {
        return interned ? pool.size() : -1;
    }

    Reuse(Mode mode) {
        this.mode = mode;
        capacity = mode == Mode.PROJECTED_BOUNDED ? 1_024 : Long.getLong("deltacheck.memoCapacity", 300_000L).intValue();
    }

    final class Revision implements Explore.Successors {
        private final Model model;
        private final Group[] groups;
        private final Bucket[] tables;
        private final Bucket[] wholeTables;
        private final Bucket[] filteredTables;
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
            wholeTables = new Bucket[groups.size()];
            filteredTables = new Bucket[groups.size()];
            var nextBuckets = new HashMap<TableKey, Bucket>();
            var nextNamed = new HashMap<String, TableKey>();
            for (int i = 0; i < tables.length; i++) {
                Group group = groups.get(i);
                if (group.version() == null) {
                    continue;
                }
                certifiedGroups++;
                if (mode == Mode.FULL || mode == Mode.REPAIR || mode == Mode.ROWS || mode == Mode.GRAPH) {
                    continue;
                }
                tables[i] = attach(group.name(), group.version(), select(group.reads(), group.residual(), true),
                    group.residual(), nextBuckets, nextNamed);
                if (group.filteredVersion() != null) {
                    filteredTables[i] = attach("filtered:" + group.name(), group.filteredVersion(),
                        select(group.filteredReads(), group.filteredResidual(), false), group.filteredResidual(),
                        nextBuckets, nextNamed);
                }
                if (group.wholeVersion() != null) {
                    wholeTables[i] = attach("whole:" + group.name(), group.wholeVersion(),
                        select(group.wholeReads(), group.wholeResidual(), false), group.wholeResidual(),
                        nextBuckets, nextNamed);
                }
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

        private int[] select(int[] reads, int[] residual, boolean count) {
            int[] read = switch (mode) {
                case PROJECTED, FRESH_PROJECTED, PROJECTED_BOUNDED, COMBINED, AUTO -> reads;
                case PROJECTED_COARSE -> java.util.stream.IntStream.concat(Arrays.stream(residual), Arrays.stream(reads))
                    .distinct().sorted().toArray();
                default -> null;
            };
            if (read != null && read.length >= model.schema.size()) {
                read = null;
            }
            if (read != null && count) {
                projectedGroups++;
            }
            return read;
        }

        private Bucket attach(String name, Version version, int[] read, int[] residual,
                              Map<TableKey, Bucket> nextBuckets, Map<String, TableKey> nextNamed) {
            var key = TableKey.of(version, read, residual);
            Bucket previous = null;
            if (!fresh()) {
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
                } else if (previous == null && key.equals(named.get(name))) {
                    previous = buckets.get(key);
                }
                if (previous == null && Certificates.MUTANT.equals("revive-by-name") && named.containsKey(name)) {
                    previous = buckets.get(named.get(name));
                }
            }
            if (previous == null && !fresh() && persistence != null) {
                var stored = persistence.load(key.toString(), 0, 0);
                if (stored != null) {
                    var loaded = newEntries();
                    loaded.putAll(stored);
                    previous = new Bucket(version, read, residual, loaded);
                    savedSize.put(previous, stored.size());
                    persistedTables++;
                }
            }
            Bucket table;
            if (previous != null) {
                table = previous;
                if (!nextBuckets.containsKey(key)) {
                    entries += previous.entries.size();
                }
                if (!name.startsWith("whole:") && !name.startsWith("filtered:")) {
                    keptGroups++;
                }
            } else {
                table = new Bucket(version, read, residual, newEntries());
            }
            nextBuckets.put(key, table);
            nextNamed.put(name, key);
            return table;
        }

        private boolean fresh() {
            return mode == Mode.FRESH_EXACT || mode == Mode.FRESH_PROJECTED || resetMemo;
        }

        @Override public List<State> get(State state, TLCState bound) {
            long started = Profile.now();
            var targets = new ArrayList<State>();
            for (int i = 0; i < groups.length; i++) {
                targets.addAll(getGroup(i, state, bound));
            }
            if (Profile.ON) {
                Profile.group += System.nanoTime() - started;
            }
            return targets;
        }

        List<State> getGroup(int i, State state, TLCState bound) {
            Bucket filtered = filteredTables[i];
            Object filteredKey = null;
            if (filtered != null) {
                long looked = Profile.now();
                filteredKey = filtered.slots == null ? state : project(state, filtered.slots);
                var stored = filtered.entries.get(filteredKey);
                if (Profile.ON) {
                    Profile.lookup += System.nanoTime() - looked;
                }
                if (stored != null) {
                    hits++;
                    return filtered.slots == null ? stored : restore(state, filtered.residual, stored);
                }
            }
            var admitted = unfiltered(i, state, bound);
            if (filtered != null && entries < capacity) {
                filtered.entries.put(filteredKey, filtered.slots == null ? List.copyOf(admitted)
                    : admitted.stream().map(target -> project(target, filtered.residual)).toList());
                entries++;
            }
            return admitted;
        }

        private List<State> unfiltered(int i, State state, TLCState bound) {
            var witnesses = groups[i].witnesses();
            List<State> targets;
            if (witnesses == null) {
                targets = generate(i, state, bound, null, null);
            } else {
                Bucket whole = wholeTables[i];
                Object wholeKey = null;
                targets = null;
                if (whole != null) {
                    long looked = Profile.now();
                    wholeKey = whole.slots == null ? state : project(state, whole.slots);
                    var stored = whole.entries.get(wholeKey);
                    if (stored != null) {
                        hits++;
                        targets = whole.slots == null ? stored : restore(state, whole.residual, stored);
                    }
                    if (Profile.ON) {
                        Profile.lookup += System.nanoTime() - looked;
                    }
                }
                if (targets == null) {
                    targets = new ArrayList<>();
                    State input = tables[i] == null || tables[i].slots == null ? state : project(state, tables[i].slots);
                    enumerate(i, state, input, bound, witnesses, 0, Context.Empty, List.of(), targets);
                    if (whole != null && entries < capacity) {
                        whole.entries.put(wholeKey, whole.slots == null ? List.copyOf(targets)
                            : targets.stream().map(target -> project(target, whole.residual)).toList());
                        entries++;
                    }
                }
            }
            var predicate = groups[i].targetPredicate();
            if (predicate == null || targets.isEmpty()) {
                return targets;
            }
            long restricted = Profile.now();
            var admitted = targets.stream().filter(target -> model.tool.isValid(predicate, model.bind(target))).toList();
            if (Profile.ON) {
                Profile.restrict += System.nanoTime() - restricted;
            }
            return admitted;
        }

        private void enumerate(int i, State state, State input, TLCState bound, Certificates.Witnesses plan,
                               int depth, Context context, List<Value> key, List<State> targets) {
            if (depth == plan.steps().size()) {
                long guarded = Profile.now();
                for (var guard : Certificates.MUTANT.equals("skip-last-guard")
                        ? plan.guards().subList(0, plan.guards().size() - 1) : plan.guards()) {
                    if (!(model.tool.eval(guard, context, bound) instanceof BoolValue condition)) {
                        throw new IllegalArgumentException("Expected a Boolean source guard");
                    }
                    if (!condition.val) {
                        if (Profile.ON) {
                            Profile.guard += System.nanoTime() - guarded;
                        }
                        return;
                    }
                }
                if (Profile.ON) {
                    Profile.guard += System.nanoTime() - guarded;
                }
                targets.addAll(generate(i, state, input, bound, key, context));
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
                        enumerate(i, state, input, bound, plan, depth + 1, next, extended, targets);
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
                    enumerate(i, state, input, bound, plan, depth + 1, inner, extended, targets);
                }
                case Certificates.Let let -> {
                    Context inner = context;
                    for (var definition : let.definitions()) {
                        inner = inner.cons(definition,
                            new LazyValue(definition.getBody(), inner, CostModel.DO_NOT_RECORD));
                    }
                    enumerate(i, state, input, bound, plan, depth + 1, inner, key, targets);
                }
            }
        }

        private List<State> generate(int i, State state, TLCState bound, Value[] unused, Context context) {
            Bucket table = tables[i];
            return generate(i, state, table == null || table.slots == null ? state : project(state, table.slots),
                bound, null, context);
        }

        private List<State> generate(int i, State state, State input, TLCState bound, List<Value> witness,
                                     Context context) {
            Bucket table = tables[i];
            if (table == null) {
                evaluations++;
                return evaluate(i, bound, context);
            }
            long looked = Profile.now();
            Object key = witness == null || witness.isEmpty() ? input : new WitnessKey(input, witness);
            List<State> targets = table.entries.get(key);
            if (targets != null) {
                hits++;
                var restored = table.slots == null ? targets : restore(state, table.residual, targets);
                if (Profile.ON) {
                    Profile.lookup += System.nanoTime() - looked;
                }
                return restored;
            }
            if (Profile.ON) {
                Profile.lookup += System.nanoTime() - looked;
            }
            misses++;
            evaluations++;
            targets = evaluate(i, bound, context);
            if (entries < capacity) {
                List<State> retained = table.slots == null ? targets
                    : targets.stream().map(target -> project(target, table.residual)).toList();
                table.entries.put(key, retained);
                entries++;
            }
            return targets;
        }

        private List<State> evaluate(int i, TLCState bound, Context context) {
            long started = Profile.now();
            var targets = model.successors(groups[i].action(), bound, context);
            if (Profile.ON) {
                Profile.effect += System.nanoTime() - started;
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

    /** Save every live table that changed since it was loaded or last saved. */
    void persist() {
        if (persistence == null || fresh()) {
            return;
        }
        for (var entry : buckets.entrySet()) {
            Bucket bucket = entry.getValue();
            Integer saved = savedSize.get(bucket);
            if (saved == null || saved != bucket.entries.size()) {
                persistence.save(entry.getKey().toString(), bucket.entries);
                savedSize.put(bucket, bucket.entries.size());
            }
        }
    }

    private boolean fresh() {
        return mode == Mode.FRESH_EXACT || mode == Mode.FRESH_PROJECTED || resetMemo
            || mode == Mode.FULL || mode == Mode.GRAPH || mode == Mode.ROWS || mode == Mode.REPAIR;
    }

    private static State project(State state, int[] slots) {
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
