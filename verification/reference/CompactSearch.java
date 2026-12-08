package deltacheck;

import java.io.BufferedWriter;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Base64;
import java.util.Collections;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;

import tlc2.tool.TLCState;

import static deltacheck.Model.State;

/**
 * Breadth-first search over a {@link CompactStore}, for state spaces too large for
 * {@link Explore}. It supports the full, exact and projected modes and the trivial graph-reuse
 * baseline; modes that keep per-state adjacency (rows, repair, combined) are not available here.
 */
final class CompactSearch implements AutoCloseable {
    record Outcome(int states, long edges, int violations, List<State> counterexample, boolean reusedGraph,
                   long collisions, long footprint) {}

    private final Path storeDirectory;
    private final boolean graphReuse;
    private CompactStore previous;
    private Set<State> previousRoots;
    private Map<String, Certificates.RowVersion> previousRows;
    private List<Certificates.Version> previousConstraints;
    private Path previousGraph;

    CompactSearch(Path storeDirectory, boolean graphReuse) {
        this.storeDirectory = storeDirectory;
        this.graphReuse = graphReuse;
    }

    Outcome run(Model model, Explore.Successors next, List<Certificates.Group> groups,
                List<Certificates.Version> constraints, Path graph) throws IOException {
        var roots = new LinkedHashSet<State>();
        for (State initial : model.initial()) {
            if (model.admit(initial)) {
                roots.add(initial);
            }
        }
        var rows = new HashMap<String, Certificates.RowVersion>();
        boolean certified = constraints != null;
        for (var group : groups) {
            certified &= group.rowVersion() != null;
            rows.put(group.name(), group.rowVersion());
        }
        if (graphReuse && previous != null && certified && roots.equals(previousRoots)
                && rows.equals(previousRows) && Objects.equals(constraints, previousConstraints)) {
            return recheck(model, graph);
        }
        if (previous != null) {
            previous.close();
        }
        var store = new CompactStore(storeDirectory == null ? null
            : storeDirectory.resolve("revision-" + System.nanoTime()));
        var base64 = Base64.getEncoder();
        int slots = model.schema.size();
        long edges = 0;
        int bad = -1;
        int violations = 0;
        try (BufferedWriter writer = graph == null ? null : Files.newBufferedWriter(graph)) {
            for (State root : roots) {
                long added = store.add(root, -1);
                if (writer != null && (added >>> 32) == 1) {
                    writeState(writer, base64, model, (int) added, root);
                }
            }
            long started = System.nanoTime();
            for (int id = 0; id < store.size(); id++) {
                if (id > 0 && id % 500_000 == 0) {
                    System.err.printf("DC_PROGRESS {\"expanded\":%d,\"stored\":%d,\"seconds\":%.1f,\"store_bytes\":%d}%n",
                        id, store.size(), (System.nanoTime() - started) / 1e9, store.footprint());
                }
                State state = store.get(id, slots);
                TLCState bound = model.bind(state);
                long checked = Profile.now();
                boolean safe = model.safe(bound);
                if (Profile.ON) {
                    Profile.invariant += System.nanoTime() - checked;
                }
                if (!safe) {
                    violations++;
                    if (bad < 0) {
                        bad = id;
                    }
                }
                for (State target : next.get(state, bound)) {
                    long added;
                    long stored = Profile.now();
                    Explore.checkStateBudget(store.size());
                    if (model.constrained) {
                        int known = store.find(target);
                        if (known >= 0) {
                            added = known;
                        } else if (model.admit(target)) {
                            added = store.add(target, id);
                        } else {
                            if (Profile.ON) {
                                Profile.store += System.nanoTime() - stored;
                            }
                            continue;
                        }
                    } else {
                        added = store.add(target, id);
                    }
                    if (Profile.ON) {
                        Profile.store += System.nanoTime() - stored;
                    }
                    edges++;
                    if (writer != null) {
                        if ((added >>> 32) == 1) {
                            writeState(writer, base64, model, (int) added, target);
                        }
                        writer.write("e\t" + id + "\t" + (int) added + "\n");
                    }
                }
            }
            var trace = trace(store, bad, slots);
            if (writer != null) {
                for (int id : traceIds(store, bad)) {
                    writer.write("c\t" + id + "\n");
                }
            }
            previous = store;
            previousRoots = roots;
            previousRows = rows;
            previousConstraints = constraints;
            previousGraph = graph;
            return new Outcome(store.size(), edges, violations, trace, false, store.collisions, store.footprint());
        }
    }

    /** The graph-reuse baseline: same graph, revised invariants. */
    private Outcome recheck(Model model, Path graph) throws IOException {
        int slots = model.schema.size();
        int bad = -1;
        int violations = 0;
        for (int id = 0; id < previous.size(); id++) {
            if (!model.safe(model.bind(previous.get(id, slots)))) {
                violations++;
                if (bad < 0) {
                    bad = id;
                }
            }
        }
        if (graph != null) {
            try (BufferedWriter writer = Files.newBufferedWriter(graph)) {
                for (String line : Files.readAllLines(previousGraph, StandardCharsets.UTF_8)) {
                    if (!line.startsWith("c\t")) {
                        writer.write(line + "\n");
                    }
                }
                for (int id : traceIds(previous, bad)) {
                    writer.write("c\t" + id + "\n");
                }
            }
            previousGraph = graph;
        }
        return new Outcome(previous.size(), -1, violations, trace(previous, bad, slots), true,
            previous.collisions, previous.footprint());
    }

    private static void writeState(BufferedWriter writer, Base64.Encoder base64, Model model, int id, State state)
            throws IOException {
        writer.write("s\t" + id + "\t"
            + base64.encodeToString(model.label(state).getBytes(StandardCharsets.UTF_8)) + "\n");
    }

    private static List<Integer> traceIds(CompactStore store, int bad) {
        var ids = new ArrayList<Integer>();
        for (int at = bad; at >= 0; at = store.parent(at)) {
            ids.add(at);
        }
        Collections.reverse(ids);
        return ids;
    }

    private static List<State> trace(CompactStore store, int bad, int slots) {
        var states = new ArrayList<State>();
        for (int id : traceIds(store, bad)) {
            states.add(store.get(id, slots));
        }
        return states;
    }

    @Override public void close() throws IOException {
        if (previous != null) {
            previous.close();
        }
    }
}
