/-!
# Mechanized metatheory for DeltaCheck

This file has no dependencies beyond Lean 4 core. Sets are predicates. It proves the
semantic facts the checker relies on, under explicitly stated hypotheses:

* `Projectable` states what the syntactic scanner is trusted to establish: copied
  slots are preserved, and the action relation only observes the read slots.
  The scanner itself is not verified here; differential testing covers it.
* `CertSound` states what a certificate must guarantee: equal certificates denote
  equal effect functions.

Main results:
1. `memo_restore` — a projected row computed at one source and restored at another
   source that agrees on the read slots gives exactly that source's successors.
2. `raw_row_survives_bound` and `filtered_row_unsound` — raw rows are independent of
   a target restriction, while filtered adjacency rows are not, with a counterexample.
3. `plan_correct` — evaluating guards fresh and taking effects from a valid memo gives
   exactly the successors of the guarded action.
4. `Store` operations preserve validity, so a content-addressed store with retirement
   and eviction answers correctly across any revision sequence (`run_valid`).
5. `repair_correct` — closure from retained witness seeds equals reachability from the
   revised roots, so the safety verdicts agree (`repair_verdict`).
6. `constraint_is_restriction` — TLC's CONSTRAINT semantics is reachability under the
   target-restricted initial predicate and relation.
-/

namespace DeltaCheck

/-! ## Reachability -/

section Reach
variable {σ : Type}

/-- Least set containing the roots and closed under the transition relation. -/
inductive Reach (I : σ → Prop) (T : σ → σ → Prop) : σ → Prop
  | root {s} : I s → Reach I T s
  | step {s t} : Reach I T s → T s t → Reach I T t

theorem Reach.mono_roots {I J : σ → Prop} {T : σ → σ → Prop}
    (h : ∀ s, I s → J s) {s : σ} (hr : Reach I T s) : Reach J T s := by
  induction hr with
  | root hs => exact .root (h _ hs)
  | step _ ht ih => exact .step ih ht

/-- Closing any seed set between the roots and their closure yields the closure. -/
theorem seeded_closure {I S : σ → Prop} {T : σ → σ → Prop}
    (lower : ∀ s, I s → S s) (upper : ∀ s, S s → Reach I T s) :
    ∀ s, Reach S T s ↔ Reach I T s := by
  intro s
  constructor
  · intro h
    induction h with
    | root hs => exact upper _ hs
    | step _ ht ih => exact .step ih ht
  · exact Reach.mono_roots lower

/-- States kept from an old run: revised roots, and any old state whose recorded parent
was kept and whose edge from that parent still exists in the revised relation. The
inductive (least) reading excludes self-supporting cycles cut off from the roots. -/
inductive Retained (I : σ → Prop) (T : σ → σ → Prop) (old : σ → Prop)
    (parent : σ → Option σ) : σ → Prop
  | root {s} : I s → Retained I T old parent s
  | keep {s p} : old s → parent s = some p → Retained I T old parent p → T p s →
      Retained I T old parent s

theorem retained_reachable {I : σ → Prop} {T : σ → σ → Prop} {old : σ → Prop}
    {parent : σ → Option σ} {s : σ} (hs : Retained I T old parent s) : Reach I T s := by
  induction hs with
  | root hs => exact .root hs
  | keep _ _ _ ht ih => exact .step ih ht

/-- Witness repair computes exactly the revised reachable set. -/
theorem repair_correct (I : σ → Prop) (T : σ → σ → Prop) (old : σ → Prop)
    (parent : σ → Option σ) (s : σ) :
    Reach (Retained I T old parent) T s ↔ Reach I T s :=
  seeded_closure (fun _ h => .root h) (fun _ h => retained_reachable h) s

/-- The repaired graph reports a violation exactly when fresh search does. -/
theorem repair_verdict (I : σ → Prop) (T : σ → σ → Prop) (old : σ → Prop)
    (parent : σ → Option σ) (P : σ → Prop) :
    (∃ s, Reach (Retained I T old parent) T s ∧ ¬ P s) ↔ (∃ s, Reach I T s ∧ ¬ P s) :=
  ⟨fun ⟨s, hr, hp⟩ => ⟨s, (repair_correct I T old parent s).1 hr, hp⟩,
   fun ⟨s, hr, hp⟩ => ⟨s, (repair_correct I T old parent s).2 hr, hp⟩⟩

