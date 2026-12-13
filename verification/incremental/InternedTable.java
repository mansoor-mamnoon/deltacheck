package deltacheck;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.IntBuffer;
import java.nio.channels.FileChannel;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.AbstractMap;
import java.util.AbstractSet;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.Iterator;
import java.util.List;
import java.util.Map;
import java.util.NoSuchElementException;
import java.util.Set;

import tlc2.value.impl.Value;

import static deltacheck.Model.State;

/**
 * A memo table whose keys and rows are kept as integer ids of interned TLC values instead of live
 * value trees (-Ddeltacheck.internedTables=true).
 *
 * <p>Every value that occurs in a key or a row is interned once in a {@link Values} pool, which
 * uses the same {@code Value.equals}/{@code hashCode} as the object tables, so two keys get the
 * same ids exactly when the object tables would consider them equal. An entry is stored as one
 * record of ints {@code [keyLength, key..., rowLength, row...]} in large int chunks (heap arrays,
 * or memory-mapped files with -Ddeltacheck.tableDir) and indexed by open addressing on a 64-bit
 * hash of the key ids. A hash match is confirmed by comparing every key id, so lookups are exact.
 * Rows are decoded into states that share the pooled values, so a hit allocates no value trees.
 */
final class InternedTable extends AbstractMap<Object, List<State>> {
    /** Interned values of one process; ids are stable for the process lifetime. */
    static final class Values {
        private final HashMap<Value, Integer> ids = new HashMap<>();
        private final ArrayList<Value> values = new ArrayList<>();

        int intern(Value value) {
            Integer id = ids.get(value);
            if (id == null) {
                id = values.size();
                values.add(value);
                ids.put(value, id);
            }
            return id;
        }

        /** The id of an already interned value, or -1. */
        int find(Value value) {
            Integer id = ids.get(value);
            return id == null ? -1 : id;
        }

        Value get(int id) {
            return values.get(id);
        }

        int size() {
            return values.size();
        }
    }

    private static final int CHUNK = 1 << 24;
    private static final int STATE_KEY = 0;
    private static final int WITNESS_KEY = 1;
    private final Values pool;
    private final Path directory;
    private final List<IntBuffer> chunks = new ArrayList<>();
    private int chunkUsed;
    private int chunkCapacity;
    private long[] hashes = new long[1 << 10];
    private long[] locations = new long[1 << 10];
    private int size;
    long storedInts;

    InternedTable(Values pool, Path directory) {
        this.pool = pool;
        this.directory = directory;
        Arrays.fill(locations, -1);
    }

    @Override public int size() {
        return size;
    }

    @Override public List<State> get(Object key) {
        int[] encoded = encodeKey(key, false);
        if (encoded == null) {
            return null;
        }
        long hash = hash(encoded);
        int mask = locations.length - 1;
        for (int slot = (int) hash & mask; locations[slot] >= 0; slot = (slot + 1) & mask) {
            if (hashes[slot] == hash && keyEquals(locations[slot], encoded)) {
                return decodeRow(locations[slot], encoded.length);
            }
        }
        return null;
    }

    @Override public List<State> put(Object key, List<State> row) {
        int[] encoded = encodeKey(key, true);
        long hash = hash(encoded);
        int mask = locations.length - 1;
        int slot = (int) hash & mask;
        for (; locations[slot] >= 0; slot = (slot + 1) & mask) {
            if (hashes[slot] == hash && keyEquals(locations[slot], encoded)) {
                // Rows are only stored after a miss; an overwrite appends a fresh record.
                locations[slot] = append(encoded, encodeRow(row));
                return null;
            }
        }
        hashes[slot] = hash;
        locations[slot] = append(encoded, encodeRow(row));
        size++;
        if (size * 2L > locations.length) {
            rehash();
        }
        return null;
    }

    @Override public Set<Entry<Object, List<State>>> entrySet() {
        return new AbstractSet<>() {
            @Override public int size() {
                return size;
            }

            @Override public Iterator<Entry<Object, List<State>>> iterator() {
                return new Iterator<>() {
                    private int slot = advance(0);

                    private int advance(int from) {
                        while (from < locations.length && locations[from] < 0) {
                            from++;
                        }
                        return from;
                    }

                    @Override public boolean hasNext() {
                        return slot < locations.length;
                    }

                    @Override public Entry<Object, List<State>> next() {
                        if (!hasNext()) {
                            throw new NoSuchElementException();
                        }
                        long at = locations[slot];
                        slot = advance(slot + 1);
                        int[] key = readKey(at);
                        return Map.entry(decodeKey(key), decodeRow(at, key.length));
                    }
                };
            }
        };
    }

    // Keys: [STATE_KEY, ids of the projected state] or [WITNESS_KEY, n, n ids of the state, witness ids].
    private int[] encodeKey(Object key, boolean intern) {
        Value[] state;
        List<Value> witness = null;
        if (key instanceof State s) {
            state = s.values;
        } else if (key instanceof Reuse.WitnessKey w) {
            state = w.input().values;
            witness = Certificates.MUTANT.equals("interned-no-witness") ? null : w.witness();
        } else {
            throw new IllegalArgumentException("Unexpected memo key " + key.getClass());
        }
        int header = witness == null ? 1 : 2;
        int[] encoded = new int[header + state.length + (witness == null ? 0 : witness.size())];
        encoded[0] = witness == null ? STATE_KEY : WITNESS_KEY;
        if (witness != null) {
            encoded[1] = state.length;
        }
        int at = header;
        for (Value value : state) {
            int id = intern ? pool.intern(value) : pool.find(value);
            if (id < 0) {
                return null;
            }
            encoded[at++] = id;
        }
        if (witness != null) {
            for (Value value : witness) {
                int id = intern ? pool.intern(value) : pool.find(value);
                if (id < 0) {
                    return null;
                }
                encoded[at++] = id;
            }
        }
        return encoded;
    }

