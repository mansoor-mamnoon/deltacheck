"""Generate reviewed finite safety configurations and revision sequences."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
SPECS = ROOT / "specs"
FAMILIES = {"twophase": ("TwoPhase", (4, 5)),
            "ring": ("ChangRoberts", (4, 5)),
            "ab": ("AlternatingBit", (3, 4))}


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Expected exactly one occurrence of {old!r}")
    return text.replace(old, new)


def append_definitions(text, definitions):
    marker = re.search(r"^={4,}", text, re.M).start()
    return text[:marker] + definitions + "\n" + text[marker:]


def twophase(source, scale):
    # Remove the unused refinement instance and theorem. Split quantified actions into named groups.
    source = source[:source.index("TC == INSTANCE")] + "\n====\n"
    managers = r"TMRcvPrepared RMPrepare RMChooseToAbort RMRcvCommitMsg RMRcvAbortMsg".split()
    wrappers = "\n".join(f"{name}Any == \\E rm \\in RM : {name}(rm)" for name in managers)
    new_next = " \\/ ".join(["TMCommit", "TMAbort", *(name + "Any" for name in managers)])
    agreement = (r'Agreement == ~(\E r1, r2 \in RM : '
                 r'rmState[r1] = "committed" /\ rmState[r2] = "aborted")')
    source = re.sub(r"^TPNext ==\n[^-]+(?=^-{4,})",
                    lambda _: f"{wrappers}\nTPNext == {new_next}\n", source, count=1, flags=re.M)
    source = append_definitions(source, agreement)
    cfg = (f"CONSTANT RM = {{{', '.join(map(str, range(1, scale + 1)))}}}\n"
           "INIT TPInit\nNEXT TPNext\nINVARIANT TPTypeOK\nINVARIANT Agreement\nCHECK_DEADLOCK FALSE\n")
    no_abort = source.replace(" \\/ TMAbort ", " ", 1)
    early_commit = replace_once(source, r"/\ tmPrepared = RM", r"/\ tmPrepared # {}")
    crash = replace_once(source, r'/\ rmState[rm] = "working"' + "\n  /\\ rmState' = [rmState EXCEPT ![rm] = \"aborted\"]",
                         r'/\ rmState[rm] \in {"working", "prepared"}' + "\n  /\\ rmState' = [rmState EXCEPT ![rm] = \"aborted\"]")
    return cfg, [("base", source), ("disable-tm-abort", no_abort),
                 ("early-commit", early_commit), ("prepared-rm-abort", crash), ("restore", source)]


def ring(source, scale):
    split = (r"Start == \E self \in Node : n0(self)" + "\n"
             r"Receive == \E self \in Node : n1(self)" + "\n"
             r"Next == Start \/ Receive \/ Terminating")
    source, n = re.subn(r"^Next == .*\n +\\/ Terminating", lambda _: split, source, count=1, flags=re.M)
    if n != 1:
        raise ValueError("Ring Next")
    order = ", ".join(map(str, range(scale, 0, -1)))
    source = replace_once(source, "CONSTANTS N, Id", f"CONSTANT N\nId == <<{order}>>")
    cfg = (f"CONSTANT N = {scale}\n"
           "INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT Correctness\nCHECK_DEADLOCK FALSE\n")
    single_initiator = replace_once(source, r"        /\ initiator \in [Node -> BOOLEAN]",
                                    r"        /\ initiator = [n \in Node |-> n = N]")
    comparator = replace_once(source, "ELSE /\\ IF id < Id[self]", "ELSE /\\ IF id > Id[self]")
    reverse_ring = replace_once(source, "IF n=N THEN 1 ELSE n+1", "IF n=1 THEN N ELSE n-1")
    return cfg, [("base", source), ("single-initiator", single_initiator),
                 ("reversed-priority", comparator), ("reversed-ring", reverse_ring), ("restore", source)]


def ab(source, scale):
    source = replace_once(source, "CONSTANTS Data", "CONSTANTS Data, QBound")
    source = replace_once(source, "SndNewValue(d) == \n  /\\ sAck = sBit",
                          "SndNewValue(d) ==\n  /\\ Len(msgQ) < QBound\n  /\\ sAck = sBit")
    source = replace_once(source, "ReSndMsg == \n  /\\ sAck # sBit",
                          "ReSndMsg ==\n  /\\ Len(msgQ) < QBound\n  /\\ sAck # sBit")
    source = replace_once(source, "SndAck == /\\ ackQ' = Append(ackQ, rBit)",
                          "SndAck == /\\ Len(ackQ) < QBound\n          /\\ ackQ' = Append(ackQ, rBit)")
    source = replace_once(source, r"ABNext == \/  \E d \in Data : SndNewValue(d)",
                          r"SendAny == \E d \in Data : SndNewValue(d)" + "\n" + r"ABNext == \/  SendAny")
    cfg = (f"CONSTANT Data = {{0, 1}}\nCONSTANT QBound = {scale}\n"
           "INIT ABInit\nNEXT ABNext\nINVARIANT ABTypeInv\nCHECK_DEADLOCK FALSE\n")
    reliable = replace_once(source, r"\/  LoseMsg \/ LoseAck", r"\/  LoseAck")
    latest_ack = replace_once(source, "Head(ackQ)", "ackQ[Len(ackQ)]")
    ack_threshold = replace_once(source, "Len(ackQ) < QBound", "Len(ackQ) < QBound - 1")
    return cfg, [("base", source), ("no-data-loss", reliable),
                 ("latest-ack", latest_ack), ("lower-ack-capacity", ack_threshold), ("restore", source)]


def prepare(where):
    configurations = {}
    for family, (module, scales) in FAMILIES.items():
        source = (SPECS / "original" / family / f"{module}.tla").read_text()
        for scale in scales:
            cfg, revisions = globals()[family](source, scale)
            configurations[f"{family}-{scale}"] = materialize(where, f"{family}-{scale}", module, cfg, revisions)
    history = [(label, (SPECS / "historical" / "ring" / label / "ChangRoberts.tla").read_text())
               for label in ("before", "after")]
    cfg, _ = ring(history[0][1], 4)
    adapted = [(label, ring(source, 4)[1][0][1]) for label, source in history]
    configurations["ring-history"] = materialize(where, "ring-history", "ChangRoberts", cfg, adapted)
    return configurations


def materialize(where, key, module, config, revisions):
    result = []
    for index, (label, source) in enumerate(revisions):
        folder = where / key / f"{index}-{label}"
        folder.mkdir(parents=True, exist_ok=True)
        tla, cfg = folder / f"{module}.tla", folder / f"{module}.cfg"
        tla.write_text(source)
        cfg.write_text(config)
        result.append((tla, cfg))
    return result


if __name__ == "__main__":
    for name, revisions in prepare(ROOT / ".work" / "corpus").items():
        print(name, len(revisions))
