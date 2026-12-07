package deltacheck;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import static deltacheck.Certificates.Group;
import static deltacheck.Model.State;

final class Repair {
    private record Identity(String name, Certificates.RowVersion version) {}
    private record Snapshot(List<String> schema, List<Identity> groups, Set<State> initial,
                            Map<State, State> parents, Map<State, List<List<State>>> rows) {}
    private Snapshot old;
    private final boolean seedWitnesses;

    Repair(boolean seedWitnesses) {
        this.seedWitnesses = seedWitnesses;
    }
    long retained;
    long reusedRows;

    Explore.Result verify(Model model, Reuse.Revision revision, boolean captureEdges) {
        var groups = new ArrayList<Group>();
        for (int i = 0; i < revision.count(); i++) {
            groups.add(revision.group(i));
        }
        var roots = new LinkedHashSet<>(model.initial());
        int[] matching = matchingGroups(model.schema, groups);
        retained = 0L;
        reusedRows = 0L;
        Map<State, State> parents;
        Map<State, List<List<State>>> rows;
        if (seedWitnesses && old != null && old.initial.equals(roots) && groups.size() == old.groups.size()
                && Arrays.stream(matching).allMatch(i -> i >= 0)) {
            parents = old.parents;
            rows = old.rows;
            // Keep the old column order, or permute once if the source reordered disjuncts.
            boolean identity = true;
            for (int i = 0; i < matching.length; i++) {
                identity &= matching[i] == i;
            }
            if (!identity) {
                rows = new HashMap<>();
                for (var entry : old.rows.entrySet()) {
                    var converted = new ArrayList<List<State>>(groups.size());
                    for (int index : matching) {
                        converted.add(entry.getValue().get(index));
                    }
                    rows.put(entry.getKey(), converted);
                }
            }
            retained = parents.size();
            reusedRows = (long) retained * groups.size();
        } else {
            parents = new LinkedHashMap<>();
            rows = new HashMap<>();
            for (State root : roots) {
                parents.put(root, null);
            }
            if (seedWitnesses && old != null && Arrays.stream(matching).anyMatch(i -> i >= 0)) {
                for (var previous : old.parents.entrySet()) {
                    State parent = previous.getValue();
                    State state = previous.getKey();
                    if (parent == null || parents.containsKey(state) || !parents.containsKey(parent)) {
                        continue;
                    }
                    for (int same : matching) {
                        if (same >= 0 && old.rows.get(parent).get(same).contains(state)) {
                            parents.put(state, parent);
                            retained++;
                            break;
                        }
                    }
                }
            }
            var queue = new ArrayDeque<>(parents.keySet());
            while (!queue.isEmpty()) {
                State state = queue.remove();
                var original = old == null || !model.schema.equals(old.schema) ? null : old.rows.get(state);
                var row = new ArrayList<List<State>>(groups.size());
                tlc2.tool.TLCState bound = null;
                for (int group = 0; group < groups.size(); group++) {
                    List<State> targets;
                    if (original != null && matching[group] >= 0) {
                        targets = original.get(matching[group]);
                        reusedRows++;
                    } else {
                        if (bound == null) {
                            bound = model.bind(state);
                        }
                        targets = revision.getGroup(group, state, bound);
                    }
                    row.add(targets);
                    for (State target : targets) {
                        if (!parents.containsKey(target)) {
                            Explore.checkStateBudget(parents.size());
                            parents.put(target, state);
                            queue.add(target);
                        }
                    }
                }
                rows.put(state, row);
            }
        }
        old = new Snapshot(model.schema, groups.stream().map(group -> new Identity(group.name(), group.rowVersion())).toList(),
            roots, parents, rows);
        var edges = new LinkedHashMap<State, Set<State>>();
        State bad = null;
        int violations = 0;
        for (State state : parents.keySet()) {
            if (!model.safe(model.bind(state))) {
                violations++;
                if (bad == null) {
                    bad = state;
                }
            }
            if (captureEdges) {
                var targets = new LinkedHashSet<State>();
                rows.get(state).forEach(targets::addAll);
                edges.put(state, targets);
            }
        }
        return new Explore.Result(parents, edges, Explore.trace(parents, bad), violations);
    }

    private int[] matchingGroups(List<String> schema, List<Group> groups) {
        int[] result = new int[groups.size()];
        Arrays.fill(result, -1);
        if (old == null || !old.schema.equals(schema)) {
            return result;
        }
        var previousByName = new HashMap<String, Integer>();
        for (int i = 0; i < old.groups.size(); i++) {
            previousByName.put(old.groups.get(i).name(), i);
        }
        for (int i = 0; i < groups.size(); i++) {
            var group = groups.get(i);
            Integer previous = previousByName.get(group.name());
            if (previous != null && group.rowVersion() != null
                    && group.rowVersion().equals(old.groups.get(previous).version())) {
                result[i] = previous;
            }
        }
        return result;
    }
}