    private Object decodeKey(int[] encoded) {
        if (encoded[0] == STATE_KEY) {
            return new State(values(encoded, 1, encoded.length - 1));
        }
        int n = encoded[1];
        var state = new State(values(encoded, 2, n));
        return new Reuse.WitnessKey(state, List.of(values(encoded, 2 + n, encoded.length - 2 - n)));
    }

    private Value[] values(int[] ids, int from, int count) {
        var result = new Value[count];
        for (int i = 0; i < count; i++) {
            result[i] = pool.get(ids[from + i]);
        }
        return result;
    }

    // Rows: [number of states, then per state its width and value ids].
    private int[] encodeRow(List<State> row) {
        int length = 1;
        for (State state : row) {
            length += 1 + state.values.length;
        }
        int[] encoded = new int[length];
        encoded[0] = row.size();
        int at = 1;
        for (State state : row) {
            encoded[at++] = state.values.length;
            for (Value value : state.values) {
                encoded[at++] = pool.intern(value);
            }
        }
        return encoded;
    }

    private List<State> decodeRow(long at, int keyLength) {
        IntBuffer chunk = chunks.get((int) (at >>> 32));
        int position = (int) at + 2 + keyLength;
        int count = chunk.get(position++);
        if (count == 0) {
            return List.of();
        }
        var states = count > 1 ? new ArrayList<State>(count) : null;
        for (int i = 0; i < count; i++) {
            var values = new Value[chunk.get(position++)];
            for (int j = 0; j < values.length; j++) {
                values[j] = pool.get(chunk.get(position++));
            }
            var state = new State(values);
            if (count == 1) {
                return List.of(state);
            }
            states.add(state);
        }
        return states;
    }

    private boolean keyEquals(long at, int[] key) {
        var chunk = chunks.get((int) (at >>> 32));
        int position = (int) at;
        if (chunk.get(position++) != key.length) {
            return false;
        }
        for (int id : key) {
            if (chunk.get(position++) != id) {
                return false;
            }
        }
        return true;
    }

    private int[] readKey(long at) {
        return read(at + 1, read(at));
    }

    private long append(int[] key, int[] row) {
        int length = 2 + key.length + row.length;
        if (length > CHUNK) {
            throw new IllegalStateException("Memo entry larger than a chunk: " + length + " ints");
        }
        if (chunkUsed + length > chunkCapacity) {
            // Many certificates have only a few rows. Grow from 4 KiB to 64 MiB per chunk.
            chunkCapacity = Math.max(length, Math.min(CHUNK, Math.max(1024, chunkCapacity * 2)));
            chunks.add(newChunk(chunkCapacity));
            chunkUsed = 0;
        }
        var chunk = chunks.get(chunks.size() - 1);
        int position = chunkUsed;
        chunk.put(position++, key.length);
        chunk.put(position, key);
        position += key.length;
        chunk.put(position++, row.length);
        chunk.put(position, row);
        long at = ((long) (chunks.size() - 1) << 32) | chunkUsed;
        chunkUsed += length;
        storedInts += length;
        return at;
    }

    // Records never straddle chunks, so an offset within a record stays in its chunk.
    private int read(long at) {
        return chunks.get((int) (at >>> 32)).get((int) at);
    }

    private int[] read(long at, int length) {
        int[] result = new int[length];
        chunks.get((int) (at >>> 32)).get((int) at, result);
        return result;
    }

    private IntBuffer newChunk(int capacity) {
        if (directory == null) {
            return IntBuffer.allocate(capacity);
        }
        try {
            Files.createDirectories(directory);
            var path = Files.createTempFile(directory, "table-", ".bin");
            // The mapping remains valid after closing the descriptor.
            try (var channel = FileChannel.open(path, StandardOpenOption.READ, StandardOpenOption.WRITE,
                    StandardOpenOption.DELETE_ON_CLOSE)) {
                return channel.map(FileChannel.MapMode.READ_WRITE, 0, (long) capacity * Integer.BYTES)
                    .asIntBuffer();
            }
        } catch (IOException ex) {
            throw new UncheckedIOException(ex);
        }
    }

    private void rehash() {
        long[] oldHashes = hashes;
        long[] oldLocations = locations;
        hashes = new long[oldHashes.length * 2];
        locations = new long[oldLocations.length * 2];
        Arrays.fill(locations, -1);
        int mask = locations.length - 1;
        for (int i = 0; i < oldLocations.length; i++) {
            if (oldLocations[i] < 0) {
                continue;
            }
            int slot = (int) oldHashes[i] & mask;
            while (locations[slot] >= 0) {
                slot = (slot + 1) & mask;
            }
            hashes[slot] = oldHashes[i];
            locations[slot] = oldLocations[i];
        }
    }

    private static long hash(int[] key) {
        long h = 0x9E3779B97F4A7C15L;
        for (int id : key) {
            h = (h ^ id) * 0xff51afd7ed558ccdL;
            h ^= h >>> 29;
        }
        return h;
    }

    /** Resident bytes of the index and records (excluding the shared value pool). */
    long footprint() {
        return locations.length * 16L + storedInts * Integer.BYTES;
    }
}
