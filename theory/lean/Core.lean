import DeltaCheck

/-!
# A TLA+ action core with an executable read/copy analysis

`DeltaCheck.lean` proves the reuse algorithms correct under two hypotheses: `Projectable`
(the scanner's read and copy sets are sound) and `CertSound` (equal certificates denote equal
actions). This file discharges both for a core language instead of assuming them.

The core has state expressions over unprimed and primed variables, bound variables and pure
operators, and actions built from guards, assignments `x' = e`, `UNCHANGED`, conjunction,
disjunction, bounded existentials over a state-dependent domain, `LET`, and one-argument calls
to a table of named definitions (several arguments nest). Calls may be recursive: the semantics
is an inductive relation, so a call that never bottoms out has no successors.

The analysis mirrors the Java scanner (`Certificates.Scan`). It is position-sensitive, as the
scanner is: in a *copy position* (reached from the action through conjunctions, existentials,
`LET`s and calls, but not through a disjunction) `UNCHANGED xs` contributes copies; elsewhere it
only constrains one branch, so its variables are reads.
* `U pos a` — variables read unprimed;
* `P pos a` — variables occurring primed, including assignment targets;
* `C pos a` — copies (empty outside copy positions);
* `R a = U true a ++ (P true a ∩ C true a)`: a copied variable that also occurs primed is read,
  because `x' = y' /\ UNCHANGED y` and `UNCHANGED x /\ x' = 5` both observe the source value.
  Omitting this was a real soundness bug in an earlier version of the Java scanner.
Calls use per-definition summaries; `Valid` states the checkable conditions they must meet.

Results: `copies_hold` and `transfer`, which give `projectable` — the analysis establishes
`DeltaCheck.Projectable` for every action of the core — and `cert_sound`/`cert_sound_iff`:
two definition tables that agree on every definition an action reaches give it the same meaning.
-/

namespace DeltaCheck.Core

/-! ## Syntax -/

inductive Expr (Var Val : Type) where
  | const : Val → Expr Var Val
  | var : Var → Expr Var Val
  | prime : Var → Expr Var Val
  | bound : Nat → Expr Var Val
  | app1 : (Val → Val) → Expr Var Val → Expr Var Val
  | app2 : (Val → Val → Val) → Expr Var Val → Expr Var Val → Expr Var Val

inductive Act (Var Val Name : Type) where
  | guard : Expr Var Val → Act Var Val Name
  | assign : Var → Expr Var Val → Act Var Val Name
  | unchanged : List Var → Act Var Val Name
  | conj : Act Var Val Name → Act Var Val Name → Act Var Val Name
  | disj : Act Var Val Name → Act Var Val Name → Act Var Val Name
  | ex : Expr Var Val → Act Var Val Name → Act Var Val Name
  | letIn : Expr Var Val → Act Var Val Name → Act Var Val Name
  | call : Name → Expr Var Val → Act Var Val Name

variable {Var Val Name : Type}

/-! ## Semantics -/

abbrev Env (Val : Type) := Nat → Val

def push (v : Val) (ρ : Env Val) : Env Val := fun n => match n with
  | 0 => v
  | n + 1 => ρ n

def Expr.eval (ρ : Env Val) (s t : Var → Val) : Expr Var Val → Val
  | .const v => v
  | .var x => s x
  | .prime x => t x
  | .bound n => ρ n
  | .app1 f a => f (a.eval ρ s t)
  | .app2 f a b => f (a.eval ρ s t) (b.eval ρ s t)

/-- The truth value, how a value enumerates as a bounded domain, the environment a called
definition starts from, and the definition table. -/
structure Model (Var Val Name : Type) where
  tt : Val
  elems : Val → List Val
  base : Env Val
  defs : Name → Act Var Val Name

