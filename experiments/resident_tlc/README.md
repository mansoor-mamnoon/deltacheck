# Resident TLC: not a sound baseline

`ResidentTLC.java` runs stock TLC 1.8.0 on successive revisions inside one JVM, which is what a
"resident TLC" baseline would need. It is not sound. On the reduced MongoDB SERVER-47430 pair,
the second in-process run reports the parent's 39,952 distinct states for the child revision.
The child's correct count, from a fresh TLC process and from DeltaCheck, is 34,024. TLC keeps
parsed modules and evaluator state in static fields across runs.

    javac -cp .deps/tla2tools.jar -d .work/resident experiments/resident_tlc/ResidentTLC.java
    java -cp .work/resident:.deps/tla2tools.jar deltacheck.ResidentTLC \
        <parent>/MongoReplReconfig.tla <parent>/MongoReplReconfig.cfg \
        <child>/MongoReplReconfig.tla <child>/MongoReplReconfig.cfg

The paper therefore compares with stock TLC run once per revision, and states that this
baseline pays JVM start-up on every revision.