/-- TLC's CONSTRAINT semantics: an initial state or a successor is admitted only if it
satisfies the constraint, and only admitted states are expanded. -/
inductive TLCReach (I : σ → Prop) (T : σ → σ → Prop) (C : σ → Prop) : σ → Prop
  | root {s} : I s → C s → TLCReach I T C s
  | step {s t} : TLCReach I T C s → T s t → C t → TLCReach I T C t

/-- A state constraint is a target restriction on the initial predicate and on every
action, so raw rows and the target-factoring results apply to constraint edits. -/
theorem constraint_is_restriction (I : σ → Prop) (T : σ → σ → Prop) (C : σ → Prop) (s : σ) :
    TLCReach I T C s ↔ Reach (fun s => I s ∧ C s) (fun s t => T s t ∧ C t) s := by
  constructor
  · intro h
    induction h with
    | root hi hc => exact .root ⟨hi, hc⟩
    | step _ ht hc ih => exact .step ih ⟨ht, hc⟩
  · intro h
    induction h with
    | root hs => exact .root hs.1 hs.2
    | step _ ht ih => exact .step ih ht.1 ht.2

end Reach

/-! ## Projected memoization -/

section Projection
variable {Slot Val : Type}

abbrev St (Slot Val : Type) := Slot → Val

def AgreeOn (R : Slot → Prop) (s s' : St Slot Val) : Prop := ∀ r, R r → s r = s' r

theorem AgreeOn.symm {R : Slot → Prop} {s s' : St Slot Val} (h : AgreeOn R s s') :
    AgreeOn R s' s := fun r hr => (h r hr).symm

/-- Rebuild a full successor from a source and a stored output: copied slots come from
the source, and every other slot from the stored output. -/
def restore (C : Slot → Prop) [DecidablePred C] (input out : St Slot Val) : St Slot Val :=
  fun x => if C x then input x else out x

/-- The semantic obligation the dependency scanner is trusted to discharge. -/
structure Projectable (A : St Slot Val → St Slot Val → Prop) (R C : Slot → Prop)
    [DecidablePred C] : Prop where
  copies : ∀ s t, A s t → ∀ c, C c → t c = s c
  local_ : ∀ s s' t, AgreeOn R s s' → A s t → A s' (restore C s' t)

