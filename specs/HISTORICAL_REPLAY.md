# Historical MongoDB election replay

MongoDB [SERVER-47430](https://github.com/mongodb/mongo/commit/6e182b5c907f2965516b852311c9be6da05932d8)
changes the vote guard from accepting a candidate with a newer configuration to requiring
an exact configuration term and version match. The replay uses the commit and its
actual first parent and leaves the guard, actions, and election invariant in each revision
intact. Louis Amayene's [prior TLC pilot](https://discuss.tlapl.us/msg06840.html)
identified this edit and reports an independent refinement check and cost observations.

The materializer fetches exact upstream bytes, checks their SHA-256 values, and produces
standalone modules under the local work directory. Its finite experiment uses three
replicas, two nonzero election terms, and at most one log entry, one configuration
version change per node, and one recorded commit pair. A state restriction on both roots
and targets defines the induced finite graph. The copied bound predicate is from the
upstream companion module. The wrapper uses INIT/NEXT, disables deadlock reporting,
keeps ElectionSafety, and omits upstream symmetry and temporal checking. Its semantics
are that of the explicitly bounded graph. Stock TLC checks it independently through
the same generated module. The run does not reproduce the larger upstream configuration
or check its temporal property. The unused TLC import is removed to admit the module
under the existing certificate's purity rule.

Run from the project root:

    ./scripts/build.sh
    python3 experiments/replay_history.py --repeat 7

This checks every mode against stock TLC and then separately times the fresh-projection
comparison and related ablations with graph export disabled. The checked corpus from the
earlier technical report remains reproducible through its original command.

## Independent FLASH cache-coherence edit

The [TLA+ Examples change](https://github.com/tlaplus/Examples/commit/82b75aeeeb8ad2f0d57559efada99f7a5b451b94)
changes the home-node cache update in a concrete protocol action. Its first parent
is fetched and hash-checked alongside the child. Both upstream action bodies are
kept byte-for-byte. The replay explicitly selects Init and Next, disables deadlock
reporting and uses the upstream one-node, one-data-value safety configuration.
Both graphs agree on 414 reachable states and 1,230 edges. The upstream record also
explains that its proof-level divergence is unobservable under the checked model.
This pair is a real source semantic change with no reachable-graph change under the
selected configuration and is reported accordingly.

    python3 experiments/replay_history.py --model flash --repeat 7

## TiDB pessimistic transaction series

The TiDB replay begins at the first parent of
[the response-loss edit](https://github.com/pingcap/tla-plus/commit/2b6cbec94db0ba62ad6e563184f41fdf164f6ad6)
and follows it with [the DoLockKey revision](https://github.com/pingcap/tla-plus/commit/8651a527709ce41feb97ab71519a9007e5b405a4).
The three original sources are hash-pinned. The replay preserves each action and uses
the common TypeInvariant with two clients, one key, and a timestamp horizon of three.
The first configuration attempted two keys and a horizon of four and exceeded the
checker budget of 250,000 reached states. The reduced configuration changes the
finite verification experiment, not the upstream revisions. The latest revision
uses TLC's Assert and therefore exercises native-action fallback. The two earlier
sources import TLC without calling its operators, so the generated standalone form
omits that unused import.

    python3 experiments/replay_history.py --model tidb --validate-only

Resumed timing cohorts bind the compiled checker, TLC JAR, input bytes, mode flags and
randomization seed. Use a new work directory for a changed cohort, for example:

    python3 experiments/replay_history.py --model mongo --work .work/historical/mongo-latest