inductive Sat (M : Model Var Val Name) :
    Act Var Val Name → Env Val → (Var → Val) → (Var → Val) → Prop
  | guard {e ρ s t} : e.eval ρ s t = M.tt → Sat M (.guard e) ρ s t
  | assign {x e ρ s t} : t x = e.eval ρ s t → Sat M (.assign x e) ρ s t
  | unchanged {xs ρ s t} : (∀ x, x ∈ xs → t x = s x) → Sat M (.unchanged xs) ρ s t
  | conj {a b ρ s t} : Sat M a ρ s t → Sat M b ρ s t → Sat M (.conj a b) ρ s t
  | disjL {a b ρ s t} : Sat M a ρ s t → Sat M (.disj a b) ρ s t
  | disjR {a b ρ s t} : Sat M b ρ s t → Sat M (.disj a b) ρ s t
  | ex {d a ρ s t v} : v ∈ M.elems (d.eval ρ s t) → Sat M a (push v ρ) s t →
      Sat M (.ex d a) ρ s t
  | letIn {e a ρ s t} : Sat M a (push (e.eval ρ s t) ρ) s t → Sat M (.letIn e a) ρ s t
  | call {f e ρ s t} : Sat M (M.defs f) (push (e.eval ρ s t) M.base) s t →
      Sat M (.call f e) ρ s t

/-! ## Executable analysis -/

def Expr.reads : Expr Var Val → List Var
  | .const _ => []
  | .var x => [x]
  | .prime _ => []
  | .bound _ => []
  | .app1 _ a => a.reads
  | .app2 _ a b => a.reads ++ b.reads

def Expr.primes : Expr Var Val → List Var
  | .const _ => []
  | .var _ => []
  | .prime x => [x]
  | .bound _ => []
  | .app1 _ a => a.primes
  | .app2 _ a b => a.primes ++ b.primes

/-- Per-definition summaries, by position (`true` = copy position). -/
structure Summary (Var Name : Type) where
  u : Bool → Name → List Var
  p : Bool → Name → List Var
  c : Name → List Var

def U (S : Summary Var Name) : Bool → Act Var Val Name → List Var
  | _, .guard e => e.reads
  | _, .assign _ e => e.reads
  | pos, .unchanged xs => if pos then [] else xs
  | pos, .conj a b => U S pos a ++ U S pos b
  | _, .disj a b => U S false a ++ U S false b
  | pos, .ex d a => d.reads ++ U S pos a
  | pos, .letIn e a => e.reads ++ U S pos a
  | pos, .call f e => e.reads ++ S.u pos f

def P (S : Summary Var Name) : Bool → Act Var Val Name → List Var
  | _, .guard e => e.primes
  | _, .assign x e => x :: e.primes
  | _, .unchanged _ => []
  | pos, .conj a b => P S pos a ++ P S pos b
  | _, .disj a b => P S false a ++ P S false b
  | pos, .ex d a => d.primes ++ P S pos a
  | pos, .letIn e a => e.primes ++ P S pos a
  | pos, .call f e => e.primes ++ S.p pos f

def C (S : Summary Var Name) : Bool → Act Var Val Name → List Var
  | _, .guard _ => []
  | _, .assign _ _ => []
  | pos, .unchanged xs => if pos then xs else []
  | pos, .conj a b => C S pos a ++ C S pos b
  | _, .disj _ _ => []
  | pos, .ex _ a => C S pos a
  | pos, .letIn _ a => C S pos a
  | pos, .call f _ => if pos then S.c f else []

/-- The read set a projected cache key covers. -/
def R [DecidableEq Var] (S : Summary Var Name) (a : Act Var Val Name) : List Var :=
  U S true a ++ (P S true a).filter (fun x => decide (x ∈ C S true a))

def Subset (l₁ l₂ : List Var) : Prop := ∀ x, x ∈ l₁ → x ∈ l₂

