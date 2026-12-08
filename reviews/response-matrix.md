# Reviewer-response matrix

Each row maps a critique of the OOPSLA draft to its status and the evidence. "Done" means
executable evidence exists in the repository; "Partial" and "Open" say what is missing.

| # | Critique | Status | Evidence / blocker |
| --- | --- | --- | --- |
| C1 | `x' = y' /\ UNCHANGED y` and indirect primed dependencies may give an unsound cache key | Done: it was a real bug, now fixed | Projected modes reached 6 of 10 states. The scanner now reads variables that are primed and copied (commit 5ab0e69). Covered by the `primed` differential series and the `primed-copy-not-read` mutant. |
| C2 | Lean assumes `Projectable` and `CertSound`, the hardest obligations | Done for a TLA+ core | `theory/lean/Core.lean` proves `projectable` and `cert_sound_iff` with no assumption about the analysis. Axioms used: `propext` and `Quot.sound` (`theory/lean/check.sh`). Still trusted: Java ↔ formal analysis correspondence, SANY/TLC determinism, and constructs outside the core treated as pure operators. |
| C3 | Missing related work: Leino–Wüstholz, Build Systems à la Carte, Regression MC, Extreme MC, LTSmin/PINS guards, ProB/LTSmin | Done; partly read | All cited with Crossref-verified metadata. Read from primary text: Build Systems à la Carte, Extreme MC, and the Regression MC abstract. Leino–Wüstholz, guard-based POR and ProB/LTSmin full texts were not accessible (publisher login), so the paper makes only title- and venue-level claims about them. |
| C4 | Verify the Amayene citation | Done | discuss.tlapl.us/msg06840.html exists (2 Nov 2026). It discusses SERVER-47430 and re-checking "2.4 million already explored states", consistent with our measurement of 2,413,165 states. |
| C5 | Scale: MongoDB's committed configurations, ≥2 large workloads, millions of states | Open | Stock TLC on committed MongoReplReconfig: 2,413,165 distinct states with symmetry, 41.5M generated, 98 s with 8 workers. DeltaCheck cannot yet hold this. |
| C6 | Persistent caches across processes | Open | — |
| C7 | Trivial graph-reuse baseline; classify re-checks by edit type; explain zero-evaluation re-checks | Open | — |
| C8 | Measurements: idle machine, ≥5 repetitions, CIs, TLC exploration time without JVM start-up, profiling | Open | — |
| C9 | More guard/rename/revert edits; demote mechanisms without evidence | Open | — |
| C10 | Text: CONSTRAINT vs ACTION_CONSTRAINT, 8/10 modes, symmetry claim, N/A counters, evaluation-dominance claim, abstract/conclusion overclaims, proof scope | Open | — |
