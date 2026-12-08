import Core

/-!
Translation validation of DeltaCheck's Java read/copy analysis.

Reads `DC_CORE <group> <reads> <copies> <term>` lines on standard input (as printed with
`-Ddeltacheck.exportCore=true`), parses each term into `DeltaCheck.Core.Act String Unit String`,
and runs `DeltaCheck.Core.check` with the empty summary (exported terms are call-free). By
`projectable_of_check` and `valid_empty`, a passing line means the Java key (reads, copies) is
projectable for the exported action. Prints one line per action and a summary; exits 1 if any
check fails or any line does not parse.
-/

open DeltaCheck.Core

abbrev E := Expr String Unit
abbrev A := Act String Unit String

def tokenize (s : String) : List String :=
  let spaced := (s.replace "(" " ( ").replace ")" " ) "
  (spaced.splitOn " ").filter (· ≠ "")

partial def parseExpr : List String → Except String (E × List String)
  | "(" :: "V" :: x :: ")" :: rest => .ok (.var x, rest)
  | "(" :: "P" :: x :: ")" :: rest => .ok (.prime x, rest)
  | "(" :: "K" :: ")" :: rest => .ok (.const (), rest)
  | "(" :: "B" :: n :: ")" :: rest =>
    match n.toNat? with
    | some k => .ok (.bound k, rest)
    | none => .error s!"bad index {n}"
  | "(" :: "F" :: rest => do
    let (a, rest) ← parseExpr rest
    let (b, rest) ← parseExpr rest
    match rest with
    | ")" :: rest => .ok (.app2 (fun _ _ => ()) a b, rest)
    | _ => .error "expected ) after F"
  | tokens => .error s!"bad expression at {tokens.take 4}"

partial def parseVars : List String → List String → Except String (List String × List String)
  | acc, ")" :: rest => .ok (acc.reverse, rest)
  | acc, x :: rest => parseVars (x :: acc) rest
  | _, [] => .error "unterminated U"

partial def parseAct : List String → Except String (A × List String)
  | "(" :: "G" :: rest => do
    let (e, rest) ← parseExpr rest
    match rest with
    | ")" :: rest => .ok (.guard e, rest)
    | _ => .error "expected ) after G"
  | "(" :: "A" :: x :: rest => do
    let (e, rest) ← parseExpr rest
    match rest with
    | ")" :: rest => .ok (.assign x e, rest)
    | _ => .error "expected ) after A"
  | "(" :: "U" :: rest => do
    let (xs, rest) ← parseVars [] rest
    .ok (.unchanged xs, rest)
  | "(" :: c :: rest =>
    if c == "C" || c == "D" then do
      let (a, rest) ← parseAct rest
      let (b, rest) ← parseAct rest
      match rest with
      | ")" :: rest => .ok (if c == "C" then .conj a b else .disj a b, rest)
      | _ => .error s!"expected ) after {c}"
    else if c == "E" then do
      let (d, rest) ← parseExpr rest
      let (a, rest) ← parseAct rest
      match rest with
      | ")" :: rest => .ok (.ex d a, rest)
      | _ => .error "expected ) after E"
    else .error s!"unknown action {c}"
  | tokens => .error s!"bad action at {tokens.take 4}"

def names (s : String) : List String :=
  if s == "-" then [] else s.splitOn ","

def validateLine (line : String) : Except String (String × Bool × String) := do
  match line.splitOn " " with
  | "DC_CORE" :: group :: reads :: copies :: term =>
    let (a, rest) ← parseAct (tokenize (" ".intercalate term))
    if !rest.isEmpty then throw s!"{group}: trailing tokens"
    let S := emptySummary (Var := String) (Name := String)
    let r := names reads
    let c := names copies
    let ok := check (Val := Unit) S a r c
    let missing := (R S a).eraseDups.filter (· ∉ r)
    let extra := c.filter (· ∉ C S true a)
    let dropped := (C S true a).eraseDups.filter (fun x => x ∉ c && x ∉ r)
    pure (group, ok, s!"missing-reads={missing} extra-copies={extra} dropped-copies-not-read={dropped}")
  | _ => throw "not a DC_CORE line"

def main : IO UInt32 := do
  let stdin ← IO.getStdin
  let mut passed := 0
  let mut failed := 0
  let mut errors := 0
  repeat
    let line ← stdin.getLine
    if line.isEmpty then break
    let line := line.trimRight
    if !line.startsWith "DC_CORE " then continue
    match validateLine line with
    | .ok (group, true, _) =>
      passed := passed + 1
      IO.println s!"PASS {group}"
    | .ok (group, false, why) =>
      failed := failed + 1
      IO.println s!"FAIL {group} {why}"
    | .error e =>
      errors := errors + 1
      IO.println s!"ERROR {e}"
  IO.println s!"VALIDATE passed={passed} failed={failed} errors={errors}"
  return if failed == 0 && errors == 0 then 0 else 1
