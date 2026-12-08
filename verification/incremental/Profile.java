package deltacheck;

import java.lang.management.GarbageCollectorMXBean;
import java.lang.management.ManagementFactory;
import java.util.Locale;

/**
 * Opt-in time accounting (-Ddeltacheck.profile=true). Each counter is the wall time spent in one
 * kind of work during the current revision; "group" covers all successor generation, so the
 * part of it not attributed to effects, guards, lookups or restrictions is witness enumeration
 * and plan bookkeeping.
 */
final class Profile {
    static final boolean ON = Boolean.getBoolean("deltacheck.profile");
    static long group, effect, guard, lookup, restrict, invariant, store;
    private static long gcAtStart = gc();

    private Profile() {}

    static long now() {
        return ON ? System.nanoTime() : 0L;
    }

    private static long gc() {
        long total = 0;
        for (GarbageCollectorMXBean bean : ManagementFactory.getGarbageCollectorMXBeans()) {
            total += Math.max(0, bean.getCollectionTime());
        }
        return total;
    }

    static String report() {
        long gcNow = gc();
        String line = String.format(Locale.ROOT,
            "DC_PROFILE {\"group_ms\":%.3f,\"effect_ms\":%.3f,\"guard_ms\":%.3f,\"lookup_ms\":%.3f,"
            + "\"restrict_ms\":%.3f,\"witness_other_ms\":%.3f,\"invariant_ms\":%.3f,\"store_ms\":%.3f,\"gc_ms\":%d}",
            group / 1e6, effect / 1e6, guard / 1e6, lookup / 1e6, restrict / 1e6,
            (group - effect - guard - lookup - restrict) / 1e6, invariant / 1e6, store / 1e6, gcNow - gcAtStart);
        group = effect = guard = lookup = restrict = invariant = store = 0;
        gcAtStart = gcNow;
        return line;
    }
}
