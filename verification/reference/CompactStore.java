package deltacheck;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.ByteBuffer;
import java.nio.MappedByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

import tlc2.util.FP64;
import tlc2.value.ValueInputStream;
import tlc2.value.ValueOutputStream;
import tlc2.value.impl.Value;

import static deltacheck.Model.State;

/**
 * An exact set of reached states with breadth-first ids, for state spaces too large to keep as
 * live TLC values.
 *
 * <p>Each state is stored once as its TLC serialization in large byte chunks, which are heap
 * arrays or, with a directory, memory-mapped files that the operating system pages to disk. An
 * open-addressing index maps TLC's representation-independent 64-bit fingerprint to ids. A
 * fingerprint match is never trusted: the stored state is compared with the candidate by its
 * bytes and, if those differ, by deserializing it and comparing TLC values. Two distinct states
 * with equal fingerprints therefore both get ids (and are counted in {@link #collisions}).
 *
 * <p>Ids are assigned in insertion order, so a breadth-first search uses the id order as its
 * queue. Parents are kept as ids for counterexample traces.
 */
final class CompactStore implements AutoCloseable {
    private static final int CHUNK = 1 << 26;
    private final List<ByteBuffer> chunks = new ArrayList<>();
    private final List<FileChannel> channels = new ArrayList<>();
    private final Path directory;
    private int chunkUsed = CHUNK;
    private long[] location = new long[1 << 16];
    private int[] length = new int[1 << 16];
    private long[] fingerprint = new long[1 << 16];
    private int[] parent = new int[1 << 16];
    private int[] table = new int[1 << 17];
    private int size;
    long collisions;
    long storedBytes;

    CompactStore(Path directory) throws IOException {
        this.directory = directory;
        if (directory != null) {
            Files.createDirectories(directory);
        }
        Arrays.fill(table, -1);
    }

    int size() {
        return size;
    }

    int parent(int id) {
        return parent[id];
    }

    static long fingerprint(State state) {
        long fp = FP64.New();
        for (Value value : state.values) {
            fp = value.fingerPrint(fp);
        }
        return fp;
    }

    static byte[] serialize(State state) {
        try {
            var bytes = new ByteArrayOutputStream(256);
            var out = new ValueOutputStream(bytes, false);
            for (Value value : state.values) {
                value.write(out);
            }
            out.close();
            return bytes.toByteArray();
        } catch (IOException ex) {
            throw new UncheckedIOException(ex);
        }
    }

    private byte[] bytes(int id) {
        var buffer = chunks.get((int) (location[id] >>> 32)).duplicate();
        buffer.position((int) location[id]);
        var result = new byte[length[id]];
        buffer.get(result);
        return result;
    }

    State get(int id, int slots) {
        try {
            var in = new ValueInputStream(new ByteArrayInputStream(bytes(id)));
            var values = new Value[slots];
            for (int i = 0; i < slots; i++) {
                values[i] = (Value) in.read();
            }
            return new State(values);
        } catch (IOException ex) {
            throw new UncheckedIOException(ex);
        }
    }

    /** The id of {@code state} if stored, or -1. */
    int find(State state) {
        long fp = fingerprint(state);
        byte[] candidate = null;
        int mask = table.length - 1;
        for (int slot = (int) mix(fp) & mask; table[slot] >= 0; slot = (slot + 1) & mask) {
            int id = table[slot];
            if (fingerprint[id] == fp) {
                if (candidate == null) {
                    candidate = serialize(state);
                }
                if (Arrays.equals(candidate, bytes(id)) || get(id, state.values.length).equals(state)) {
                    return id;
                }
            }
        }
        return -1;
    }

    /** Store {@code state} with {@code parentId} unless present; returns its id and whether it is new. */
    long add(State state, int parentId) {
        long fp = fingerprint(state);
        byte[] candidate = null;
        int mask = table.length - 1;
        int slot = (int) mix(fp) & mask;
        boolean sameFingerprint = false;
        for (; table[slot] >= 0; slot = (slot + 1) & mask) {
            int id = table[slot];
            if (fingerprint[id] == fp) {
                if (candidate == null) {
                    candidate = serialize(state);
                }
                if (Arrays.equals(candidate, bytes(id)) || get(id, state.values.length).equals(state)) {
                    return id;
                }
                sameFingerprint = true;
            }
        }
        if (sameFingerprint) {
            collisions++;
        }
        if (candidate == null) {
            candidate = serialize(state);
        }
        int id = size++;
        ensureCapacity(size);
        location[id] = append(candidate);
        length[id] = candidate.length;
        fingerprint[id] = fp;
        parent[id] = parentId;
        table[slot] = id;
        storedBytes += candidate.length;
        if (size * 2L > table.length) {
            rehash();
        }
        return id | (1L << 32);
    }

    private long append(byte[] bytes) {
        if (chunkUsed + bytes.length > CHUNK) {
            chunks.add(newChunk());
            chunkUsed = 0;
        }
        var buffer = chunks.get(chunks.size() - 1).duplicate();
        buffer.position(chunkUsed);
        buffer.put(bytes);
        long at = ((long) (chunks.size() - 1) << 32) | chunkUsed;
        chunkUsed += bytes.length;
        return at;
    }

    private ByteBuffer newChunk() {
        if (directory == null) {
            return ByteBuffer.allocate(CHUNK);
        }
        try {
            var path = directory.resolve("states-" + chunks.size() + ".bin");
            var channel = FileChannel.open(path, StandardOpenOption.CREATE, StandardOpenOption.READ,
                StandardOpenOption.WRITE, StandardOpenOption.TRUNCATE_EXISTING, StandardOpenOption.DELETE_ON_CLOSE);
            channels.add(channel);
            MappedByteBuffer mapped = channel.map(FileChannel.MapMode.READ_WRITE, 0, CHUNK);
            return mapped;
        } catch (IOException ex) {
            throw new UncheckedIOException(ex);
        }
    }

    private void ensureCapacity(int needed) {
        if (needed <= location.length) {
            return;
        }
        int capacity = Math.max(needed, location.length * 2);
        location = Arrays.copyOf(location, capacity);
        length = Arrays.copyOf(length, capacity);
        fingerprint = Arrays.copyOf(fingerprint, capacity);
        parent = Arrays.copyOf(parent, capacity);
    }

    private void rehash() {
        table = new int[table.length * 2];
        Arrays.fill(table, -1);
        int mask = table.length - 1;
        for (int id = 0; id < size; id++) {
            int slot = (int) mix(fingerprint[id]) & mask;
            while (table[slot] >= 0) {
                slot = (slot + 1) & mask;
            }
            table[slot] = id;
        }
    }

    private static long mix(long x) {
        x ^= x >>> 33;
        x *= 0xff51afd7ed558ccdL;
        x ^= x >>> 33;
        return x;
    }

    /** Approximate resident bytes: per-state arrays, index and stored states. */
    long footprint() {
        return location.length * (8L + 4 + 8 + 4) + table.length * 4L + storedBytes;
    }

    @Override public void close() throws IOException {
        for (var channel : channels) {
            channel.close();
        }
        channels.clear();
        chunks.clear();
    }
}
