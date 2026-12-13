"""Fetch and materialize pinned upstream TLA+ revisions for bounded replay."""

import argparse
from hashlib import sha256
from pathlib import Path
import re
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
MONGO_DIRECTORY = "src/mongo/db/repl/tla_plus/MongoReplReconfig"
MONGO_PARENT = "aa30f3747a32237e5dbb187c5bedd19108ad2f4e"
MONGO_CHILD = "6e182b5c907f2965516b852311c9be6da05932d8"
MONGO_DIGESTS = {
    MONGO_PARENT: "b54aa1ee04131161471ee94f6901c11395c6241a88902c2b2bc6bcf608ef9a47",
    MONGO_CHILD: "623837b57d1f67db7bd5c911bdff71a55e6961f324506898ae77360350f6de46",
}
MODEL_DIGEST = "3d424feaff29e69858355fc76702bb12665cfc7ad78f039df4e482e75da42255"


def pinned_file(cache, repo, revision, name, expected):
    destination = cache / revision / name
    if destination.exists():
        contents = destination.read_bytes()
    else:
        url = f"https://raw.githubusercontent.com/{repo}/{revision}/{name}"
        with urlopen(url, timeout=30) as response:
            contents = response.read()
    if sha256(contents).hexdigest() != expected:
        raise ValueError(f"Unexpected bytes for {repo}/{revision}/{name}")
    if not destination.exists():
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(contents)
    return contents.decode("utf-8")


def mongo_vote(output, cache, replicas=3, max_term=2, log_length=1, config_version=1, committed=1):
    """Use an explicit restriction to the finite subgraph and check ElectionSafety there."""
    inputs = []
    for revision in (MONGO_PARENT, MONGO_CHILD):
        source = pinned_file(cache, "mongodb/mongo", revision,
                             f"{MONGO_DIRECTORY}/MongoReplReconfig.tla", MONGO_DIGESTS[revision])
        model = pinned_file(cache, "mongodb/mongo", revision,
                            f"{MONGO_DIRECTORY}/MCMongoReplReconfig.tla", MODEL_DIGEST)
        # This upstream module does not call TLC's operators. Removing the import also
        # keeps it inside DeltaCheck's current module-level purity check.
        source, n = re.subn(r"(?m)^EXTENDS Integers, FiniteSets, Sequences, TLC$",
                            "EXTENDS Integers, FiniteSets, Sequences", source)
        if n != 1:
            raise ValueError("Unexpected MongoDB module imports")
        next_body = re.search(r"(?m)^Next ==\n((?:    \\/ \w+\n)+)", source)
        predicate = re.search(r"(?m)^CONSTANTS MaxTerm,[^\n]+\n\nStateConstraint ==[^\n]+\n"
                              r"(?: +/\\[^\n]+\n)+", model)
        if not next_body or not predicate:
            raise ValueError("Unexpected upstream action union or bound declaration")
        wrappers = []
        next_lines = []
        for action in re.findall(r"\\/ (\w+)", next_body[1]):
            bounded = f"Bounded{action}"
            wrappers.append(rf"{bounded} == {action} /\ StateConstraint'")
            next_lines.append(rf"    \/ {bounded}")
        epilogue = "\n".join([predicate[0].rstrip(), r"BoundedInit == Init /\ StateConstraint",
                              *wrappers, "BoundedNext ==", *next_lines, "", "====", ""])
        source = re.sub(r"(?m)^={4,}\s*$", lambda _: epilogue, source, count=1)
        if "BoundedNext ==" not in source:
            raise ValueError("Missing TLA+ module terminator")
        directory = output / revision
        directory.mkdir(parents=True, exist_ok=True)
        tla = directory / "MongoReplReconfig.tla"
        cfg = directory / "MongoReplReconfig.cfg"
        tla.write_text(source)
        server_set = ", ".join(f"n{i}" for i in range(1, replicas + 1))
        cfg.write_text(f"""INIT BoundedInit
NEXT BoundedNext
CONSTANTS
  Leader = Leader
  Follower = Follower
  Down = Down
  Server = {{{server_set}}}
  MaxTerm = {max_term}
  MaxLogLen = {log_length}
  MaxConfigVersion = {config_version}
  MaxCommittedEntries = {committed}
INVARIANT ElectionSafety
CHECK_DEADLOCK FALSE
""")
        inputs.append((tla, cfg))
    return inputs


