package deltacheck;

import java.util.Arrays;

import tlc2.util.FP64;
import tlc2.value.impl.Value;

/**
 * Stable ids for frozen TLC values. A fingerprint only locates candidates, and
 * equality and representation decide membership. A small direct cache avoids
 * fingerprinting the same unchanged tree across actions and successive rows.
 * Like the stores that own it, this pool is confined to a single traversal thread.
 */
final class ValuePool {
    private final int[] recent = new int[4096];
    private Value[] values = new Value[256];
    private long[] fingerprints = new long[256];
    // Store id + 1 so that zero denotes an unused slot.
    private int[] index = new int[512];
    private int size;

    int size() {
        return size;
    }

    Value get(int id) {
        return values[id];
    }

    long fingerprint(int id) {
        return fingerprints[id];
    }

    int find(Value value) {
        return intern(value, 0);
    }

    int intern(Value value) {
        return intern(value, Integer.MAX_VALUE);
    }

    /** At capacity only look up existing values. Assigned ids never change. */
    int intern(Value value, int limit) {
        int cacheSlot = System.identityHashCode(value) & (recent.length - 1);
        int cached = recent[cacheSlot] - 1;
        if (cached >= 0 && values[cached] == value) {
            return cached;
        }
        long fp = value.fingerPrint(FP64.New());
        int slot = locate(fp);
        while (index[slot] != 0) {
            int id = index[slot] - 1;
            if (fingerprints[id] == fp && (values[id] == value
                    || value.equals(values[id]) && FiniteValues.sameRepresentation(value, values[id]))) {
                recent[cacheSlot] = id + 1;
                return id;
            }
            slot = (slot + 1) & (index.length - 1);
        }
        if (size >= limit) {
            return -1;
        }
        int id = size++;
        values[id] = value;
        fingerprints[id] = fp;
        recent[cacheSlot] = index[slot] = id + 1;
        if (size == values.length) {
            grow();
        }
        return id;
    }

    private int locate(long fp) {
        return (int) (fp ^ (fp >>> 32)) & (index.length - 1);
    }

    private void grow() {
        values = Arrays.copyOf(values, size * 2);
        fingerprints = Arrays.copyOf(fingerprints, size * 2);
        index = new int[index.length * 2];
        for (int i = 0; i < size; i++) {
            int slot = locate(fingerprints[i]);
            while (index[slot] != 0) {
                slot = (slot + 1) & (index.length - 1);
            }
            index[slot] = i + 1;
        }
    }
}