/-- What the scanner guarantees about its summaries: they over-approximate reads and primed
occurrences of each definition, and describe its copies exactly. -/
structure Valid (M : Model Var Val Name) (S : Summary Var Name) : Prop where
  u : ∀ pos f, Subset (U S pos (M.defs f)) (S.u pos f)
  p : ∀ pos f, Subset (P S pos (M.defs f)) (S.p pos f)
  c₁ : ∀ f, Subset (S.c f) (C S true (M.defs f))
  c₂ : ∀ f, Subset (C S true (M.defs f)) (S.c f)

theorem C_false (S : Summary Var Name) (a : Act Var Val Name) : C S false a = [] := by
  induction a with
  | guard => rfl
  | assign => rfl
  | unchanged => rfl
  | conj a b iha ihb => simp [C, iha, ihb]
  | disj => rfl
  | ex _ a ih => simp [C, ih]
  | letIn _ a ih => simp [C, ih]
  | call => rfl

/-! ## Expression congruence -/

theorem Expr.eval_congr (e : Expr Var Val) {ρ : Env Val} {s s' t t' : Var → Val}
    (hs : ∀ x, x ∈ e.reads → s x = s' x) (ht : ∀ x, x ∈ e.primes → t x = t' x) :
    e.eval ρ s t = e.eval ρ s' t' := by
  induction e with
  | const v => rfl
  | var x => exact hs x (by simp [Expr.reads])
  | prime x => exact ht x (by simp [Expr.primes])
  | bound n => rfl
  | app1 f a ih =>
    simp only [Expr.eval]
    rw [ih (fun x hx => hs x (by simpa [Expr.reads] using hx))
           (fun x hx => ht x (by simpa [Expr.primes] using hx))]
  | app2 f a b iha ihb =>
    simp only [Expr.eval]
    rw [iha (fun x hx => hs x (by simp [Expr.reads, hx]))
            (fun x hx => ht x (by simp [Expr.primes, hx])),
        ihb (fun x hx => hs x (by simp [Expr.reads, hx]))
            (fun x hx => ht x (by simp [Expr.primes, hx]))]

/-! ## Copies hold -/

theorem copies_hold {M : Model Var Val Name} {S : Summary Var Name} (hv : Valid M S)
    {a : Act Var Val Name} {ρ : Env Val} {s t : Var → Val} (h : Sat M a ρ s t) :
    ∀ pos x, x ∈ C S pos a → t x = s x := by
  induction h with
  | guard _ => intro pos x hx; simp [C] at hx
  | assign _ => intro pos x hx; simp [C] at hx
  | unchanged hc =>
    intro pos x hx
    cases pos <;> simp [C] at hx
    exact hc x hx
  | conj _ _ iha ihb =>
    intro pos x hx
    simp only [C, List.mem_append] at hx
    cases hx with
    | inl h => exact iha pos x h
    | inr h => exact ihb pos x h
  | disjL _ _ => intro pos x hx; simp [C] at hx
  | disjR _ _ => intro pos x hx; simp [C] at hx
  | ex _ _ ih => intro pos x hx; exact ih pos x hx
  | letIn _ ih => intro pos x hx; exact ih pos x hx
  | @call f e ρ s t _ ih =>
    intro pos x hx
    cases pos with
    | false => simp [C] at hx
    | true => exact ih true x (hv.c₁ f x (by simpa [C] using hx))

/-! ## Transfer between sources -/

