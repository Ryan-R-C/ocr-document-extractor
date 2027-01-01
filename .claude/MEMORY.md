# Session memory

Plain text, committed. The SessionStart hook prints it; read it before any task and update
it at the end of each plan step, in that step's PR. No personal data, no client name, ids
only. Full rules: CLAUDE.md ("Session workflow").

Updated: 2027-01-01 08:00 UTC

## Where the plan is

- Phases 0 to 3 delivered (docs/relatorios/fase-N.md). Gate 1 not reached; moving on was
  accepted (decision 158).
- Gate 2+3 is blocked on the real ground truth: 6 images today, about 1,400 to 2,000
  documents needed. Phase 4 starts only after the owner approves Gate 2+3.
- Meanwhile: hardening items that need no owner decision, found by read-only planner rounds
  and delivered as small stacked PRs (test first).

## Next step

1. Watch the open stack. After each merge, retarget the next PR to main, check CI and
   conflicts, and update the first line of each description ("N of M still open").
2. Run a new planner round for items that need no owner decision, verify each claim in the
   code, and implement the survivors stacked on top of the open stack.
3. When the ground truth arrives: gabarito validar, particionar, Phase 1 baseline, then the
   Gate 2+3 round. Never tune on the holdout.

## Open PRs (stacked, merge in this order)

1. #54 limpeza survives a database failure (base: main)
2. #55 GET answers 404 for an expired extraction
3. #56 orphaned objects are deleted
4. #57 invariant 6 and 7 guards over every VLM schema and prompt
5. #58 202 when the task is queued but its position cannot be read
6. #59 docs/STATUS.md for 2026-12-31
7. #60 this memory file and the session workflow in CLAUDE.md
8. #61 400 when a PDF's first page cannot be loaded (planner round 4)
9. #62 bounded quality-metric image, so a thin image cannot exhaust memory
10. #63 413 body limit also without Content-Length
11. #64 memory and status after planner round 4

Merged: #48 to #52 (2026-12-31), #53 (2026-12-31 23:05 UTC).
Planner rounds done: 1 to 4. Round 4 found 3 items (#61 to #63); everything else it
checked was already guarded.

## Owner decisions taken (details in docs/decisoes.md)

- 88: asynchronous mode now (202, Postgres queue, worker); unknown or expired id gives 404.
- 101: NAO_VERIFICAVEL on a critical field blocks APROVADO; critical AUSENTE goes to review.
- 150 to 158: extraction failure is 422; plan names stay; artefacts 8h, review cases 30
  days; CRNM/DPRNM and proof of address out until Gate 2+3; one API key per system;
  only the first PDF page; handwritten CTPS contracts informative; Gate 1 skip accepted.
- 159 to 163: API key details.
- Workflow: stacked PRs with the merge order in the description; the owner merges; memory
  in this file; orchestrator plus agent worktrees; compaction after each step.

## Owner decisions pending (listed, never chosen)

- Two of three reads without the OCR: enough to approve? Default today: no (review).
- Need the ground truth with volume: minimum per subtype and UF, initial model, PaddleOCR
  or cloud, capture-flag calibration, Phase 4 providers.
- When the portao verdict is invalid: provider errors, unread erased-field variants,
  tuning/holdout overlap, baseline over other items; pinning the rules date (#51).
- Record the config: segment of versao_pipeline in docs/decisoes.md (#49).
- 13 rule sources still "[confirmar]"; erratum for "0 de 72 variantes" in fase-3.md.
- The worker still processes a queued task past its TTL (#55).
- limpeza: restart policy in compose and alerting on repeated failures (#54).
- Test isolation: how broad the Settings env removal is; proxy and DNS (#53).
- Orphan cleanup when the database cannot answer; shared per-id prefix (#56).
- Amend decision 88 for a 202 without posicao_fila; same guard for the GET? (#58)
- Fixed list of closed lists in the schema test (#57).
- qualidade_proporcao_max default 20 (about 420 MB worst case) or lower; the new setting
  resets the versao_pipeline config hash; thin images with content still reach the VLM;
  NaN in captura for 1-px-wide images (#62).
- PaddleOCR timeout leaves the executor thread running; cost of requeued attempts is only
  logged, never stored (planner round 4).
- Trama spec approval once the tag exists. #60 changes CLAUDE.md, so its hash in
  docs/spec/02-rules.md changed with it.

## Standing rules for sessions

- Never merge, force-push, rewrite history, tag, delete branches, or change the
  repository's visibility, default branch or settings. The repository may be recreated to
  drop old commits: do not rewrite history.
- Never print or quote real document values (terminal, commit, PR or reply).
- At most two subagents at a time; one small PR per item; no new dependency without the
  owner's OK; CI green and no conflict before presenting a PR.
- End of a work window: refresh docs/STATUS.md in a stacked PR and report to the owner in
  Portuguese.
- docs/decisoes.md, docs/plano.md and CLAUDE.md feed the Trama spec: a change there updates
  its sha256 in docs/spec/02-rules.md in the same commit and reopens the spec gate.