/-- A row computed at `s` and restored at any `s'` that agrees on the reads is exactly
the successor set of `s'`. -/
theorem memo_restore {A : St Slot Val → St Slot Val → Prop} {R C : Slot → Prop}
    [DecidablePred C] (hA : Projectable A R C) {s s' : St Slot Val}
    (agree : AgreeOn R s s') (t' : St Slot Val) :
    A s' t' ↔ ∃ t, A s t ∧ t' = restore C s' t := by
  constructor
  · intro h
    refine ⟨restore C s t', hA.local_ s' s t' agree.symm h, ?_⟩
    funext x
    unfold restore
    by_cases hx : C x
    · simp [hx, hA.copies s' t' h x hx]
    · simp [hx]
  · rintro ⟨t, ht, rfl⟩
    exact hA.local_ s s' t agree ht

/-! ## Target factoring -/

/-- The configured successors of a factored clause `Step /\ Inside'`. -/
def Filtered (U : St Slot Val → St Slot Val → Prop) (B : St Slot Val → Prop) :
    St Slot Val → St Slot Val → Prop := fun s t => U s t ∧ B t

/-- Raw rows mention no bound, so a row valid for `U` gives the successors under any
new bound by filtering at lookup time. -/
theorem raw_row_survives_bound (U : St Slot Val → St Slot Val → Prop)
    (row : St Slot Val → Prop) (s : St Slot Val) (valid : ∀ t, row t ↔ U s t)
    (B : St Slot Val → Prop) (t : St Slot Val) :
    (row t ∧ B t) ↔ Filtered U B s t := by
  simp [Filtered, valid]

/-- Filtered rows: if the action is projectable along reads `R` and copies `C`, and the target
restriction `B` depends only on slots `RB`, then the filtered action is projectable along
`R ∪ (RB ∩ C)` — a copied slot the restriction reads must be part of the key, because the
target's value there is the source's. This is the key of DeltaCheck's filtered-row tables. -/
theorem filtered_projectable {A : St Slot Val → St Slot Val → Prop} {R C RB : Slot → Prop}
    [DecidablePred C] (hA : Projectable A R C) {B : St Slot Val → Prop}
    (hB : ∀ t t', AgreeOn RB t t' → (B t ↔ B t')) :
    Projectable (fun s t => A s t ∧ B t) (fun x => R x ∨ (RB x ∧ C x)) C where
  copies := fun s t h c hc => hA.copies s t h.1 c hc
  local_ := by
    intro s s' t agree h
    refine ⟨hA.local_ s s' t (fun r hr => agree r (Or.inl hr)) h.1, ?_⟩
    apply (hB t (restore C s' t) ?_).1 h.2
    intro x hx
    unfold restore
    by_cases hc : C x
    · simp [hc]
      rw [hA.copies s t h.1 x hc]
      exact agree x (Or.inr ⟨hx, hc⟩)
    · simp [hc]

/-- Widening: an implementation may key on more reads and copy fewer slots than a projectable
analysis, provided every copy it gives up is keyed on. Restoring the smaller copy set then
yields the same state. This is what translation validation of the Java analysis checks. -/
theorem projectable_widen {A : St Slot Val → St Slot Val → Prop} {R C R' C' : Slot → Prop}
    [DecidablePred C] [DecidablePred C'] (hA : Projectable A R C)
    (hR : ∀ x, R x → R' x) (hC : ∀ x, C' x → C x) (hD : ∀ x, C x → ¬ C' x → R' x) :
    Projectable A R' C' where
  copies := fun s t h c hc => hA.copies s t h c (hC c hc)
  local_ := by
    intro s s' t agree h
    have key : restore C' s' t = restore C s' t := by
      funext x
      unfold restore
      by_cases hc' : C' x
      · simp [hc', hC x hc']
      · by_cases hc : C x
        · simp [hc', hc]
          rw [hA.copies s t h x hc]
          exact agree x (hD x hc hc')
        · simp [hc', hc]
    rw [key]
    exact hA.local_ s s' t (fun r hr => agree r (hR r hr)) h

end Projection

/-- An adjacency row filtered under one bound need not be valid under a relaxed bound:
reusing filtered rows across a bound edit can lose edges. -/
theorem filtered_row_unsound :
    ¬ ∀ (U : Bool → Bool → Prop) (B₁ B₂ : Bool → Prop) (s : Bool),
        ∀ t, (U s t ∧ B₁ t) ↔ (U s t ∧ B₂ t) := by
  intro h
  have := (h (fun _ _ => True) (fun t => t = true) (fun _ => True) false false).2
    ⟨trivial, trivial⟩
  exact Bool.false_ne_true this.2

/-! ## Guard/effect plans -/

section Plan
variable {σ W K : Type}

/-- A guarded action: some witness in the source-dependent domain satisfies the guard,
and the effect relates the source to the target for that witness. -/
def Guarded (Dom G : σ → W → Prop) (E : σ → W → σ → Prop) : σ → σ → Prop :=
  fun s t => ∃ w, Dom s w ∧ G s w ∧ E s w t

/-- A memo holds effect results by key; it is valid when every stored result is the
effect of some source and witness with that key. -/
def MemoValid (key : σ → W → K) (E : σ → W → σ → Prop) (memo : K → Option (σ → Prop)) :
    Prop := ∀ s w r, memo (key s w) = some r → ∀ t, r t ↔ E s w t

/-- The checker's successors: guards evaluated fresh, effects from the memo on a hit and
recomputed on a miss. -/
def PlanSucc (Dom G : σ → W → Prop) (E : σ → W → σ → Prop) (key : σ → W → K)
    (memo : K → Option (σ → Prop)) : σ → σ → Prop :=
  fun s t => ∃ w, Dom s w ∧ G s w ∧
    match memo (key s w) with
    | some r => r t
    | none => E s w t

theorem plan_correct {Dom G : σ → W → Prop} {E : σ → W → σ → Prop} {key : σ → W → K}
    {memo : K → Option (σ → Prop)} (valid : MemoValid key E memo) (s t : σ) :
    PlanSucc Dom G E key memo s t ↔ Guarded Dom G E s t := by
  unfold PlanSucc Guarded
  constructor
  · rintro ⟨w, hd, hg, he⟩
    refine ⟨w, hd, hg, ?_⟩
    cases hm : memo (key s w) with
    | none => simpa [hm] using he
    | some r => simpa [hm] using (valid s w r hm t).1 (by simpa [hm] using he)
  · rintro ⟨w, hd, hg, he⟩
    refine ⟨w, hd, hg, ?_⟩
    cases hm : memo (key s w) with
    | none => simpa [hm] using he
    | some r => simpa [hm] using (valid s w r hm t).2 he

/-- If the effect only depends on the key, storing a freshly computed result keeps the
memo valid. Guards are never part of a stored result. -/
theorem memo_insert {key : σ → W → K} {E : σ → W → σ → Prop}
    {memo : K → Option (σ → Prop)} [DecidableEq K]
    (determined : ∀ s w s' w', key s w = key s' w' → ∀ t, E s w t ↔ E s' w' t)
    (valid : MemoValid key E memo) (s₀ : σ) (w₀ : W) :
    MemoValid key E (fun k => if k = key s₀ w₀ then some (E s₀ w₀) else memo k) := by
  intro s w r hm t
  by_cases hk : key s w = key s₀ w₀
  · simp [hk] at hm
    subst hm
    exact (determined s w s₀ w₀ hk t).symm
  · simp [hk] at hm
    exact valid s w r hm t

end Plan

/-! ## Content-addressed stores across revisions -/

section Store
variable {Cert K V : Type}

/- The meaning of a certificate: the function every table filed under it computes. -/
variable (sem : Cert → K → V)

/-- A store maps certificates to tables. Retired tables stay in the same store. -/
abbrev Store (Cert K V : Type) := Cert → K → Option V

def StoreValid (st : Store Cert K V) : Prop := ∀ c k v, st c k = some v → v = sem c k

def Store.insert [DecidableEq Cert] [DecidableEq K] (st : Store Cert K V) (c : Cert) (k : K) (v : V) : Store Cert K V :=
  fun c' k' => if c' = c ∧ k' = k then some v else st c' k'

/-- Evicting a table (for the retired-entry budget) drops all of its rows. -/
def Store.evict [DecidableEq Cert] (st : Store Cert K V) (c : Cert) : Store Cert K V :=
  fun c' k' => if c' = c then none else st c' k'

theorem insert_valid [DecidableEq Cert] [DecidableEq K] {st : Store Cert K V} (h : StoreValid sem st) (c : Cert) (k : K) :
    StoreValid sem (st.insert c k (sem c k)) := by
  intro c' k' v hv
  unfold Store.insert at hv
  by_cases e : c' = c ∧ k' = k
  · obtain ⟨rfl, rfl⟩ := e
    simp at hv
    exact hv.symm
  · simp [e] at hv
    exact h c' k' v hv

theorem evict_valid [DecidableEq Cert] {st : Store Cert K V} (h : StoreValid sem st) (c : Cert) :
    StoreValid sem (st.evict c) := by
  intro c' k' v hv
  unfold Store.evict at hv
  by_cases e : c' = c
  · simp [e] at hv
  · simp [e] at hv
    exact h c' k' v hv

/-- One operation of a revision: look up (no change), record a computed result, or evict. -/
inductive Op (Cert K : Type)
  | lookup (c : Cert) (k : K)
  | record (c : Cert) (k : K)
  | evict (c : Cert)

def Op.apply [DecidableEq Cert] [DecidableEq K] (sem : Cert → K → V) : Op Cert K → Store Cert K V → Store Cert K V
  | .lookup _ _, st => st
  | .record c k, st => st.insert c k (sem c k)
  | .evict c, st => st.evict c

def run [DecidableEq Cert] [DecidableEq K] (sem : Cert → K → V) : List (Op Cert K) → Store Cert K V → Store Cert K V
  | [], st => st
  | op :: ops, st => run sem ops (op.apply sem st)

/-- Any interleaving of revisions, lookups, records, retirements and evictions keeps the
store valid; no operation depends on which revision is current. -/
theorem run_valid [DecidableEq Cert] [DecidableEq K] (ops : List (Op Cert K)) {st : Store Cert K V} (h : StoreValid sem st) :
    StoreValid sem (run sem ops st) := by
  induction ops generalizing st with
  | nil => exact h
  | cons op ops ih =>
    apply ih
    cases op with
    | lookup => exact h
    | record c k => exact insert_valid sem h c k
    | evict c => exact evict_valid sem h c

/-- What a certificate must guarantee: whenever revision `v`'s group `g` carries
certificate `c`, its effect at key `k` is `sem c k`. Under it, a hit in a valid store,
whichever revision filed it, is that group's current result. -/
theorem hit_correct {Rev Grp : Type} (cert : Rev → Grp → Cert) (eff : Rev → Grp → K → V)
    (CertSound : ∀ v g k, eff v g k = sem (cert v g) k)
    {st : Store Cert K V} (h : StoreValid sem st) (v : Rev) (g : Grp) (k : K) (r : V)
    (hit : st (cert v g) k = some r) : r = eff v g k := by
  rw [CertSound]
  exact h _ _ _ hit

end Store

end DeltaCheck
