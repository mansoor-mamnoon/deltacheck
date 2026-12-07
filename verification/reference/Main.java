package deltacheck;

import java.io.BufferedWriter;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Base64;
import java.util.HashMap;

import tlc2.util.FP64;

import static deltacheck.Model.State;

public final class Main {
    private Main() {}

    public static void main(String[] args) throws IOException {
        if (args.length != 3) {
            throw new IllegalArgumentException("Usage: module.tla model.cfg graph.tsv");
        }
        FP64.Init();
        var model = new Model(Path.of(args[0]), Path.of(args[1]));
        var actions = model.tool.getActions();
        var result = Explore.verify(model, (state, bound) -> {
            var targets = new ArrayList<State>();
            for (var action : actions) {
                targets.addAll(model.successors(action, bound));
            }
            return targets;
        }, true);
        if (result.violations() > 0 && !Explore.validTrace(model, result.counterexample())) {
            throw new IllegalStateException("Invalid counterexample");
        }
        writeGraph(Path.of(args[2]), model, result);
        System.out.printf("DC_RESULT {\"states\":%d,\"violations\":%d,\"trace_length\":%d}%n",
            result.parents().size(), result.violations(), result.counterexample().size());
    }

    static void writeGraph(Path graph, Model model, Explore.Result result) throws IOException {
        var names = new HashMap<State, Integer>();
        var base64 = Base64.getEncoder();
        try (BufferedWriter writer = Files.newBufferedWriter(graph)) {
            for (State state : result.parents().keySet()) {
                int id = names.size();
                names.put(state, id);
                String label = base64.encodeToString(model.label(state).getBytes(StandardCharsets.UTF_8));
                writer.write("s\t" + id + "\t" + label + "\n");
            }
            for (var entry : result.edges().entrySet()) {
                for (State target : entry.getValue()) {
                    writer.write("e\t" + names.get(entry.getKey()) + "\t" + names.get(target) + "\n");
                }
            }
            for (State state : result.counterexample()) {
                writer.write("c\t" + names.get(state) + "\n");
            }
        }
    }
}
