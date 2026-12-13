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
                   long collisions, long footprint, int batches) {}

    private final Path storeDirectory;
    private final boolean graphReuse;
    private CompactStore previous;
    private List<String> previousSchema;
    private Set<State> previousRoots;
    private Map<String, Certificates.RowVersion> previousRows;
    private List<Certificates.Version> previousConstraints;
    private Path previousGraph;

    CompactSearch(Path storeDirectory, boolean graphReuse) {
        this.storeDirectory = storeDirectory;
        this.graphReuse = graphReuse;
    }

    Outcome run(Model model, Reuse.Revision[] partitions, List<Certificates.Group> groups,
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
                && model.schema.equals(previousSchema) && rows.equals(previousRows) && Objects.equals(constraints, previousConstraints)) {
            return recheck(model, graph, partitions);
        }
        if (previous != null) {
            previous.close();
            previous = null;
        }
        var store = new CompactStore(storeDirectory);
        var base64 = Base64.getEncoder();
        int slots = model.schema.size();
        long edges = 0;
        int bad = -1;
        int violations = 0;
        try (BufferedWriter writer = graph == null ? null : Files.newBufferedWriter(graph);
             var batch = partitions.length == 1 ? null : new BatchExpansion(partitions, false)) {
            for (State root : roots) {
                long added = store.add(root, -1, model);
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
                var row = batch == null ? null : batch.take(model, store, id);
                boolean safe;
                List<State> targets;
                if (row != null) {
                    safe = row.safe();
                    targets = row.targets();
                } else {
                    State state = store.get(id, slots);
                    TLCState bound = model.bind(state);
                    long checked = Profile.now();
                    safe = model.safe(bound);
                    if (Profile.ON) {
                        Profile.invariant += System.nanoTime() - checked;
                    }
                    targets = partitions[0].get(state, bound);
                }
                if (!safe) {
                    violations++;
                    if (bad < 0) {
                        bad = id;
                    }
                }
                for (State target : targets) {
                    long stored = Profile.now();
                    long added = store.add(target, id, model);
                    if (Profile.ON) {
                        Profile.store += System.nanoTime() - stored;
                    }
                    if (added < 0) {
                        continue;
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
            previousSchema = model.schema;
            previousRoots = roots;
            previousRows = rows;
            previousConstraints = constraints;
            previousGraph = graph;
            return new Outcome(store.size(), edges, violations, trace, false, store.collisions,
                store.footprint(), batch == null ? 0 : batch.batches);
        }
    }

    /** The graph-reuse baseline: same graph, revised invariants. */
    private Outcome recheck(Model model, Path graph, Reuse.Revision[] partitions) throws IOException {
        int slots = model.schema.size();
        int bad = -1;
        int violations = 0;
        int toCheck = model.tool.getInvariants().length == 0 ? 0 : previous.size();
        int batches;
        try (var batch = partitions.length == 1 ? null : new BatchExpansion(partitions, true)) {
            for (int id = 0; id < toCheck; id++) {
                var row = batch == null ? null : batch.take(model, previous, id);
                boolean safe = row == null ? model.safe(model.bind(previous.get(id, slots))) : row.safe();
                if (!safe) {
                    violations++;
                    if (bad < 0) {
                        bad = id;
                    }
                }
            }
            batches = batch == null ? 0 : batch.batches;
        }
        if (graph != null) {
            try (var reader = Files.newBufferedReader(previousGraph);
                 var writer = Files.newBufferedWriter(graph)) {
                for (String line; (line = reader.readLine()) != null;) {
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
            previous.collisions, previous.footprint(), batches);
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
            previous = null;
        }
    }
}
