package deltacheck;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.net.URISyntaxException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.List;
import java.util.stream.Stream;

/**
 * Identity of the code that produced a persisted table: the TLC distribution and DeltaCheck's own
 * compiled classes. A table written by any other build is never used, even if its certificate
 * matches, because a change to the checker can change what a table means.
 */
final class Toolchain {
    private Toolchain() {}

    static String identity() {
        try {
            var digest = MessageDigest.getInstance("SHA-256");
            for (Path source : List.of(location(tlc2.TLC.class), location(Toolchain.class))) {
                if (Files.isDirectory(source)) {
                    try (Stream<Path> files = Files.walk(source.resolve("deltacheck"))) {
                        for (Path file : files.filter(p -> p.toString().endsWith(".class")).sorted().toList()) {
                            digest.update(file.getFileName().toString().getBytes());
                            digest.update(Files.readAllBytes(file));
                        }
                    }
                } else {
                    digest.update(Files.readAllBytes(source));
                }
            }
            return "sha256:" + HexFormat.of().formatHex(digest.digest());
        } catch (IOException ex) {
            throw new UncheckedIOException(ex);
        } catch (NoSuchAlgorithmException | URISyntaxException ex) {
            throw new IllegalStateException(ex);
        }
    }

    private static Path location(Class<?> type) throws URISyntaxException {
        return Path.of(type.getProtectionDomain().getCodeSource().getLocation().toURI());
    }
}
