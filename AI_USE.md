# AI use (rule 14)

- Claude Code (Anthropic) as the lead engineer/integrator: architecture, contracts, localization
  maths, reviews; Sonnet sub-agents implemented bounded modules against tests in separate git worktrees.
- ChatGPT (OpenAI) for hardware price/datasheet research drafts and an earlier fixed-scanner
  prototype (v0.3.1), used as the measured baseline the current system must beat.
- Every number in the write-up comes from a stored run artifact; every point in an output PLY is
  traceable to a signed simulator measurement (see `audit/`).
