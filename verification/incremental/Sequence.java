package deltacheck;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Locale;

import tlc2.util.FP64;

public final class Sequence {
    private Sequence() {}

    private static String time(long nanos) {
        return String.format(Locale.ROOT, "%.6f", nanos / 1.0e6);
    }

    public static void main(String[] args) throws IOException {
        if (args.length < 4 || args.length % 2 != 0) {
            throw new IllegalArgumentException("Usage: mode graph_directory_or_- (module.tla config.cfg)+");
        }
        FP64.Init();
        var mode = Reuse.Mode.valueOf(args[0].toUpperCase(Locale.ROOT));
        int workers = Integer.getInteger("deltacheck.workers", 1);
        if (workers < 1 || workers > 64) {
            throw new IllegalArgumentException("Expected 1 to 64 workers");
        }
        if (!Boolean.getBoolean("deltacheck.compact") || Profile.ON || System.getProperty("deltacheck.cacheDir") != null) {
            workers = 1;
        }
        var caches = new Reuse[workers];
        for (int w = 0; w < workers; w++) {
            caches[w] = new Reuse(mode, workers);
        }
        var cache = caches[0];
        if (System.getProperty("deltacheck.cacheDir") != null) {
            cache.persistence = new PersistentTables(Path.of(System.getProperty("deltacheck.cacheDir")),
                Toolchain.identity(), Long.getLong("deltacheck.cacheBytes", 4L << 30));
        }
        var repair = switch (mode) {
            case ROWS -> new Repair(false);
            case REPAIR, COMBINED -> new Repair(true);
            case GRAPH, AUTO -> new Repair(false, true);
            default -> null;
        };
        Path graphs = args[1].equals("-") ? null : Files.createDirectories(Path.of(args[1]));
        var edits = new EditClassifier();
        // Large state spaces: packed or serialized exact states (optionally in memory-mapped files).
        CompactSearch compact = null;
        if (Boolean.getBoolean("deltacheck.compact")) {
            if (repair != null && mode != Reuse.Mode.GRAPH && mode != Reuse.Mode.AUTO) {
                throw new IllegalArgumentException("Mode " + mode + " keeps per-state adjacency and has no compact form");
            }
            String directory = System.getProperty("deltacheck.storeDir");
            compact = new CompactSearch(directory == null ? null : Path.of(directory),
                mode == Reuse.Mode.GRAPH || mode == Reuse.Mode.AUTO);
        }
        for (int i = 2; i < args.length; i += 2) {
            long started = System.nanoTime();
            Path source = Path.of(args[i]);
            var model = new Model(source, Path.of(args[i + 1]));
            long parsed = System.nanoTime();
            var certificates = new Certificates(model, source);
            var groups = certificates.groups();
            if (Boolean.getBoolean("deltacheck.exportCore")) {
                CoreExport.export(model, groups, certificates::resolveOverride, System.out);
            }
            if (Boolean.getBoolean("deltacheck.debug")) {
                if (certificates.environmentReason != null) {
                    System.out.println("DC_FALLBACK " + certificates.environmentReason);
                }
                for (var group : groups) {
                    System.out.printf(Locale.ROOT, "DC_GROUP %s plan=%s certificate=%s reads=%s residual=%s%n",
                        group.name(), group.witnesses() != null,
                        group.version() == null ? "none" : Integer.toHexString(group.version().hashCode()),
                        java.util.Arrays.toString(group.reads()), java.util.Arrays.toString(group.residual()));
                }
            }
            if (Boolean.getBoolean("deltacheck.classifyOnly")) {
                // Certificates only, no search: for classifying a history's edits cheaply.
                System.out.println("DC_EDIT " + edits.classify((i - 2) / 2, groups, certificates));
                continue;
            }
            var reuse = cache.new Revision(model, groups);
            reuse.constraints = certificates.constraints();
            long prepared = System.nanoTime();
            int index = (i - 2) / 2;
            if (compact != null) {
                boolean parallel = workers > 1 && ((reuse.constraints != null
                    && reuse.certifiedGroups == groups.size() && certificates.invariants() != null
                    && groups.stream().allMatch(g -> g.rowVersion() != null)) || certificates.parallelSafe(source));
                var partitions = new Reuse.Revision[parallel ? workers : 1];
                partitions[0] = reuse;
                for (int w = 1; w < partitions.length; w++) {
                    partitions[w] = caches[w].new Revision(model, groups);
                }
                prepared = System.nanoTime();
                var outcome = compact.run(model, partitions, groups, reuse.constraints,
                    graphs == null ? null : graphs.resolve(index + ".tsv"));
                for (int w = 1; w < partitions.length; w++) {
                    reuse.addCounters(partitions[w]);
                }
                if (outcome.violations() > 0 && !Explore.validTrace(model, outcome.counterexample())) {
                    throw new IllegalStateException("Invalid counterexample");
                }
                long done = System.nanoTime();
                System.out.printf(Locale.ROOT,
                    "DC_SEQUENCE {\"revision\":%d,\"total_ms\":%s,\"parse_ms\":%s,\"prepare_ms\":%s,"
                    + "\"search_ms\":%s,\"states\":%d,\"violations\":%d,\"trace_length\":%d,"
                    + "\"evaluations\":%d,\"hits\":%d,\"misses\":%d,\"groups\":%d,"
                    + "\"certified_groups\":%d,\"projected_groups\":%d,\"kept_groups\":%d,"
                    + "\"entries\":%d,\"dropped_entries\":%d,\"revived_groups\":%d,\"retained_states\":0,\"reused_rows\":0,"
                    + "\"reused_graph\":%b,\"compact\":true,\"workers\":%d,\"parallel_batches\":%d,"
                    + "\"edges\":%d,\"collisions\":%d,\"store_bytes\":%d}%n",
                    index, time(done - started), time(parsed - started), time(prepared - parsed),
                    time(done - prepared), outcome.states(), outcome.violations(), outcome.counterexample().size(),
                    reuse.evaluations, reuse.hits, reuse.misses, reuse.count(), reuse.certifiedGroups,
                    reuse.projectedGroups, reuse.keptGroups, reuse.entries, reuse.droppedEntries, reuse.revivedGroups,
                    outcome.reusedGraph(), partitions.length, outcome.batches(), outcome.edges(), outcome.collisions(), outcome.footprint());
                cache.persist();
                printPersistence(cache);
                if (cache.internedValues() >= 0) {
                    long values = java.util.Arrays.stream(caches).mapToLong(Reuse::internedValues).sum();
                    System.out.println("DC_INTERNED {\"values\":" + values + "}");
                }
                printProfile();
                System.out.println("DC_EDIT " + edits.classify(index, groups, certificates));
                continue;
            }
            var result = repair == null ? Explore.verify(model, reuse, graphs != null)
                : repair.verify(model, reuse, graphs != null);
            if (result.violations() > 0 && !Explore.validTrace(model, result.counterexample())) {
                throw new IllegalStateException("Invalid counterexample");
            }
            long ended = System.nanoTime();
            if (graphs != null) {
                Main.writeGraph(graphs.resolve(index + ".tsv"), model, result);
            }
            System.out.printf(Locale.ROOT,
                "DC_SEQUENCE {\"revision\":%d,\"total_ms\":%s,\"parse_ms\":%s,\"prepare_ms\":%s,"
                + "\"search_ms\":%s,\"states\":%d,\"violations\":%d,\"trace_length\":%d,"
                + "\"evaluations\":%d,\"hits\":%d,\"misses\":%d,\"groups\":%d,"
                + "\"certified_groups\":%d,\"projected_groups\":%d,\"kept_groups\":%d,"
                + "\"entries\":%d,\"dropped_entries\":%d,\"revived_groups\":%d,\"retained_states\":%d,\"reused_rows\":%d,"
                + "\"reused_graph\":%b}%n",
                index, time(ended - started), time(parsed - started), time(prepared - parsed),
                time(ended - prepared), result.parents().size(), result.violations(),
                result.counterexample().size(), reuse.evaluations, reuse.hits, reuse.misses, reuse.count(),
                reuse.certifiedGroups, reuse.projectedGroups, reuse.keptGroups, reuse.entries, reuse.droppedEntries, reuse.revivedGroups,
                repair == null ? 0 : repair.retained, repair == null ? 0 : repair.reusedRows,
                repair != null && repair.reusedGraph);
            cache.persist();
            printPersistence(cache);
            if (cache.internedValues() >= 0) {
                System.out.println("DC_INTERNED {\"values\":" + cache.internedValues() + "}");
            }
            printProfile();
            System.out.println("DC_EDIT " + edits.classify(index, groups, certificates));
        }
    }

    private static void printProfile() {
        if (Profile.ON) {
            System.out.println(Profile.report());
        }
    }

    private static void printPersistence(Reuse cache) {
        var p = cache.persistence;
        if (p == null) {
            return;
        }
        System.out.printf(Locale.ROOT,
            "DC_PERSIST {\"tables_loaded\":%d,\"files_loaded\":%d,\"files_rejected\":%d,\"files_written\":%d,"
            + "\"bytes_read\":%d,\"bytes_written\":%d,\"io_ms\":%s}%n",
            cache.persistedTables, p.loaded, p.rejected, p.written, p.bytesRead, p.bytesWritten, time(p.nanos));
    }
}
