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
    /** Rows are present only for states that were expanded under the revision's constraints. */
    private record Snapshot(List<String> schema, List<Identity> groups, Set<State> initial,
                            Map<State, State> parents, Map<State, List<List<State>>> rows,
                            List<Certificates.Version> constraints) {}
    private Snapshot old;
    private final boolean seedWitnesses;
    /**
     * The trivial graph-reuse baseline: reuse the previous graph only when roots, every group's
     * row certificate and the constraint certificates are unchanged; otherwise traverse afresh
     * with no witness seeding and no row reuse.
     */
    private final boolean graphOnly;
    boolean reusedGraph;

    Repair(boolean seedWitnesses) {
        this(seedWitnesses, false);
    }

    Repair(boolean seedWitnesses, boolean graphOnly) {
        this.seedWitnesses = seedWitnesses;
        this.graphOnly = graphOnly;
    }
    long retained;
    long reusedRows;

    Explore.Result verify(Model model, Reuse.Revision revision, boolean captureEdges) {
        var groups = new ArrayList<Group>();
        for (int i = 0; i < revision.count(); i++) {
            groups.add(revision.group(i));
        }
        var roots = new LinkedHashSet<State>();
        for (State initial : model.initial()) {
            if (model.admit(initial)) {
                roots.add(initial);
            }
        }
        int[] matching = matchingGroups(model.schema, groups, revision.constraints);
        retained = 0L;
        reusedRows = 0L;
        reusedGraph = false;
        Map<State, State> parents;
        Map<State, List<List<State>>> rows;
        var constraints = revision.constraints;
        // Original rows are reused only when the group's row certificate matches below.
        boolean wholeGraph = old != null
                && (!captureEdges || old.rows.size() == old.parents.size())
                && (old.initial.equals(roots) || Certificates.MUTANT.equals("graph-ignores-init"))
                && groups.size() == old.groups.size()
                && Arrays.stream(matching).allMatch(i -> i >= 0)
                && constraints != null && constraints.equals(old.constraints);
        var identities = groups.stream().map(group -> new Identity(group.name(), group.rowVersion())).toList();
        if (graphOnly && !captureEdges && !wholeGraph) {
            // Only the BFS tree is needed for rechecking invariants and tracing failures.
            // Drop the obsolete snapshot before building its replacement.
            old = null;
            var result = Explore.verify(model, revision, false, List.copyOf(roots));
            old = new Snapshot(model.schema, identities, roots, result.parents(), Map.of(), constraints);
            return result;
        }
        if (!wholeGraph && (graphOnly || Arrays.stream(matching).allMatch(i -> i < 0))) {
            old = null;
        }
        if ((seedWitnesses || graphOnly) && wholeGraph) {
            reusedGraph = true;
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
            if (seedWitnesses && !graphOnly && old != null && Arrays.stream(matching).anyMatch(i -> i >= 0)) {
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
            var rejected = new java.util.HashSet<State>();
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
                        targets = Explore.admitted(model, revision.getGroup(group, state, bound), parents, rejected);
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
        old = new Snapshot(model.schema, identities, roots, parents, rows, constraints);
        if (!captureEdges && model.tool.getInvariants().length == 0) {
            return new Explore.Result(parents, Map.of(), List.of(), 0);
        }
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
                var row = rows.get(state);
                if (row != null) {
                    row.forEach(targets::addAll);
                }
                edges.put(state, targets);
            }
        }
        return new Explore.Result(parents, edges, Explore.trace(parents, bad), violations);
    }

    private int[] matchingGroups(List<String> schema, List<Group> groups,
                                 List<Certificates.Version> constraints) {
        int[] result = new int[groups.size()];
        Arrays.fill(result, -1);
        // Adjacency rows are filtered by the state constraints, so they belong to them too.
        if (old == null || !old.schema.equals(schema) || constraints == null
                || !constraints.equals(old.constraints)) {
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
