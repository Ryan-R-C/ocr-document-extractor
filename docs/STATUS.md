# Project status

Updated on 2026-12-25 from GitHub. At most 30 lines; the detail lives in `docs/relatorios/` and `docs/decisoes.md`.

## On main

- Phases 0 to 3 implemented and tested, each with a report in `docs/relatorios/fase-N.md`.
- Gate 1 (baseline with GPT): **not reached**. Moving on to Phases 2 and 3 this way was accepted (decision 158); the baseline runs on the real ground truth before the Gate 2+3 round.
- Gate 2+3: only the preliminary report (`docs/relatorios/portao-2-3-preliminar.md`), with 6 real images in the tuning partition: 0 escaped errors and 0 hallucinations in 16 approved critical fields, with no statistical value.
- API with one key per system (`X-API-Key`; decisions 154 and 159 to 163) and review cases expiring after 30 days (decision 151).
- Merged on 2026-12-24: 404 for an over-long extraction id (#26), bounded 401 log path (#27), cost of unusable provider responses (#28), masking of a CPF or date glued to a letter (#29, #30), invariant 1 pinned for every critical field (#31), portão verdict invalid for a budget-cut or wrong-partition holdout (#32, #34), rule metadata guard (#33). CI on `main` is green. Open, stacked: rule boundary tests (#35); next, a CSV re-import that keeps assigned partitions and manifest errors without field values.

## Main blocker

The real ground truth has 6 images. The gate needs about 1,400 to 2,000 documents, as `docs/exemplos/exemplo-gabarito/README.md` explains. Without it there is no holdout, no baseline and no `docs/relatorios/portao-2-3.md`.

## Next step

1. Gather the ground truth with volume and split it into tuning and holdout (`uv run gabarito particionar`).
2. Run the Phase 1 baseline and Gate 2+3 on it, and only then ask for the gates to be approved.
3. Phase 4 (provider comparison) only starts after Gate 2+3 is approved.

## Open decisions that block work

- Are "two of three reads without the OCR" enough to approve? Today, no: the field stays in review.
- Depend on the ground truth with volume: minimum number per subtype and UF, initial model, PaddleOCR or cloud, calibration of the capture flags and the Phase 4 providers. Also listed in the 2026-12-24 PR descriptions: should provider errors invalidate the portão verdict; 13 rule sources still "[confirmar]".

## Trama

- Adopted on 2026-12-23 (#8 on a side branch, brought to `main` by #11). Once the first release tag exists in the trama repository, the owner approves the spec with `/trama-agent:approve spec docs/spec/02-rules.md`.
