package deltacheck;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.attribute.FileTime;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.zip.CRC32;

import tlc2.value.ValueInputStream;
import tlc2.value.ValueOutputStream;
import tlc2.value.impl.Value;

import static deltacheck.Model.State;

/**
 * Memo tables persisted across independent JVM processes.
 *
 * <p>A table is filed under the SHA-256 of its full key (certificate, projection and residual
 * slots). A file is used only if its magic, format version, TLC distribution digest and the
 * complete key string all match exactly and its CRC32 is intact; anything else is discarded,
 * so a stale or corrupt file can cost a miss but never a wrong row. Files are written to a
 * temporary name and renamed atomically, and the directory is kept within a byte budget by
 * evicting least recently used files.
 */
final class PersistentTables {
    private static final String MAGIC = "DELTACHECK-MEMO";
    private static final int FORMAT = 1;
    private final Path directory;
    private final String toolchain;
    private final long budget;
    long loaded;
    long rejected;
    long written;
    long bytesRead;
    long bytesWritten;
    long nanos;

    PersistentTables(Path directory, String toolchain, long budget) throws IOException {
        this.directory = Files.createDirectories(directory);
        this.toolchain = toolchain;
        this.budget = budget;
    }

    private static String sha256(String text) {
        try {
            return HexFormat.of().formatHex(
                MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException(ex);
        }
    }

    private Path file(String key) {
        return directory.resolve(sha256(key) + ".memo");
    }

    /** The persisted entries for {@code key}, or null if absent, stale or corrupt. */
    Map<Object, List<State>> load(String key, int slots, int residual) {
        long started = System.nanoTime();
        Path path = file(key);
        try {
            if (!Files.exists(path)) {
                return null;
            }
            byte[] all = Files.readAllBytes(path);
            bytesRead += all.length;
            if (all.length < 8) {
                return reject(path);
            }
            var crc = new CRC32();
            crc.update(all, 0, all.length - 8);
            long stored = new DataInputStream(new ByteArrayInputStream(all, all.length - 8, 8)).readLong();
            if (crc.getValue() != stored) {
                return reject(path);
            }
            var in = new DataInputStream(new ByteArrayInputStream(all, 0, all.length - 8));
            if (!MAGIC.equals(in.readUTF()) || in.readInt() != FORMAT || !toolchain.equals(in.readUTF())
                    || !key.equals(readLong(in))) {
                return reject(path);
            }
            var values = new ValueInputStream(in);
            int count = values.readInt();
            var entries = new HashMap<Object, List<State>>(Math.max(16, count * 2));
            for (int e = 0; e < count; e++) {
                Object entryKey;
                int kind = values.readByte();
                State input = readState(values, values.readInt());
                if (kind == 1) {
                    int witnesses = values.readInt();
                    var witness = new ArrayList<Value>(witnesses);
                    for (int w = 0; w < witnesses; w++) {
                        witness.add((Value) values.readExternal());
                    }
                    entryKey = new Reuse.WitnessKey(input, witness);
                } else {
                    entryKey = input;
                }
                int targets = values.readInt();
                var list = new ArrayList<State>(targets);
                for (int t = 0; t < targets; t++) {
                    list.add(readState(values, values.readInt()));
                }
                entries.put(entryKey, List.copyOf(list));
            }
            Files.setLastModifiedTime(path, FileTime.fromMillis(System.currentTimeMillis()));
            loaded++;
            return entries;
        } catch (IOException | RuntimeException ex) {
            return reject(path);
        } finally {
            nanos += System.nanoTime() - started;
        }
    }

    private Map<Object, List<State>> reject(Path path) {
        rejected++;
        try {
            Files.deleteIfExists(path);
        } catch (IOException ignored) {
            // A file that cannot be deleted is still never used.
        }
        return null;
    }

    // Values are read by name (readExternal): TLC's plain read() restores each interned string
    // with the writing JVM's intern index, which differs whenever another revision interns
    // identifiers in a different order, and record fields are selected by that index.
    private static State readState(ValueInputStream values, int slots) throws IOException {
        var array = new Value[slots];
        for (int i = 0; i < slots; i++) {
            array[i] = (Value) values.readExternal();
        }
        return new State(array);
    }

    private static String readLong(DataInputStream in) throws IOException {
        byte[] bytes = new byte[in.readInt()];
        in.readFully(bytes);
        return new String(bytes, StandardCharsets.UTF_8);
    }

    /** Write {@code entries} for {@code key} atomically, then enforce the byte budget. */
    void save(String key, Map<Object, List<State>> entries) {
        long started = System.nanoTime();
        Path path = file(key);
        try {
            var buffer = new ByteArrayOutputStream(1 << 16);
            var out = new DataOutputStream(buffer);
            out.writeUTF(MAGIC);
            out.writeInt(FORMAT);
            out.writeUTF(toolchain);
            byte[] keyBytes = key.getBytes(StandardCharsets.UTF_8);
            out.writeInt(keyBytes.length);
            out.write(keyBytes);
            out.flush();
            var values = new ValueOutputStream(out, false);
            values.writeInt(entries.size());
            for (var entry : entries.entrySet()) {
                State input;
                if (entry.getKey() instanceof Reuse.WitnessKey witness) {
                    values.writeByte((byte) 1);
                    input = witness.input();
                    values.writeInt(input.values.length);
                    writeState(values, input);
                    values.writeInt(witness.witness().size());
                    for (Value value : witness.witness()) {
                        value.write(values);
                    }
                } else {
                    values.writeByte((byte) 0);
                    input = (State) entry.getKey();
                    values.writeInt(input.values.length);
                    writeState(values, input);
                }
                values.writeInt(entry.getValue().size());
                for (State target : entry.getValue()) {
                    values.writeInt(target.values.length);
                    writeState(values, target);
                }
            }
            values.close();
            byte[] content = buffer.toByteArray();
            var crc = new CRC32();
            crc.update(content);
            var tail = new ByteArrayOutputStream(8);
            new DataOutputStream(tail).writeLong(crc.getValue());
            Path temporary = Files.createTempFile(directory, "write-", ".tmp");
            try {
                Files.write(temporary, content);
                Files.write(temporary, tail.toByteArray(), java.nio.file.StandardOpenOption.APPEND);
                try {
                    Files.move(temporary, path, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
                } catch (AtomicMoveNotSupportedException ex) {
                    Files.move(temporary, path, StandardCopyOption.REPLACE_EXISTING);
                }
            } finally {
                Files.deleteIfExists(temporary);
            }
            written++;
            bytesWritten += content.length + 8;
            evict();
        } catch (IOException ex) {
            // Persistence is an optimization: a failed write leaves the previous file or none.
        } finally {
            nanos += System.nanoTime() - started;
        }
    }

    private static void writeState(ValueOutputStream values, State state) throws IOException {
        for (Value value : state.values) {
            value.write(values);
        }
    }

    private void evict() throws IOException {
        if (budget <= 0) {
            return;
        }
        List<Path> files;
        try (var stream = Files.list(directory)) {
            files = new ArrayList<>(stream.filter(p -> p.toString().endsWith(".memo")).toList());
        }
        long total = 0;
        for (Path f : files) {
            total += Files.size(f);
        }
        files.sort(Comparator.comparing(f -> {
            try {
                return Files.getLastModifiedTime(f);
            } catch (IOException ex) {
                return FileTime.fromMillis(0);
            }
        }));
        for (Path f : files) {
            if (total <= budget) {
                break;
            }
            total -= Files.size(f);
            Files.deleteIfExists(f);
        }
    }
}
