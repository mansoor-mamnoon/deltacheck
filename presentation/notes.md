# Speaker notes (15 minutes including questions)

Times are cumulative targets; leave about 2 minutes for questions.

## 1. Title (0:00)

One sentence: every edit to a TLA+ specification makes the checker redo all its work, and DeltaCheck reuses the parts that provably did not change.

## 2. What is TLA+? (0:20)

Define state, action, guard, effect and invariant. Use the election as the running example: the guard is "a quorum will vote for this server", the effect is "this server becomes leader and the terms go up".

## 3. What is TLC? (1:10)

Walk through the loop. Introduce "reachable graph": all reachable states and the steps between them. TLC finds every bug in the configuration because it visits every state, which is also why it is slow.

## 4. Consider one change (2:00)

The change replaces a helper: a voter used to accept a candidate whose configuration was at least as new, and now requires the same configuration. The action's own text is the same. Read the number: 2,065 seconds to re-check on one core.

## 5. What is the problem? (2:50)

Redoing everything is wasteful; reusing wrongly misses bugs. Comparing files never allows reuse on our histories (0 of 170); comparing action text would miss this helper edit. End on the question.

## 5b. Prior work (3:30)

One sentence per line; the point is the last line: prior reuse works on programs or on one model, and none handles TLA+ actions that depend on helpers and constants elsewhere in the specification. Keep this to about 30 seconds.

## 6. A certificate for each piece (4:00)

A certificate is the text of a definition and everything it calls, plus the constants. Unchanged certificate means unchanged behavior. Invariants and unused definitions do not count. A comment counts only if it is inside a definition an action uses, which is the safe direction.

## 7. Architecture (4:50)

Left to right: compute certificates, ask whether the initial states, actions and constraints are unchanged. Yes: Level 1 reuses the old graph and only checks invariants. No: Level 2 searches again, and unchanged actions use stored results. The dashed box is a separate test step, not part of every run: Lean checks the R and C the code uses.

## 8. Level 2 (5:50)

Use the x and y example before the symbols. R is what the action reads, C is what it copies. Store results under the values of R. Guards are always rechecked, so a guard edit keeps the stored effects.

## 9. What we proved (6:50)

Go through the table row by row in plain words. cert_sound_iff justifies Level 1; memo_restore and plan_correct justify Level 2; hit_correct covers the store; projectable says our R and C computation is right for a core of TLA+.

## 10. Code matches proofs (8:00)

Proofs are about a model; the checker is Java. Three checks: Lean checks the R and C the code uses (366 of 366), comparison with TLC on 152 edited specs, and 16 of 17 planted bugs caught.

## 11. What real edits change (8:50)

142 of the 239 edits we can handle change no action, so Level 1 applies. Only 28 of 341 keep some actions and change others, the case for Level 2. This predicts the results.

## 12. Results (9:40)

Level 1 applies to 70 of 170 re-checks and gives 1.22x over a full search. On 12 larger re-checks where Level 1 applies, with up to 1.4 million states, it gives 6.53x (range 3.34 to 17.49; 6 of the 12 are EWD998). This only counts re-checks where Level 1 applies, so it is not the same kind of number as 1.22x. Level 2 adds nothing measurable overall, but 1.34x on the 11 partial edits; on the two larger partial edits that finished it was slower than fresh tables. Mention that these models are small, and that these ratios compare DeltaCheck with itself: against stock TLC, the stored results add only 1.02x, within noise.

## 13. MongoDB at full size (10:50)

Invariant-only edit: 5.4 s in a running checker against 108 s and 37 s; started as a new process it takes 37.3 s, about the same as eight-core TLC. Guard edit at 14 million states: Level 2 runs no action but is slower than starting fresh; lookups and exact storage dominate.

## 14. Did it work? (11:50)

Go through the four lines, then leave the closing question for discussion.
