package deltacheck;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import tlc2.tool.TLCState;

import static deltacheck.Model.State;

final class Explore {
    private static final int STATE_LIMIT = Integer.getInteger("deltacheck.stateLimit", 250_000);

    static void checkStateBudget(int size) {
        if (size >= STATE_LIMIT) {
            throw new IllegalStateException("Reached state budget of " + STATE_LIMIT);
        }
    }

    interface Successors {
        List<State> get(State state, TLCState bound);
    }

    record Result(Map<State, State> parents, Map<State, Set<State>> edges,
                  List<State> counterexample, int violations) {}

    static Result verify(Model model, Successors next, boolean captureEdges) {
        return verify(model, next, captureEdges, admitted(model, model.initial(), Map.of(), new java.util.HashSet<>()));
    }

    static Result verify(Model model, Successors next, boolean captureEdges, List<State> roots) {
        var queue = new ArrayDeque<State>();
        var parents = new LinkedHashMap<State, State>();
        var edges = new LinkedHashMap<State, Set<State>>();
        var rejected = new java.util.HashSet<State>();
        for (State initial : roots) {
            if (!parents.containsKey(initial)) {
                checkStateBudget(parents.size());
                parents.put(initial, null);
                queue.add(initial);
            }
        }
        State bad = null;
        int violations = 0;
        while (!queue.isEmpty()) {
            State state = queue.remove();
            TLCState bound = model.bind(state);
            long checked = Profile.now();
            boolean safe = model.safe(bound);
            if (Profile.ON) {
                Profile.invariant += System.nanoTime() - checked;
            }
            if (!safe) {
                violations++;
                if (bad == null) {
                    bad = state;
                }
            }
            Set<State> row = captureEdges ? new LinkedHashSet<>() : null;
            for (State target : next.get(state, bound)) {
                if (!parents.containsKey(target)) {
                    if (model.constrained && (rejected.contains(target) || !model.admit(target))) {
                        rejected.add(target);
                        continue;
                    }
                    checkStateBudget(parents.size());
                    parents.put(target, state);
                    queue.add(target);
                }
                if (captureEdges) {
                    row.add(target);
                }
            }
            if (captureEdges) {
                edges.put(state, row);
            }
        }
        return new Result(parents, edges, trace(parents, bad), violations);
    }

    /** Drop targets outside the configured state constraints, testing each new state once. */
    static List<State> admitted(Model model, List<State> targets, Map<State, State> parents, Set<State> rejected) {
        if (!model.constrained || targets.isEmpty()) {
            return targets;
        }
        var result = new ArrayList<State>(targets.size());
        for (State target : targets) {
            if (parents.containsKey(target)) {
                result.add(target);
            } else if (!rejected.contains(target)) {
                if (model.admit(target)) {
                    result.add(target);
                } else {
                    rejected.add(target);
                }
            }
        }
        return result;
    }

    static List<State> trace(Map<State, State> parents, State bad) {
        var trace = new ArrayList<State>();
        for (State at = bad; at != null; at = parents.get(at)) {
            trace.add(at);
        }
        Collections.reverse(trace);
        return trace;
    }

    static boolean validTrace(Model model, List<State> trace) {
        if (trace.isEmpty() || !model.initial().contains(trace.getFirst()) || !model.admit(trace.getFirst())
                || model.safe(model.bind(trace.getLast()))) {
            return false;
        }
        for (int i = 1; i < trace.size(); i++) {
            if (!model.admit(trace.get(i))) {
                return false;
            }
            var current = model.bind(trace.get(i - 1));
            boolean adjacent = false;
            for (var action : model.tool.getActions()) {
                if (model.successors(action, current).contains(trace.get(i))) {
                    adjacent = true;
                    break;
                }
            }
            if (!adjacent) {
                return false;
            }
        }
        return true;
    }
}
