# Decisions

- Integrate with the TLC 1.8 API. Its `FastTool` exposes initial states, action-specific successors, and invariant evaluation. Use a separate stock TLC process as the traversal oracle. The shared parser and evaluator limit independence and make an additional graph-level reference valuable.
- Keep verification to configured finite safety with exact state equality. No fingerprints are accepted as the sole evidence for equality.
- Record contributor credit in the repository as requested. Research authorship and remote repository permissions are separate.