# SERVER-45853, at the committed scale. Fetch just the required files rather
# than materializing a checkout of the full MongoDB repository.
RAFT_REVISIONS = (
    ("90738ed5ec26818b06d521f6ce6e5c37b2ce7697",
     "bab5791c15974e5a4913083bf16d4dd3441f4cf4c5415a2a5b55390fa37a79d1",
     "08e69aaae2d84c796b232e796bcfc52eb45d8a34f8a1b3b8fe0879936c4b7c18"),
    ("348880238de3229826053491b1163c88dc3a0575",
     "61f1e1e43afb1bf78a8f94514b9637f91c6070dea92e8253eea5f1b93d668d31",
     "d2b39b8518db72df39923f525b5ca8f8fefbb8f0e7f9d86ed7c64b4ea296147b"),
)


def mongo_raft(output, cache):
    """Match experiments/large.py's normalization for this invariant-only edit."""
    from benchmarks.mine_history import normalize

    inputs = []
    path = "src/mongo/db/repl/tla_plus/RaftMongo"
    for revision, spec_hash, config_hash in RAFT_REVISIONS:
        module = pinned_file(cache, "mongodb/mongo", revision, f"{path}/MCRaftMongo.tla",
                             "6626c34d73c49c0aa3aedbbf833d082e5740b67cf2e7632dce96245fcb2e6733")
        spec = pinned_file(cache, "mongodb/mongo", revision, f"{path}/RaftMongo.tla", spec_hash)
        config = pinned_file(cache, "mongodb/mongo", revision, f"{path}/MCRaftMongo.cfg", config_hash)
        normalized, reason = normalize(module, config, [spec])
        if not normalized:
            raise ValueError(reason)
        directory = output / revision
        directory.mkdir(parents=True, exist_ok=True)
        tla = directory / "MCRaftMongo.tla"
        cfg = directory / "MCRaftMongo.cfg"
        (directory / "RaftMongo.tla").write_text(spec)
        tla.write_text(normalized[0])
        cfg.write_text(normalized[1])
        inputs.append((tla, cfg))
    return inputs


FLASH_REVISIONS = (
    ("65b18dc1bc3db9cb386b4ad343be15277e82f1a1", "b3b0f2de66ff030b54b2ba650e548d09c642ad86087ad5b89fdd4767ecd5ec71"),
    ("82b75aeeeb8ad2f0d57559efada99f7a5b451b94", "047babc25b795ad376e2e41e0f4b5e20c17c669a0fef635922d9a1255b5c280d"),
)


def flash(output, cache, nodes=1, data_values=1):
    """Use the upstream finite safety model with stutter-free Init/Next selectors."""
    inputs = []
    node_set = ", ".join(f"n{i}" for i in range(1, nodes + 1))
    data_set = ", ".join(f"d{i}" for i in range(1, data_values + 1))
    for revision, digest in FLASH_REVISIONS:
        source = pinned_file(cache, "tlaplus/Examples", revision,
                             "specifications/FlashProtocol/FlashWithMutex.tla", digest)
        directory = output / revision
        directory.mkdir(parents=True, exist_ok=True)
        tla = directory / "FlashWithMutex.tla"
        cfg = directory / "FlashWithMutex.cfg"
        tla.write_text(source)
        cfg.write_text(f"""INIT Init
NEXT Next
CONSTANTS
  NODE = {{{node_set}}}
  DATA = {{{data_set}}}
  Other = Other
  Undefined = Undefined
INVARIANT TypeOK
INVARIANT CacheStateProp
INVARIANT CacheDataProp
INVARIANT MemDataProp
CHECK_DEADLOCK FALSE
""")
        inputs.append((tla, cfg))
    return inputs


