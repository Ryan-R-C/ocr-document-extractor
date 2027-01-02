# Project status

Updated on 2027-01-01 from GitHub. At most 30 lines; the detail lives in `docs/relatorios/` and `docs/decisoes.md`.

## On main

- Phases 0 to 3 implemented and tested, each with a report in `docs/relatorios/fase-N.md`.
- Gate 1 (baseline with GPT): **not reached**. Moving on to Phases 2 and 3 this way was accepted (decision 158); the baseline runs on the real ground truth before the Gate 2+3 round.
- Gate 2+3: only the preliminary report (`docs/relatorios/portao-2-3-preliminar.md`), with 6 real images in the tuning partition: 0 escaped errors and 0 hallucinations in 16 approved critical fields, with no statistical value.
- API with one key per system (`X-API-Key`; decisions 154 and 159 to 163) and review cases expiring after 30 days (decision 151).
- Merged: #26 to #35 (2026-12-24/25), #36 to #47 (2026-12-30) and #48 to #53 (2026-12-31). On `main` now, among others: `versao_pipeline` hashes every result-changing setting, each run records its item ids, every evaluator output is swept for ground-truth values, and unmarked tests cannot reach the network or provider keys. CI on `main` is green. Open, stacked, merge in order: #54 (`limpeza` survives a database failure), #55 (404 for an expired extraction), #56 (orphaned objects deleted), #57 (invariant 6 and 7 guards), #58 (202 when the queue position cannot be read), #59 (status), #60 (session memory `.claude/MEMORY.md` and workflow), #61 (400 for an unreadable PDF page), #62 (bounded quality-metric image), #63 (413 also without Content-Length), then this status update.

## Main blocker

The real ground truth has 6 images. The gate needs about 1,400 to 2,000 documents, as `docs/exemplos/exemplo-gabarito/README.md` explains. Without it there is no holdout, no baseline and no `docs/relatorios/portao-2-3.md`.

## Next step

1. Gather the ground truth with volume, check it with `uv run gabarito validar` and split it into tuning and holdout (`uv run gabarito particionar`).
2. Run the Phase 1 baseline and Gate 2+3 on it, and only then ask for the gates to be approved.
3. Phase 4 (provider comparison) only starts after Gate 2+3 is approved.

## Open decisions that block work

- Are "two of three reads without the OCR" enough to approve? Today, no: the field stays in review.
- Depend on the ground truth with volume: minimum number per subtype and UF, initial model, PaddleOCR or cloud, calibration of the capture flags and the Phase 4 providers. Also listed in the PR descriptions: when the portão verdict becomes invalid (provider errors, unread erased-field variants, tuning/holdout overlap); recording the `config:` segment of `versao_pipeline` in `docs/decisoes.md`; 13 rule sources still "[confirmar]"; an erratum for the "0 de 72 variantes" in `docs/relatorios/fase-3.md`. Raised on 2026-12-31: the worker still processes a queued task past its TTL; `restart:` and alerting for the `limpeza` job; amending decision 88 for a 202 without `posicao_fila`; the default and cache effect of `qualidade_proporcao_max` (#62). Full list in `.claude/MEMORY.md`.

## Trama

- Adopted on 2026-12-23 (#8 on a side branch, brought to `main` by #11). Once the first release tag exists in the trama repository, the owner approves the spec with `/trama-agent:approve spec docs/spec/02-rules.md`.
