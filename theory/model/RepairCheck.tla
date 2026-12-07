---- MODULE RepairCheck ----
EXTENDS Naturals, FiniteSets
CONSTANT N, ExhaustivePairs
Nodes == 1..N
Edges == Nodes \X Nodes
Graphs == SUBSET Edges
RootSets == SUBSET Nodes
VARIABLES oldGraph, newGraph, oldRoots, newRoots

Closure(roots, graph) ==
    LET Step[R \in 0..N] ==
        IF R = 0 THEN roots
        ELSE Step[R-1] \cup {v \in Nodes : \E u \in Step[R-1] : <<u,v>> \in graph}
    IN Step[N]

ClosureWithin(roots, graph, k) ==
    LET Step[R \in 0..k] ==
        IF R = 0 THEN roots
        ELSE Step[R-1] \cup {v \in Nodes : \E u \in Step[R-1] : <<u,v>> \in graph}
    IN Step[k]

Rank(v) ==
    CHOOSE i \in 0..N :
        /\ v \in ClosureWithin(oldRoots, oldGraph, i)
        /\ \A j \in 0..(i-1) : v \notin ClosureWithin(oldRoots, oldGraph, j)

Parent(v) == CHOOSE u \in ClosureWithin(oldRoots, oldGraph, Rank(v)-1) : <<u,v>> \in oldGraph

Witnessed ==
    LET Old == Closure(oldRoots, oldGraph)
        Surviving == oldGraph \cap newGraph
        Retained[i \in 0..N] ==
            IF i = 0 THEN newRoots
            ELSE Retained[i-1] \cup
                 {v \in Old \ oldRoots :
                     IF Rank(v) = i
                     THEN /\ Parent(v) \in Retained[i-1]
                          /\ <<Parent(v),v>> \in Surviving
                     ELSE FALSE}
    IN Retained[N]

Revised(g) ==
    {(g \ d) \cup a :
        d \in {{} } \cup {{edge} : edge \in g},
        a \in {{} } \cup {{edge} : edge \in Edges \ g}}

Init ==
    /\ oldGraph \in Graphs
    /\ newGraph \in (IF ExhaustivePairs THEN Graphs ELSE Revised(oldGraph))
    /\ oldRoots \in (IF ExhaustivePairs THEN RootSets ELSE {{1}})
    /\ newRoots \in RootSets

Next == UNCHANGED <<oldGraph, newGraph, oldRoots, newRoots>>

Agreement == Closure(Witnessed, newGraph) = Closure(newRoots, newGraph)
====
