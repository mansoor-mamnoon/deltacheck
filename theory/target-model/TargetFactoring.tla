---- MODULE TargetFactoring ----
EXTENDS Naturals

Bits == {0, 1}
States == Bits \X Bits
Roots == {{s} : s \in States}
Updates == [Bits -> SUBSET Bits]

VARIABLES updates, oldBound, newBound, roots

Init ==
    /\ updates \in Updates
    /\ oldBound \in SUBSET States
    /\ newBound \in SUBSET States
    /\ roots \in Roots

Next == UNCHANGED <<updates, oldBound, newBound, roots>>

\* The old projection table stores possible new x values and omits copied y.
RawRows == [x \in Bits |-> updates[x]]
CachedRow(s, bound) ==
    {t \in bound : t[1] \in RawRows[s[1]] /\ t[2] = s[2]}

\* A reference relation evaluates the original action and the target restriction together.
Direct(bound) ==
    {edge \in States \X States :
        /\ edge[2] \in bound
        /\ edge[2][1] \in updates[edge[1][1]]
        /\ edge[2][2] = edge[1][2]}

Repaired(bound) ==
    {edge \in States \X States : edge[2] \in CachedRow(edge[1], bound)}

Reach(edges, bound) ==
    LET depth[d \in 0..4] ==
        IF d = 0 THEN roots \cap bound ELSE
            depth[d - 1] \cup
            {t \in States : \E s \in depth[d - 1] : <<s, t>> \in edges}
    IN depth[4]

\* Both the full graph and its closure must agree, including after a relaxation.
FactoringSound ==
    /\ Repaired(newBound) = Direct(newBound)
    /\ Reach(Repaired(newBound), newBound) = Reach(Direct(newBound), newBound)

\* This deliberately false invariant exercises why reuse of old admitted edges
\* cannot substitute for raw row memoization following a bound change.
FilteredReuseAlwaysSound ==
    Reach(Direct(oldBound) \cap Direct(newBound), newBound) = Reach(Direct(newBound), newBound)

====
