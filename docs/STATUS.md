# Project status

Updated on 2026-12-31 from GitHub. At most 30 lines; the detail lives in `docs/relatorios/` and `docs/decisoes.md`.

## On main

- Phases 0 to 3 implemented and tested, each with a report in `docs/relatorios/fase-N.md`.
- Gate 1 (baseline with GPT): **not reached**. Moving on to Phases 2 and 3 this way was accepted (decision 158); the baseline runs on the real ground truth before the Gate 2+3 round.
- Gate 2+3: only the preliminary report (`docs/relatorios/portao-2-3-preliminar.md`), with 6 real images in the tuning partition: 0 escaped errors and 0 hallucinations in 16 approved critical fields, with no statistical value.
- API with one key per system (`X-API-Key`; decisions 154 and 159 to 163) and review cases expiring after 30 days (decision 151).
- Merged: #26 to #35 (2026-12-24/25), #40 and #43 (2026-12-30, also bringing #36 to #39 and #41 to `main`), #44 and #47 (2026-12-30; #47 brought #45 and #46). On `main` now: CSV import refuses malformed files without a traceback, the erased-field read count with its portão warning, `gabarito validar` content checks. CI on `main` is green. Open, stacked, merge in order: #48 (CSV doubled quotes), #49 (`versao_pipeline` carries a hash of every setting that changes the result), #50 (`comparar` shows the full pipeline), #51 (item ids per run, population warnings), then the invariant-10 sweep of every evaluator output.

## Main blocker

The real ground truth has 6 images. The gate needs about 1,400 to 2,000 documents, as `docs/exemplos/exemplo-gabarito/README.md` explains. Without it there is no holdout, no baseline and no `docs/relatorios/portao-2-3.md`.

## Next step

1. Gather the ground truth with volume, check it with `uv run gabarito validar` and split it into tuning and holdout (`uv run gabarito particionar`).
2. Run the Phase 1 baseline and Gate 2+3 on it, and only then ask for the gates to be approved.
3. Phase 4 (provider comparison) only starts after Gate 2+3 is approved.

## Open decisions that block work

- Are "two of three reads without the OCR" enough to approve? Today, no: the field stays in review.
- Depend on the ground truth with volume: minimum number per subtype and UF, initial model, PaddleOCR or cloud, calibration of the capture flags and the Phase 4 providers. Also listed in the PR descriptions: when the portão verdict becomes invalid (provider errors, unread erased-field variants, tuning/holdout overlap); recording the `config:` segment of `versao_pipeline` in `docs/decisoes.md`; 13 rule sources still "[confirmar]"; an erratum for the "0 de 72 variantes" in `docs/relatorios/fase-3.md`.

## Trama

- Adopted on 2026-12-23 (#8 on a side branch, brought to `main` by #11). Once the first release tag exists in the trama repository, the owner approves the spec with `/trama-agent:approve spec docs/spec/02-rules.md`.
