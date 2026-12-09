# Speaker notes (15 minutes)

Times are cumulative targets.

## 1. Title (0:00)

Introduce the project in one sentence: checking a specification again after every edit repeats most of the work, and DeltaCheck reuses what is still valid.

## 2. What is TLA+? (0:30)

Define the four words the rest of the talk uses: state, action, guard, effect. Use the election action as the example of an action: its guard is "a quorum will vote for this server", its effect is "this server becomes leader and the terms go up".

## 3. What is TLC? (1:30)

Walk through the loop: start states, try every action at every state, check the invariant, stop when nothing new appears. The point to land is that TLC visits every reachable state, which is why it finds every bug in that configuration, and why it is slow.

## 4. Consider one change (2:30)

Point at the two changed lines. Read the numbers: 22 million states, about 34 minutes on one core for the re-check.

## 5. What is the problem? (3:30)

One guard changed, everything else is identical, and TLC starts over. Then the risk: wrong reuse means a missed bug. Pause on the question.

## 6. Reusing the result of an action (4:30)

Use the x and y example before the symbols. R is what the action reads, C is what it copies. Two states that agree on R get the same change.

## 7. Knowing when a stored result is still valid (5:45)

A certificate is the text of the action and everything it uses, plus the constants. Same certificate after an edit means the stored results are still right. Mention helper edits and renames. End on the problem: the MongoDB edit changes the election action's certificate.

## 8. Splitting an action into guard and effect (6:45)

Guards are rechecked every time, effects are stored. The MongoDB edit only touches a guard, so the re-check runs no effect at all on the small configuration.

## 9. When no action changed (7:45)

Invariant-only edits keep the whole reachable graph. Only the new invariant is checked.

## 10. Making sure reuse never changes the answer (8:30)

Three kinds of evidence, in plain terms: a machine-checked proof, a check that the code's R and C meet the proof's conditions on every specification we ran, and comparison against TLC on 152 edited specifications plus planted bugs.

## 11. What do real edits change? (9:45)

Of the revisions DeltaCheck can handle, more than half (142 of 239) leave every action alone; guard-only edits are rare. Define a revert as a revision that restores an earlier version.

## 12. How much faster are re-checks? (10:45)

About 1.3x from keeping tables. Keeping just the graph gets almost all of it. Against TLC with a new process per revision, most of the 1.16x comes from DeltaCheck's engine, and the saved tables add very little.

## 13. At MongoDB's full size (12:00)

Invariant-only edit: seconds instead of minutes. Guard edit: it fits in memory after the fix and runs no action, but starting fresh is faster and eight-core TLC is faster still.

## 14. Did it work? (13:15)

Go through the four goals. Leave the closing question for discussion (about 1.5 minutes).
