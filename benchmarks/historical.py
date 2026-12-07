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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / ".work" / "historical" / "mongo-vote")
    parser.add_argument("--cache", type=Path, default=ROOT / ".deps" / "historical")
    parser.add_argument("--model", choices=("mongo", "flash"), default="mongo")
    parser.add_argument("--replicas", type=int, default=3)
    parser.add_argument("--max-term", type=int, default=2)
    args = parser.parse_args()
    revisions = (mongo_vote(args.output, args.cache, args.replicas, args.max_term)
                 if args.model == "mongo" else flash(args.output, args.cache))
    for module, config in revisions:
        print(module, config)