/-- An action that relates `s` to `t` also relates `s'` to `t'` when the pairs agree on what the
action reads unprimed (`hu`) and primed (`hp`), `t'` copies `s'` at the copies (`hc`), and `t'`
copies `s'` wherever `t` copies `s` on a source value they share (`hk`). -/
theorem transfer {M : Model Var Val Name} {S : Summary Var Name} (hv : Valid M S)
    {a : Act Var Val Name} {ρ : Env Val} {s t : Var → Val} (h : Sat M a ρ s t) :
    ∀ (pos : Bool) (s' t' : Var → Val),
      (∀ x, x ∈ U S pos a → s x = s' x) → (∀ x, x ∈ P S pos a → t x = t' x) →
      (∀ x, x ∈ C S pos a → t' x = s' x) → (∀ x, s x = s' x → t x = s x → t' x = s' x) →
      Sat M a ρ s' t' := by
  induction h with
  | @guard e ρ s t he =>
    intro pos s' t' hu hp _ _
    apply Sat.guard
    rw [← Expr.eval_congr e (fun x hx => hu x (by simpa [U] using hx))
      (fun x hx => hp x (by simpa [P] using hx))]
    exact he
  | @assign x e ρ s t he =>
    intro pos s' t' hu hp _ _
    apply Sat.assign
    rw [← hp x (by simp [P]), he]
    exact Expr.eval_congr e (fun y hy => hu y (by simpa [U] using hy))
      (fun y hy => hp y (by simp [P, hy]))
  | @unchanged xs ρ s t hxs =>
    intro pos s' t' hu _ hc hk
    apply Sat.unchanged
    intro x hx
    cases pos with
    | true => exact hc x (by simp [C, hx])
    | false => exact hk x (hu x (by simp [U, hx])) (hxs x hx)
  | conj _ _ iha ihb =>
    intro pos s' t' hu hp hc hk
    exact Sat.conj
      (iha pos s' t' (fun x hx => hu x (by simp [U, hx])) (fun x hx => hp x (by simp [P, hx]))
        (fun x hx => hc x (by simp [C, hx])) hk)
      (ihb pos s' t' (fun x hx => hu x (by simp [U, hx])) (fun x hx => hp x (by simp [P, hx]))
        (fun x hx => hc x (by simp [C, hx])) hk)
  | disjL _ ih =>
    intro pos s' t' hu hp _ hk
    exact Sat.disjL (ih false s' t' (fun x hx => hu x (by simp [U, hx]))
      (fun x hx => hp x (by simp [P, hx])) (fun x hx => by simp [C_false] at hx) hk)
  | disjR _ ih =>
    intro pos s' t' hu hp _ hk
    exact Sat.disjR (ih false s' t' (fun x hx => hu x (by simp [U, hx]))
      (fun x hx => hp x (by simp [P, hx])) (fun x hx => by simp [C_false] at hx) hk)
  | @ex d a ρ s t v hv' _ ih =>
    intro pos s' t' hu hp hc hk
    have hd : d.eval ρ s t = d.eval ρ s' t' :=
      Expr.eval_congr d (fun x hx => hu x (by simp [U, hx])) (fun x hx => hp x (by simp [P, hx]))
    exact Sat.ex (hd ▸ hv') (ih pos s' t' (fun x hx => hu x (by simp [U, hx]))
      (fun x hx => hp x (by simp [P, hx])) (fun x hx => hc x (by simpa [C] using hx)) hk)
  | @letIn e a ρ s t _ ih =>
    intro pos s' t' hu hp hc hk
    have he : e.eval ρ s t = e.eval ρ s' t' :=
      Expr.eval_congr e (fun x hx => hu x (by simp [U, hx])) (fun x hx => hp x (by simp [P, hx]))
    apply Sat.letIn
    rw [← he]
    exact ih pos s' t' (fun x hx => hu x (by simp [U, hx])) (fun x hx => hp x (by simp [P, hx]))
      (fun x hx => hc x (by simpa [C] using hx)) hk
  | @call f e ρ s t _ ih =>
    intro pos s' t' hu hp hc hk
    have he : e.eval ρ s t = e.eval ρ s' t' :=
      Expr.eval_congr e (fun x hx => hu x (by simp [U, hx])) (fun x hx => hp x (by simp [P, hx]))
    apply Sat.call
    rw [← he]
    refine ih pos s' t' (fun x hx => hu x (by simp [U, hv.u pos f x hx]))
      (fun x hx => hp x (by simp [P, hv.p pos f x hx])) ?_ hk
    intro x hx
    cases pos with
    | false => simp [C_false] at hx
    | true => exact hc x (by simp [C, hv.c₂ f x hx])

/-! ## The analysis establishes `Projectable` -/

/-- For every action of the core, the executable read set `R` and copy set `C true` satisfy the
`Projectable` obligation that `DeltaCheck.memo_restore` assumes. -/
theorem projectable [DecidableEq Var] {M : Model Var Val Name} {S : Summary Var Name}
    (hv : Valid M S) (a : Act Var Val Name) (ρ : Env Val) :
    DeltaCheck.Projectable (fun s t => Sat M a ρ s t) (fun x => x ∈ R S a)
      (fun x => x ∈ C S true a) where
  copies := fun s t h c hc => copies_hold hv h true c hc
  local_ := by
    intro s s' t agree h
    have hcopy := copies_hold hv h true
    apply transfer hv h true s'
    · intro x hx
      exact agree x (by simp [R, hx])
    · intro x hx
      simp only [DeltaCheck.restore]
      by_cases hcx : x ∈ C S true a
      · simp [hcx]
        rw [hcopy x hcx]
        exact agree x (by simp [R, hx, hcx])
      · simp [hcx]
    · intro x hx
      simp [DeltaCheck.restore, hx]
    · intro x hss htt
      simp only [DeltaCheck.restore]
      by_cases hcx : x ∈ C S true a
      · simp [hcx]
      · simp [hcx]; rw [htt, hss]

/-! ## Certificate soundness -/

/-- The definitions an action reaches through calls, transitively. -/
inductive Reaches (D : Name → Act Var Val Name) : Act Var Val Name → Name → Prop
  | direct {f e} : Reaches D (.call f e) f
  | through {f e g} : Reaches D (D f) g → Reaches D (.call f e) g
  | conjL {a b g} : Reaches D a g → Reaches D (.conj a b) g
  | conjR {a b g} : Reaches D b g → Reaches D (.conj a b) g
  | disjL {a b g} : Reaches D a g → Reaches D (.disj a b) g
  | disjR {a b g} : Reaches D b g → Reaches D (.disj a b) g
  | ex {d a g} : Reaches D a g → Reaches D (.ex d a) g
  | letIn {e a g} : Reaches D a g → Reaches D (.letIn e a) g

/-- Two definition tables that agree on every definition an action reaches give it the same
successors. The Java certificate contains the source text of exactly these definitions (plus
the action's own text and the configured values it references); the remaining trusted step is
that SANY's resolution and TLC's evaluator are functions of that text and those values. -/
theorem cert_sound {M : Model Var Val Name} {D : Name → Act Var Val Name}
    {a : Act Var Val Name} {ρ : Env Val} {s t : Var → Val} (h : Sat M a ρ s t) :
    (∀ g, Reaches M.defs a g → M.defs g = D g) → Sat { M with defs := D } a ρ s t := by
  induction h with
  | guard he => intro _; exact Sat.guard he
  | assign he => intro _; exact Sat.assign he
  | unchanged hc => intro _; exact Sat.unchanged hc
  | conj _ _ iha ihb =>
    intro hag
    exact Sat.conj (iha fun g hg => hag g (.conjL hg)) (ihb fun g hg => hag g (.conjR hg))
  | disjL _ ih => intro hag; exact Sat.disjL (ih fun g hg => hag g (.disjL hg))
  | disjR _ ih => intro hag; exact Sat.disjR (ih fun g hg => hag g (.disjR hg))
  | ex hv _ ih => intro hag; exact Sat.ex hv (ih fun g hg => hag g (.ex hg))
  | letIn _ ih => intro hag; exact Sat.letIn (ih fun g hg => hag g (.letIn hg))
  | @call f e ρ s t _ ih =>
    intro hag
    apply Sat.call
    have hf : M.defs f = D f := hag f .direct
    show Sat { M with defs := D } (D f) _ s t
    rw [← hf]
    exact ih fun g hg => hag g (.through hg)

/-- Agreement on the definitions reached under one table implies the other table reaches no
more. -/
theorem reaches_agree {D₁ D₂ : Name → Act Var Val Name} {a : Act Var Val Name} {g : Name}
    (h : Reaches D₂ a g) (hag : ∀ g, Reaches D₁ a g → D₁ g = D₂ g) : Reaches D₁ a g := by
  induction h with
  | direct => exact .direct
  | @through f e g _ ih =>
    have hf : D₁ f = D₂ f := hag f .direct
    apply Reaches.through
    rw [hf]
    apply ih
    intro g' hg'
    rw [← hf] at hg'
    exact hag g' (.through hg')
  | conjL _ ih => exact .conjL (ih fun g hg => hag g (.conjL hg))
  | conjR _ ih => exact .conjR (ih fun g hg => hag g (.conjR hg))
  | disjL _ ih => exact .disjL (ih fun g hg => hag g (.disjL hg))
  | disjR _ ih => exact .disjR (ih fun g hg => hag g (.disjR hg))
  | ex _ ih => exact .ex (ih fun g hg => hag g (.ex hg))
  | letIn _ ih => exact .letIn (ih fun g hg => hag g (.letIn hg))

theorem cert_sound_iff {M : Model Var Val Name} {D : Name → Act Var Val Name}
    {a : Act Var Val Name} {ρ : Env Val} {s t : Var → Val}
    (hag : ∀ g, Reaches M.defs a g → M.defs g = D g) :
    Sat M a ρ s t ↔ Sat { M with defs := D } a ρ s t := by
  constructor
  · intro h; exact cert_sound h hag
  · intro h
    have back := cert_sound (D := M.defs) h (fun g hg =>
      (hag g (reaches_agree (D₁ := M.defs) (D₂ := D) hg hag)).symm)
    simpa using back

/-! ## Translation validation

`Validate.lean` runs `check` on each action the Java analysis certifies, exported in this core's
syntax together with the read and copy sets Java uses. A passing check makes the `projectable`
theorem apply to Java's own sets. -/

def check [DecidableEq Var] (S : Summary Var Name) (a : Act Var Val Name) (reads copies : List Var) :
    Bool :=
  (R S a).all (fun x => decide (x ∈ reads)) &&
  copies.all (fun x => decide (x ∈ C S true a)) &&
  (C S true a).all (fun x => decide (x ∈ copies) || decide (x ∈ reads))

theorem projectable_of_check [DecidableEq Var] {M : Model Var Val Name} {S : Summary Var Name}
    (hv : Valid M S) (a : Act Var Val Name) (ρ : Env Val) (reads copies : List Var)
    (h : check S a reads copies = true) :
    DeltaCheck.Projectable (fun s t => Sat M a ρ s t) (fun x => x ∈ reads) (fun x => x ∈ copies) := by
  simp only [check, Bool.and_eq_true, List.all_eq_true, decide_eq_true_eq, Bool.or_eq_true] at h
  obtain ⟨⟨hR, hC⟩, hD⟩ := h
  exact DeltaCheck.projectable_widen (projectable hv a ρ) hR hC
    (fun x hx hn => (hD x hx).resolve_left hn)

/-- Exported terms have every call inlined, so the empty summary suffices: it is valid for any
model whose definitions are trivial, and a call-free term never consults the definitions. -/
def emptySummary : Summary Var Name := ⟨fun _ _ => [], fun _ _ => [], fun _ => []⟩

theorem valid_empty {M : Model Var Val Name} (hdefs : ∀ f, M.defs f = .unchanged []) :
    Valid M (emptySummary (Var := Var) (Name := Name)) where
  u := fun pos f x hx => by cases pos <;> simp [hdefs, U] at hx
  p := fun pos f x hx => by simp [hdefs, P] at hx
  c₁ := fun f x hx => by simp [emptySummary] at hx
  c₂ := fun f x hx => by simp [hdefs, C] at hx

end DeltaCheck.Core
