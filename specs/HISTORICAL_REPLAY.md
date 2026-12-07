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
