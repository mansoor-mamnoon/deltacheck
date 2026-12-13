package deltacheck;

import java.util.List;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

import static deltacheck.Model.State;

/**
 * Expand a bounded window of already discovered BFS ids. No worker writes to
 * the store. The caller joins every task before inserting targets in id order,
 * so scheduling cannot affect discovery order or the chosen counterexample.
 */
final class BatchExpansion implements AutoCloseable {
    record Row(boolean safe, List<State> targets) {}

    private final ExecutorService executor;
    private final Reuse.Revision[] partitions;
    private final boolean invariantsOnly;
    private final Future<?>[] tasks;
    private final Row[] rows;
    private int start;
    private int end;
    int batches;

    BatchExpansion(Reuse.Revision[] partitions, boolean invariantsOnly) {
        this.partitions = partitions;
        this.invariantsOnly = invariantsOnly;
        int count = partitions.length;
        executor = Executors.newFixedThreadPool(count);
        tasks = new Future<?>[count];
        // Rechecks retain no successors, so we can amortize dispatch over more states.
        rows = new Row[(invariantsOnly ? 256 : 32) * count];
    }

    /** Return null for small traversals or a narrow frontier. */
    Row take(Model model, CompactStore store, int id) {
        if (id >= end) {
            int count = Math.min(rows.length, store.size() - id);
            if (id < 4096 || count < 8 * partitions.length) {
                return null;
            }
            start = id;
            end = id + count;
            batches++;
            for (int i = 0; i < partitions.length; i++) {
                int from = count * i / partitions.length;
                int to = count * (i + 1) / partitions.length;
                var next = partitions[i];
                tasks[i] = executor.submit(() -> {
                    for (int j = from; j < to; j++) {
                        State state = store.get(id + j, model.slots.length);
                        var bound = model.bind(state);
                        rows[j] = new Row(model.safe(bound), invariantsOnly ? List.of() : next.get(state, bound));
                    }
                });
            }
            try {
                for (var task : tasks) {
                    task.get();
                }
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                throw new IllegalStateException("Interrupted during successor evaluation", e);
            } catch (ExecutionException e) {
                throw new IllegalStateException("Successor evaluation failed", e.getCause());
            }
        }
        Row result = rows[id - start];
        rows[id - start] = null;
        return result;
    }

    @Override public void close() {
        executor.close();
    }
}
