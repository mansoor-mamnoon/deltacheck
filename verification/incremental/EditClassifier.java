package deltacheck;

import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;

import static deltacheck.Certificates.Group;
import static deltacheck.Certificates.Version;

/**
 * Classifies each revision against its predecessor by comparing certificates, for the
 * edit-type breakdown of the evaluation. Classification is diagnostic only: it never affects
 * what is reused.
 */
final class EditClassifier {
    private Map<String, Group> previous;
    private List<Version> previousInit;
    private List<Version> previousInvariants;
    private List<Version> previousConstraints;

    String classify(int revision, List<Group> groups, Certificates certificates) {
        var init = certificates.init();
        var invariants = certificates.invariants();
        var constraints = certificates.constraints();
        int same = 0, renamed = 0, added = 0, guardOnly = 0, restriction = 0, changed = 0, uncertified = 0;
        var matchedPrevious = new HashSet<String>();
        if (previous != null) {
            for (Group group : groups) {
                Group before = previous.get(group.name());
                if (group.version() == null) {
                    uncertified++;
                    if (before != null) {
                        matchedPrevious.add(group.name());
                    }
                } else if (before == null || before.version() == null) {
                    String twin = previous.values().stream()
                        .filter(p -> p.rowVersion() != null && p.rowVersion().equals(group.rowVersion()))
                        .map(Group::name).findFirst().orElse(null);
                    if (twin != null) {
                        renamed++;
                        matchedPrevious.add(twin);
                    } else {
                        added++;
                    }
                    if (before != null) {
                        matchedPrevious.add(group.name());
                    }
                } else {
                    matchedPrevious.add(group.name());
                    if (Objects.equals(before.rowVersion(), group.rowVersion())) {
                        same++;
                    } else if (Objects.equals(before.rowVersion().action(), group.rowVersion().action())) {
                        restriction++;
                    } else if (before.witnesses() != null && group.witnesses() != null
                            && Objects.equals(before.version(), group.version())) {
                        guardOnly++;
                    } else {
                        changed++;
                    }
                }
            }
        }
        int removed = previous == null ? 0 : (int) previous.keySet().stream()
            .filter(name -> !matchedPrevious.contains(name)).count();
        String result = String.format(Locale.ROOT,
            "{\"revision\":%d,\"groups\":%d,\"same\":%d,\"renamed\":%d,\"added\":%d,\"removed\":%d,"
            + "\"guard_only\":%d,\"restriction\":%d,\"changed\":%d,\"uncertified\":%d,"
            + "\"init_changed\":%b,\"invariants_changed\":%b,\"constraints_changed\":%b}",
            revision, groups.size(), same, renamed, added, removed, guardOnly, restriction, changed, uncertified,
            previous != null && (init == null || !init.equals(previousInit)),
            previous != null && (invariants == null || !invariants.equals(previousInvariants)),
            previous != null && (constraints == null || !constraints.equals(previousConstraints)));
        previous = new HashMap<>();
        for (Group group : groups) {
            previous.put(group.name(), group);
        }
        previousInit = init;
        previousInvariants = invariants;
        previousConstraints = constraints;
        return result;
    }
}
