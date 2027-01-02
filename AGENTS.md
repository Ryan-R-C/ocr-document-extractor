# AGENTS.md

Short guide for any coding agent working in this repository. The full rules, architecture
and open decisions are in [`CLAUDE.md`](CLAUDE.md); read it before changing code. When the
two disagree, `CLAUDE.md` wins, and whoever notices fixes this file in the same PR.

## Before any task

1. Read [`docs/STATUS.md`](docs/STATUS.md) (current phase, gates, blockers, next step).
   Then read [`.claude/MEMORY.md`](.claude/MEMORY.md) (current step, next step, open PRs
   and their merge order, the owner's decisions taken and pending).
2. Read the part of [`docs/plano.md`](docs/plano.md) the task touches, and the related
   entries in [`docs/decisoes.md`](docs/decisoes.md). These docs are in Portuguese.
3. Propose a short plan (files, decisions, risks, questions) and wait for approval. Do not
   start a new phase before the owner approves the previous gate.

## Commands (verified)

```bash
uv sync                # dev dependencies, without the PaddleOCR extra (what CI installs)
make setup             # uv sync --extra ocr, .env, local API key (.chave-api-local), synthetic ground truth
make lint              # ruff check . && ruff format --check . && mypy app avaliacao tests
make test              # pytest default suite: fakes, SQLite, S3 mocked with moto
make openapi           # regenerate docs/openapi.json after any contract change
make avaliar           # evaluator on the synthetic ground truth with the fake providers
make up / make down    # full stack with Docker Compose (api, worker, postgres, S3, cleanup)
```

`make test-ocr` (real PaddleOCR) and `make test-integracao` (compose postgres and S3) are
opt-in and not part of CI. Tests marked `provider_real` never run by default.

## Non-negotiables

- **Portuguese contract and domain names stay Portuguese.** `tipo_documento`,
  `status_leitura`, `versao_pipeline`, enum values, endpoints, modules and other code
  identifiers match the plan and `docs/openapi.json`. Never translate or rename them.
  Everything else you write (docs, comments, commits, PR text) is in English.
- **No invented values get approved.** A critical field is `APROVADO` only with a legible
  VLM read, anchoring in the classic OCR text and no rule-engine failure; handwritten
  critical fields need two agreeing reads from different models. Anything uncertain goes
  to human review (`REVISAO`).
- **The VLM transcribes, the OCR confirms, the code decides.** Normalisation, validation
  and status are deterministic code. Never feed a validator error back to the model, never
  "fix" digits from a check digit, never tell the re-read the expected value.
- **No personal data** in code, tests, fixtures, logs, error messages, reports, docs or
  commits. Logs mask CPF, names and dates; reports use ids only.
- **Synthetic test data only.** Tests never call a real provider and never use real
  documents; they use generated data and recorded provider responses. The real ground
  truth stays outside git (`gabarito/`, `dados/` and `saidas/` are git-ignored), and its
  holdout partition is never used to tune anything.
- **Never name the client company** the project was built for, anywhere.
- **No secrets in git.** Never commit `.env` or `.chave-api-local`, and keep only key hashes in `API_CHAVES`; configuration goes through `app/config.py`
  and `.env.example` (no real values).
- Only `app/providers/<provider>/` imports a provider SDK. Everything runs on CPU.
- No change of provider, model, prompt or rule goes in if it worsens the escaped error on
  the ground truth.

## Workflow

- One branch per task, one pull request per branch, stacked: each PR starts from the branch
  of the previous open PR and its first line gives the merge order. Never push to `main`;
  never merge (the owner merges). Present a PR only with CI green and no conflict.
- Orchestrator sessions delegate each task to a subagent in its own git worktree under
  `.claude/worktrees/`, and update `.claude/MEMORY.md` at the end of each step. Details in
  the "Session workflow" section of [`CLAUDE.md`](CLAUDE.md).
- Small commits, one deliverable each, in English Conventional Commits:
  `type(scope): summary`.
- Record every decision in `docs/decisoes.md` (date, decision, reason, discarded
  alternative). Ask when a requirement is ambiguous or missing from the plan.
- Check the current documentation and installed version of any external SDK before using
  it.
- When the status changes, update `docs/STATUS.md` in the same commit.

## Definition of done

CI (`.github/workflows/ci.yml`) is green on the pull request: `make lint` and `make test`
pass. Contract changes include the regenerated `docs/openapi.json`; status changes include
`docs/STATUS.md`.