TIDB_REVISIONS = (
    ("f932541426bedd48842dbb0c7994344e65bc6760", "53964dc8f42e9026e4ac17fea7978fbc10eef29c7a8302b6a7c770601ae06dfd"),
    ("2b6cbec94db0ba62ad6e563184f41fdf164f6ad6", "0ce1f12dc9c7e450128e2e2eb2b3e4dc36f35f4255aff7b8a9c1be64c50d5afb"),
    ("8651a527709ce41feb97ab71519a9007e5b405a4", "c7cfcb7e2fe91070f1277ec3509b2c9ab86cd8001018199483d550c2ed84b866"),
)


def tidb(output, cache, max_timestamp=3, clients=2, keys=1):
    """Bound two historical TiDB protocol edits with a shared timestamp horizon."""
    inputs = []
    client_set = ", ".join(map(str, range(1, clients + 1)))
    key_set = ", ".join(map(str, range(1, keys + 1)))
    for revision, digest in TIDB_REVISIONS:
        source = pinned_file(cache, "pingcap/tla-plus", revision,
                             "PessimisticTransaction/PessimisticTransaction.tla", digest)
        # Earlier versions import TLC without using its operators. The last
        # revision uses Assert, so keep the import and allow native fallback.
        if revision != TIDB_REVISIONS[-1][0]:
            source = source.replace("EXTENDS Integers, TLC", "EXTENDS Integers", 1)
        match = re.search(r"(?m)^Next == *\n((?: +\\/ [^\n]+\n){3})", source)
        if not match:
            raise ValueError("Unexpected TiDB next-action union")
        alternatives = re.findall(r"(?m)^ +\\/ ([^\n]+)$", match[1])
        names = ("HistoricalServer", "HistoricalClient", "HistoricalRead")
        wrappers = [f"{name} == {expr}" for name, expr in zip(names, alternatives, strict=True)]
        bounded = [rf"Bounded{name} == {name} /\ TimestampBounded'" for name in names]
        epilogue = "\n".join(["CONSTANT MaxTimestamp", "TimestampBounded == next_ts <= MaxTimestamp",
                               r"BoundedInit == Init /\ TimestampBounded", *wrappers, *bounded,
                               r"BoundedNext == " + r" \/ ".join("Bounded" + name for name in names),
                               "", "====", ""])
        source, n = re.subn(r"(?m)^={4,}[ \t]*$", lambda _: epilogue, source, count=1)
        if n != 1:
            raise ValueError("Missing TiDB module terminator")
        directory = output / revision
        directory.mkdir(parents=True, exist_ok=True)
        tla = directory / "PessimisticTransaction.tla"
        cfg = directory / "PessimisticTransaction.cfg"
        tla.write_text(source)
        cfg.write_text(f"""INIT BoundedInit
NEXT BoundedNext
CONSTANTS
  CLIENT = {{{client_set}}}
  KEY = {{{key_set}}}
  MaxTimestamp = {max_timestamp}
INVARIANT TypeInvariant
CHECK_DEADLOCK FALSE
""")
        inputs.append((tla, cfg))
    return inputs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--cache", type=Path, default=ROOT / ".deps" / "historical")
    parser.add_argument("--model", choices=("mongo", "flash", "tidb"), default="mongo")
    parser.add_argument("--replicas", type=int, default=3)
    parser.add_argument("--max-term", type=int, default=2)
    args = parser.parse_args()
    output = args.output or ROOT / ".work" / "historical" / args.model
    if args.model == "mongo":
        revisions = mongo_vote(output, args.cache, args.replicas, args.max_term)
    else:
        revisions = {"flash": flash, "tidb": tidb}[args.model](output, args.cache)
    for module, config in revisions:
        print(module, config)
