# Extraction and validation of employee-onboarding documents

HTTP service that receives the image (base64) of an employee-onboarding document with its declared type, identifies the subtype, extracts the fields and validates each value within the document itself, returning fields and statuses.

- Full plan, the source of truth for requirements: `docs/plano.md`
- Prompt for each phase: `docs/prompts-por-fase.md`
- Decisions made during development: `docs/decisoes.md`
- Phase and gate reports: `docs/relatorios/`
- Today's status (phase, gates, blockers and next step): `docs/STATUS.md`, at most 30 lines. Read it before any task.
- Session memory (current plan step, next step, open PRs with their merge order, the owner's decisions taken and pending): `.claude/MEMORY.md`. Read it before any task and update it at the end of each step (see "Session workflow").
- Short summary for any coding agent: `AGENTS.md`. This file holds the full rules; when a command or rule changes here, update `AGENTS.md` in the same commit.

**What drives every decision:** on critical fields, drive the escaped error close to zero, even if that sends more cases to review. An invented value that gets approved is the worst possible outcome; one more case in review is acceptable.

**Out of scope** (do not implement, not even "as a bonus"): image capture, biometrics and face matching, cross-checking between documents (that belongs to the matching stage), lookups in external databases such as the CPF status at the Federal Revenue Service (Receita Federal).

## Invariants — never violate

IDs (INV-01 to INV-12), reasons and the tests that check each one: [`docs/rules/01-invariants.md`](docs/rules/01-invariants.md). This list stays the source.

1. No critical field is approved without three conditions: a VLM read with `LEGIVEL`, anchoring in the second reader (classic OCR) and validation with no failure in the rule engine. A handwritten critical field requires two reads from different models that agree; without that, review.
2. The VLM transcribes, the OCR confirms and the code decides. Normalisation, validation and status are deterministic code, never model output.
3. Never send the validator's error back to the model asking for a correction: that fabricates a number that passes the check digit.
4. Never correct digits from the check digit.
5. The targeted re-read never tells the model the expected value or the previous reads. At most one re-read per field.
6. Schemas sent to the VLM: no `pattern`, `format` or `enum` on value fields; every closed list has the `NAO_IDENTIFICADO` option; no reasoning field inside the JSON.
7. Prompts without examples containing realistic data.
8. The core knows no providers: only `app/providers/<provider>/` imports a provider SDK. Rules, schemas and decision do not depend on a provider.
9. Everything runs on CPU. No dependency that requires a GPU.
10. Logs, error messages and reports without personal data: CPF, names and dates masked; only ids.
11. Tests never call a real provider nor use real documents or real personal data. Fixtures with synthetic data (generated CPF, synthetic images) and recorded provider responses. Real calls only in marked tests (`@pytest.mark.provider_real`) and in the evaluator.
12. No change of provider, model, prompt or rule goes in if it worsens the escaped error on the ground truth. The holdout partition of the ground truth is never used to tune anything.

## Architecture

```
POST /v1/extracoes
  → preprocessing (CPU) ──────── rejected ───────→ 422 with reason
  → visual read (VLM)  ∥  text read (classic OCR)
  → anchoring + check digits ── failed ──→ targeted re-read (crop + escalation model)
  → rule engine
  → decision: APROVADO | REVISAO | 422
  → 200 response + audit package (with TTL) + review case (when there is one)
```

The same flow runs in production and in the evaluator over the ground truth. The pipeline is a function independent of FastAPI. In production it runs in asynchronous mode: `POST /v1/extracoes/assincronas` answers 202 and enqueues (Postgres), the `trabalhador` (worker) processes with concurrency equal to the OCR instances, and `GET /v1/extracoes/{id}` returns the result. The synchronous `POST /v1/extracoes` exists for local use and is off by default (`EXTRACAO_SINCRONA`).

Each provider is an adapter swapped by configuration, behind three interfaces (`Protocol`) in `app/providers/interfaces.py`:

| Interface | Delivers | Initial adapter |
|---|---|---|
| `LeitorVisual` | subtype, UF, model, side and transcription of the fields in the subtype's schema | OpenAI |
| `LeitorTexto` | words with box, confidence and id | PaddleOCR on CPU |
| `Localizador` | box of each field, to crop and re-read | boxes from the classic OCR |

Proposed layout:

```
app/
  api/            FastAPI routes, contract models, mapping of errors to HTTP
  core/           pipeline.py, ancoragem.py, releitura.py, decisao.py
  preprocess/     decoding, PDF/HEIC, orientation, cropping, quality metrics
  providers/      interfaces.py, openai/, paddleocr/, fake/ (deterministic, for tests)
  schemas/        declarative definition of the fields per subtype → JSON schemas
  prompts/        versioned prompts (the hash goes into versao_pipeline)
  regras/         rule engine; tabelas/ with IBGE, issuing bodies and CBO
  armazenamento/  Postgres (metadata), S3 (artefacts), TTL and cleanup
  config.py       pydantic-settings reading .env
  logs.py         structured logs with masking of personal data
  servico.py      cache → pipeline → response → audit (outside FastAPI)
  montagem.py     composition root (configuration → providers → pipeline)
avaliacao/        evaluator CLI, ground truth, split, stratification, erased field, metrics and reports
tests/
docs/
```

## Stack

From the plan: Python, FastAPI, Pydantic, OpenCV, Pillow, PyMuPDF, PaddleOCR, validate-docbr, PostgreSQL, S3-compatible storage, Docker containers scaling horizontally.

Adopted (see `docs/decisoes.md`): Python 3.12, uv, pydantic-settings, SQLAlchemy 2 + Alembic, structlog, pypdfium2 (instead of PyMuPDF, which is AGPL), pillow-heif (HEIC), RustFS as local S3 (the MinIO image left Docker Hub), pytest, moto, ruff, mypy; in Phase 1, OpenCV (preprocessing) and the `openai` 3.x SDK (Responses API); in Phase 2, PaddleOCR 3.x + PaddlePaddle 3.x on CPU (`ocr` extra), which swaps `opencv-python-headless` for the `opencv-contrib-python` required by PaddleX; in Phase 3, validate-docbr 2.0.1 (check digits).

## Conventions

- Contract and domain names in Portuguese, identical to the plan (`tipo_documento`, `status_leitura`, `versao_pipeline`…). This covers code identifiers, JSON fields, enum values, endpoints and module names. Do not translate or rename them: the plan is the contract the integration was specified against, the names are pinned by `docs/openapi.json` and the contract test, and the ground-truth files and evaluation reports use the same names.
- Everything else is written in English: documentation, comments, commit messages and PR text. Portuguese prose that already exists (most of `docs/`, older comments) may stay until someone translates it on purpose; do not mix bulk translation into functional changes.
- All configuration goes through `app/config.py`. Thresholds, prices per model, exchange rate, model names and concurrency limits are configuration, never constants in the code.
- The fields of each subtype come from a single declarative definition (name, critical or informative, expected labels, printed or handwritten, value type, normaliser). Schema, decision and evaluation read from it.
- Every rule has an id, version, validity period, source and tests at the boundaries.
- `versao_pipeline` identifies provider, model, prompt hash, schema version and rule version: any result must be reproducible from it.

## How to work

- The project moves in phases with gates (`docs/prompts-por-fase.md`). Do not start the next phase until I approve the gate.
- Before coding: read the part of the plan named in the phase, propose a short plan (files, decisions, risks, questions) and wait for approval.
- External APIs and libraries change. Before using OpenAI, PaddleOCR, validate-docbr or any SDK, check the current documentation and the installed version; do not trust memory. Without access to check, ask.
- Requirement ambiguous or missing from the plan: ask. Every decision made goes into `docs/decisoes.md` (date, decision, reason, discarded alternative).
- One branch per task and a pull request for it, stacked as "Session workflow" describes. Never push to `main` and never merge: the owner merges.
- Small commits, one deliverable per commit, with tests, lint and types passing. Commit messages in English, Conventional Commits: `type(scope): summary` (for example `fix(ancoragem): ...`, `docs: ...`).
- At the end of each phase: `docs/relatorios/fase-N.md` with what was delivered, gate metrics, deviations from the plan and pending items. Then stop.
- When the status changes (phase delivered, gate approved or not, new blocker), update `docs/STATUS.md` in the same commit.
- Never write real personal data to a versioned file: not in tests, not in reports, not in `docs/`. Real documents and the real ground truth stay outside git, in `gabarito/`; in reports, only ids.
- Never name the client company the project was built for, in any file, commit or PR.
- CI (`.github/workflows/ci.yml`) runs `make lint` and `make test`; do not commit with it red. A task is done when CI is green.

## Session workflow

- **Memory.** `.claude/MEMORY.md` is plain text and committed, because a cloud session loses whatever is not in the repository. The SessionStart hook prints it with `docs/STATUS.md`. Read it before any task; update it at the end of each plan step, in that step's PR. It follows the rules of every versioned file: no personal data, no client name, ids only.
- **Orchestrator and agent worktrees.** The main session coordinates and reviews; it delegates each task to a subagent in its own git worktree under `.claude/worktrees/` (git-ignored), one worktree and one branch per task. Roles: planner (read-only; lists the next items that need no owner decision, checked against the code), implementer (test first, one small deliverable), reviewer (reads the diff against this file). At most two subagents at a time. Before pushing, the orchestrator reads each branch's diff and runs lint and the tests. Never use a bare `git stash`: the stash is shared by every worktree.
- **Stacked PRs.** Each new PR starts from the branch of the previous PR still open (the first one from `main`). The first line of its description gives its place in the stack and the merge order ("2 of 3 still open … merge in order: #N, #M, #P"). Branches are not deleted on merge, so right after the owner merges a PR, retarget the next one to `main` and check its CI and conflicts again; a PR merged into an old base branch gets a rescue PR. Present a PR for merge only when CI is green and it has no conflict with its base.
- **Owner decisions** are listed in the PR description and in `.claude/MEMORY.md`, never chosen by a session.
- **Compaction.** At the end of each plan step (PR open, `.claude/MEMORY.md` updated), compact the session with a summary focused on the next step. `/compact` is typed by the owner, so the session says when it is ready; an automatic compaction loses nothing, because the memory file and the hook bring the state back.
- **Language.** Code, docs, commits and PRs in English (see "Conventions"); the conversation with the owner is in Portuguese.

## Commands

Update this section as commands come to exist.

- `make setup`: dependencies, `.env` from `.env.example`, the local API key and the synthetic demo ground truth
- `make up` / `make down`: api, worker, postgres, s3 (RustFS) and the cleanup job via Docker Compose; the `preparar` service applies the migrations and configures the bucket
- `uv run trabalhador`: processes the queue of the asynchronous mode (scales with more containers)
- `make setup` installs the `ocr` extra (PaddleOCR); the weights come from Hugging Face on first use, or are already in the Docker image
- `make test`: tests without external dependencies (fakes, SQLite, S3 mocked with moto)
- `make test-ocr`: the test that runs PaddleOCR for real (marker `ocr_real`)
- `make test-integracao`: tests against the postgres and the s3 from compose
- `make lint`: ruff, formatting and mypy
- `make openapi`: regenerates `docs/openapi.json`; the contract test fails if it diverges
- `make avaliar CONFIG=<file> PARTICAO=ajuste MODO=padrao|flex|batch`: the default runs the synthetic ground truth with the fakes; OpenAI runs in `avaliacao/configs/openai-*.toml`
- `make comparar RELATORIOS="<a>/relatorio.json <b>/relatorio.json"`: runs side by side (design, model, effort)
- `uv run portao --ajuste <relatorio.json> [--holdout <relatorio.json>] [--baseline <relatorio.json> ...] --saida <file.md>`: draft of the Gate 2+3 report from the runs (only reads the JSON)
- `uv run gabarito {sintetico,modelo,importar-csv,particionar,validar,estratificar,apagar-campos}`: see `docs/gabarito.md`; templates to fill in and instructions in `docs/modelo-gabarito/`
- `uv run limpeza [--loop]`: TTL cleanup job
- `uv run medir-ocr --imagens <dir> [--limite N]`: PaddleOCR time and memory per image (run in the container)
- `uv run revisao exportar|importar`: review cases out for human checking and back into the ground truth (see `docs/gabarito.md`)
- `uv run tabelas municipios [--arquivo]` / `uv run tabelas cbo --arquivo`: updates the rule tables (`app/regras/tabelas/fontes.toml`)
- `uv run chave-api gerar --sistema NAME`: API key for a system that calls the service (header `X-API-Key`); shows the key only once, plus the entry with the hash for `API_CHAVES`. `make setup` runs `uv run chave-api local`, which creates the key of the `local` system in `.chave-api-local` (outside git) if `.env` has none

## Open decisions — do not decide alone

From the plan:
- ~~Exact names of the `tipo_documento` enum and of the fields the destination system uses~~: resolved on 2026-12-18, the plan's Portuguese names stay until the owner of the destination system sends the list (decision 153).
- ~~HTTP code for extraction failure~~: resolved on 2026-12-18, 422, configurable in `HTTP_STATUS_FALHA_EXTRACAO` (decision 150).
- ~~Maximum response time accepted by the caller, which decides whether the asynchronous mode goes in now~~: resolved on 2026-11-12, the asynchronous mode goes in now (decision 88).
- Initial model: gpt-6.1-terra, to be confirmed by the baseline.
- Text reader: PaddleOCR on CPU or a cloud service, decided by the anchoring rate on the ground truth.
- ~~Default TTL of the artefacts and who accesses the review cases~~: resolved on 2026-12-18, artefacts 8h; review cases 30 days, accessed only by reviewers (decision 151).
- Size of the ground truth and minimum number of examples per subtype and UF.

Raised while preparing the repository:
- Where the ground truth is and in what format: importer CSV (`docs/exemplos/exemplo-gabarito/`) + images, outside git in `gabarito/`; first batch with 6 images on 2026-11-28 (decisions 129 to 133). Volume is missing: about 1,400 to 2,000 documents for the gate, depending on the rate of approved critical fields per document (see `docs/exemplos/exemplo-gabarito/README.md`).
- ~~Does `NAO_VERIFICAVEL` on a critical field block `APROVADO`?~~: resolved on 2026-11-12, it blocks (configurable); every RG outside SP goes to review (decision 101).
- ~~Handwritten contracts in the paper CTPS: critical or informative?~~: resolved on 2026-12-18, informative (decision 156).
- ~~Critical field `AUSENTE`: 422 or review?~~: resolved on 2026-11-12, review, configurable in `CRITICO_AUSENTE` (decision 101).
- In the re-read, is "two of three reads agree" without the OCR among them (main VLM + escalation) enough to approve? The adopted default is no: the field stays in review, to respect "no value approved without appearing in both reads".
- ~~Multi-page PDF (CTPS)~~: resolved on 2026-12-18, only the first page for now (decisions 11 and 155).
- ~~API authentication~~: resolved on 2026-12-18, one API key for each system that calls the service (decision 154).
- ~~PyMuPDF is AGPL~~: resolved in Phase 0 with pypdfium2.
- ~~Scope of CRNM/DPRNM, proof of address and proof of registration status~~: resolved on 2026-12-18, CRNM/DPRNM and proof of address are out until Gate 2+3; proof of registration status is `CPF_COMPROVANTE` (decision 152).
- Depend on the ground truth with volume: minimum number per subtype and UF, "two of three without the OCR", initial model, PaddleOCR or cloud, calibration of the capture flags and the Phase 4 providers (decision 158 records that Gate 1 "not reached" was accepted and that the Phase 1 baseline runs before the Gate 2+3 round).

## Trama (trama-agent plugin)

This repository adopted Trama in `ADOPTION` mode (`.trama/config.toml`). With the `trama-agent` plugin, the entry skill `using-trama` runs at the start of each session, reads the state and calls the skill for the current step.

- **Install:** when you trust the folder, Claude Code offers the plugin declared in `.claude/settings.json`. By hand: `/plugin marketplace add Ryan-R-C/trama#trama-agent-v0.1.0` (the same ref as `.claude/settings.json`; Claude Code refuses another one) and `/plugin install trama-agent@trama`. The skills call `uv run trama`, so the CLI must be on the PATH: `uv tool install "git+https://github.com/Ryan-R-C/trama@trama-agent-v0.1.0#subdirectory=tools/trama"`, the same version as the plugin. It only works once the tag `trama-agent-v0.1.0`, which pins the plugin version, exists in the trama repository.
- **Gates:** only the owner types `/trama-agent:approve spec docs/spec/02-rules.md` and `/trama-agent:approve plan <plan>`. No session runs `trama approve` or edits `.trama/approvals/`.
- **Sources:** rules in `CLAUDE.md`, `docs/decisoes.md` and `docs/plano.md`, indexed with their hashes in `docs/spec/02-rules.md`. Plan: `docs/plano.md` (phases and gates), with the status in `docs/STATUS.md`. Changed a rule? Update its hash in the same commit; that reopens the spec gate.
- **Plan:** when Trama calls `trama-agent:plan`, turn only the next piece of the project plan into tasks in `docs/plans/`. Do not replan the project.
- **Implement:** a task, or a card in Approved or In Progress, is implemented as "How to work" above says: one task per branch, test first, PR without merge. No phase starts before the previous gate is approved. Do not use `trama-agent:implement`, which generates Python skeletons in the Trama scaffold format.
- **Architecture:** ADR `docs/adr/0001` points to the decisions that already exist; do not call `trama-agent:architecture` to redesign.
- **Without the CLI:** if `uv run trama` fails (CLI not installed), follow this `CLAUDE.md` as before and tell the owner. Never treat a gate as approved.
- **Review:** `make lint` and `make test`; an open decision stops the work and becomes a question; then `trama-agent:review <ID>` writes `docs/reviews/<ID>.md`.

## Branch names

- Name every branch in English, as `<type>/<short-description>` in lowercase kebab-case: `feat/spec-index`, `fix/lost-queue-reservation`, `docs/rule-traceability`.
- Types: `feat`, `fix`, `docs`, `test`, `refactor`, `chore`, `ci`, `style`, and `swarm` for parallel swarm tasks.
- A stage or roadmap task goes in the description, after the type: `feat/stage-04-presidio-anonymizer`, `feat/t-11-trama-plan`.
- No Portuguese words, no generated names such as `claude/modest-shannon-m98ybh`, and no bare numbers such as `pr-8`. If a tool creates a branch with such a name, rename it before the first push (`git branch -m <new-name>`).
