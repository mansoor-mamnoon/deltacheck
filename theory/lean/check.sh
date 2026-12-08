#!/usr/bin/env bash
# Check both Lean files with Lean 4 core (no Mathlib) and print the axioms the main theorems use.
set -euo pipefail
cd "$(dirname "$0")"
lean=${LEAN:-lean}
"$lean" -o DeltaCheck.olean DeltaCheck.lean
LEAN_PATH="$PWD" "$lean" -o Core.olean Core.lean
cat > .axioms.lean <<'LEAN'
import Core
#print axioms DeltaCheck.Core.projectable
#print axioms DeltaCheck.Core.cert_sound_iff
#print axioms DeltaCheck.memo_restore
#print axioms DeltaCheck.plan_correct
#print axioms DeltaCheck.run_valid
#print axioms DeltaCheck.repair_correct
#print axioms DeltaCheck.constraint_is_restriction
#print axioms DeltaCheck.filtered_projectable
#print axioms DeltaCheck.projectable_widen
#print axioms DeltaCheck.Core.projectable_of_check
#print axioms DeltaCheck.Core.valid_empty
LEAN
LEAN_PATH="$PWD" "$lean" .axioms.lean
rm -f .axioms.lean
# The translation validator (an executable, not a proof) must also type-check.
LEAN_PATH="$PWD" "$lean" Validate.lean
if grep -n -E '\bsorry\b|\badmit\b|^axiom ' DeltaCheck.lean Core.lean Validate.lean; then exit 1; fi
