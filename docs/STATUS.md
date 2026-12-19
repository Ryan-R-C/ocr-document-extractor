# Project status

Updated on 2026-12-18. At most 30 lines; the detail lives in `docs/relatorios/` and `docs/decisoes.md`.

## On main

- Phases 0 to 3 implemented and tested, each with a report in `docs/relatorios/fase-N.md`.
- Gate 1 (baseline with GPT): **not reached**. The implementation is ready; it still has to be measured on the real ground truth with volume.
- Gate 2+3: only the preliminary report (`docs/relatorios/portao-2-3-preliminar.md`), with 6 real images in the tuning partition: 0 escaped errors and 0 hallucinations in 16 approved critical fields, with no statistical value.
- The default tests (fakes, no PaddleOCR) pass; CI runs `make lint` and `make test`.

## Main blocker

The real ground truth has 6 images. The gate needs about 1,400 to 2,000 documents, as `docs/exemplos/exemplo-gabarito/README.md` explains. Without it there is no holdout, no baseline and no `docs/relatorios/portao-2-3.md`.

## Next step

1. Gather the ground truth with volume and split it into tuning and holdout (`uv run gabarito particionar`).
2. Run the Phase 1 baseline and Gate 2+3 on it, and only then ask for the gates to be approved.
3. Phase 4 (provider comparison) only starts after Gate 2+3 is approved.

## Open decisions that block work

- Are "two of three reads without the OCR" enough to approve? Today, no: the field stays in review.
- Multi-page PDF (CTPS), API authentication and the `tipo_documento` enum names in the destination system.
