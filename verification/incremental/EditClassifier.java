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
    /** Certificate signatures of all earlier revisions, to recognize reverts. */
    private final List<List<Object>> history = new java.util.ArrayList<>();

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
        List<Object> signature = new java.util.ArrayList<>();
        for (Group group : groups) {
            signature.add(group.rowVersion());
        }
        signature.add(init);
        signature.add(constraints);
        int revertOf = -1;
        for (int earlier = 0; earlier + 1 < history.size(); earlier++) {
            if (history.get(earlier).equals(signature) && !history.get(history.size() - 1).equals(signature)) {
                revertOf = earlier;
            }
        }
        history.add(signature);
        String result = String.format(Locale.ROOT,
            "{\"revision\":%d,\"groups\":%d,\"same\":%d,\"renamed\":%d,\"added\":%d,\"removed\":%d,"
            + "\"guard_only\":%d,\"restriction\":%d,\"changed\":%d,\"uncertified\":%d,"
            + "\"init_changed\":%b,\"invariants_changed\":%b,\"constraints_changed\":%b,\"revert_of\":%d}",
            revision, groups.size(), same, renamed, added, removed, guardOnly, restriction, changed, uncertified,
            previous != null && (init == null || !init.equals(previousInit)),
            previous != null && (invariants == null || !invariants.equals(previousInvariants)),
            previous != null && (constraints == null || !constraints.equals(previousConstraints)), revertOf);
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
