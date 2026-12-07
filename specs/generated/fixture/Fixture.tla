---- MODULE Fixture ----
EXTENDS Naturals
VARIABLE x, y

Init == /\ x = 0
        /\ y \in {0, 1}

Step == /\ x < 2
        /\ x' \in {x, x + 1}
        /\ UNCHANGED y

Toggle == /\ y' = 1-y
          /\ UNCHANGED x

Next == Step \/ Toggle
Safe == x < 3
====
