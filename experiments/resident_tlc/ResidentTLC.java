package deltacheck;

import java.nio.file.Path;

/** Runs stock TLC on several revisions in one JVM, to measure TLC without per-run start-up. */
public final class ResidentTLC {
    public static void main(String[] args) throws Exception {
        for (int i = 0; i < args.length; i += 2) {
            Path module = Path.of(args[i]).toAbsolutePath();
            Path config = Path.of(args[i + 1]).toAbsolutePath();
            long started = System.nanoTime();
            System.setProperty("user.dir", module.getParent().toString());
            var tlc = new tlc2.TLC();
            boolean ok = tlc.handleParameters(new String[] {"-workers", "1", "-continue", "-noGenerateSpecTE",
                "-config", config.toString(), "-metadir", module.getParent().resolve("states-resident").toString(),
                module.toString()});
            int code = ok ? tlc.process() : -1;
            System.out.printf("RESIDENT_TLC {\"revision\":%d,\"exit\":%d,\"ms\":%.1f}%n", i / 2, code,
                (System.nanoTime() - started) / 1e6);
        }
        System.exit(0);
    }
}
