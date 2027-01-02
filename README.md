# OCR document extractor

![Extraction pipeline step by step: request with image and declared type; CPU preprocessing with quality gates that reject with 422; a vision read and a PaddleOCR read in parallel; anchoring in the OCR text and check digits that are checked, never corrected; a targeted re-read where 2 of 3 reads must agree with OCR among them; a rules engine that decides approved, human review or 422 rejected; and a response with per-field status, pipeline version and an audit record](docs/assets/cover.png)

HTTP service that reads Brazilian employee-onboarding documents (ID cards, driver's
licences, CPF cards, work booklets). It receives a document image in base64 together
with the declared document type, identifies the subtype, extracts the fields and
validates each value **within the document itself**, returning every field with a read
status, a validation status and the reasons when it is not clean.

The guiding rule: on critical fields, an invented value that gets approved is the worst
possible outcome, while one more case in human review is acceptable. So:

- a **vision LLM transcribes** the fields,
- a **classic OCR engine confirms** them (every value must be anchored in the OCR text),
- **deterministic code decides** (normalisation, check digits, rules and status are code,
  never model output),
- anything uncertain goes to **human review** (`REVISAO`) instead of being approved.

Out of scope: image capture, biometrics and face matching, cross-checking between
documents, and lookups in external databases.

> **Language note.** The API contract and the domain vocabulary are in Portuguese on
> purpose (`tipo_documento`, `status_leitura`, `versao_pipeline`, enum values, endpoint
> paths, module names). They are identical to the project plan the integration was
> specified against, so they are not translated. Most project docs in `docs/` are also
> still in Portuguese.

## Supported documents

| `tipo_documento` (declared) | Subtypes the service identifies |
|---|---|
| `IDENTITY_DOCUMENT` | `RG_ANTIGO` (older RG), `RG_2018_2022`, `CIN` (new national ID), `CNH` (driver's licence) |
| `CPF` | `CPF_CARTAO`, `CPF_COMPROVANTE`, `CPF_DIGITAL` |
| `CTPS` | `CTPS_FISICA` (paper work booklet), `CTPS_DIGITAL` |

Accepted file formats: JPEG, PNG, WebP, HEIC and PDF (first page). Each subtype has
critical fields (they decide between `APROVADO`, `REVISAO` and 422) and informative fields
(returned with a status, never blocking). The single declarative definition of fields per
subtype lives in `app/schemas/campos.py`.

## API

| Method and path | What it does |
|---|---|
| `POST /v1/extracoes/assincronas` | Queues an extraction and answers `202` right away, with a `Location` header (production mode) |
| `GET /v1/extracoes/{id_processamento}` | Returns `202` while queued or processing, then the same body and HTTP code as the synchronous call |
| `POST /v1/extracoes` | Synchronous extraction, for local use; off by default (`EXTRACAO_SINCRONA`) |
| `GET /health` | Database and object storage health, plus the current `versao_pipeline` |

The full contract is in [`docs/openapi.json`](docs/openapi.json) (regenerated with
`make openapi`; a contract test fails if it drifts). When the service runs, FastAPI also
serves it at `/docs`.

Request:

```json
{
  "tipo_documento": "IDENTITY_DOCUMENT",
  "imagem_base64": "<JPEG, PNG, WebP, HEIC or PDF>",
  "id_externo": "optional, for tracing"
}
```

Response `200` (fields approved or sent to review; values below are synthetic):

```json
{
  "id_processamento": "9b1c...",
  "status": "REVISAO",
  "documento": { "subtipo": "RG_ANTIGO", "uf": "SP", "lado": "VERSO" },
  "campos": {
    "cpf": {
      "valor": "123.456.789-09",
      "valor_normalizado": "12345678909",
      "status_leitura": "LEGIVEL",
      "status_validacao": "VALIDO",
      "motivos": []
    },
    "data_expedicao": {
      "valor": "12/03/2O15",
      "valor_normalizado": null,
      "status_leitura": "PARCIAL",
      "status_validacao": "NAO_VERIFICAVEL",
      "motivos": ["LEITURAS_DIVERGENTES"]
    }
  },
  "sinalizacoes": ["COPIA_REPROGRAFICA"],
  "versao_pipeline": "1.0.0+openai:<model>+regras:1.0"
}
```

- `status`: `APROVADO` only when every critical field is legible, anchored in the OCR
  text and valid; otherwise `REVISAO`.
- `status_leitura`: `LEGIVEL`, `PARCIAL`, `ILEGIVEL`, `AUSENTE`.
- `status_validacao`: `VALIDO`, `INVALIDO`, `SUSPEITO`, `NAO_VERIFICAVEL`.
- `sinalizacoes` are policy flags (photocopy, screenshot, expired document…): they inform
  and never block.
- `versao_pipeline` records provider, model, prompt hash, schema version and rule version,
  so any result can be reproduced. It ends with `config:<hash>`, a short hash of every
  other setting that can change a result, so a configuration change never reuses a cached
  result.

Errors always carry `id_processamento`, an `erro` code, a list of `motivos` and an
`acao_sugerida`:

| HTTP | When | Example reasons |
|---|---|---|
| 401 | Missing or invalid API key (checked before size and validation) | `CHAVE_API_AUSENTE`, `CHAVE_API_INVALIDA` |
| 400 | Malformed request | `BASE64_INVALIDO`, `TIPO_DESCONHECIDO`, `FORMATO_NAO_SUPORTADO` |
| 404 | Unknown or expired id; synchronous mode off | `EXTRACAO_NAO_ENCONTRADA`, `MODO_SINCRONO_DESLIGADO` |
| 413 | File over the size limit | `ARQUIVO_GRANDE_DEMAIS` |
| 422 (configurable) | Valid image, but the critical fields cannot be extracted | `NENHUM_DOCUMENTO`, `TIPO_DIVERGENTE`, `LADO_SEM_DADOS`, `IMAGEM_DESFOCADA`, `REFLEXO_EXCESSIVO`, `CAMPO_CRITICO_ILEGIVEL` |
| 502 / 504 | Provider failed or timed out after retries and fallback | `PROVIDER_INDISPONIVEL`, `TEMPO_ESGOTADO` |

Every `/v1` route needs an API key in the `X-API-Key` header, one key per calling system.
The configuration (`API_CHAVES`) keeps only the sha256 of each key; create one with
`uv run chave-api gerar --sistema NAME`, which shows the key once. `/health` stays open,
and the OpenAPI docs are open only while `API_DOCUMENTACAO_ABERTA=true` (prefer `false` in
production). `API_AUTENTICACAO=false` is for development only.

## Architecture

```
POST /v1/extracoes[/assincronas]
  → preprocessing (CPU) ─────── rejected ──────→ 422 with reason
  → visual read (VLM)  ∥  text read (classic OCR)
  → anchoring + check digits ── failed ────────→ targeted re-read (crop + escalation model)
  → rule engine
  → decision: APROVADO | REVISAO | 422
  → 200 response + audit package (with TTL) + review case (when needed)
```

- The pipeline is a plain function, independent of FastAPI; the same flow runs in
  production and in the evaluator over the ground-truth set.
- In production the service runs asynchronously: the API enqueues in PostgreSQL and the
  `trabalhador` (worker) processes the queue; scale it with more containers.
- Providers sit behind three interfaces in `app/providers/interfaces.py` and are chosen by
  configuration: `LeitorVisual` (OpenAI vision model), `LeitorTexto` (PaddleOCR on CPU) and
  `Localizador` (field boxes from the OCR, used to crop and re-read). Deterministic `fake`
  providers with recorded responses are used in tests. Only `app/providers/<provider>/`
  imports a provider SDK.
- Everything runs on CPU; no dependency needs a GPU.
- Audit artefacts go to S3-compatible storage with a TTL enforced by a cleanup job; logs
  and errors mask personal data. Objects a failed write leaves with no database row are
  deleted at once, since the cleanup job only finds what the database points to.

![Production architecture: the client calls POST /v1/extracoes/assincronas with an X-API-Key and gets 202 with a Location, then polls GET /v1/extracoes/{id}; the API enqueues in PostgreSQL, a worker runs preprocessing, the vision reader (OpenAI) and the text reader (PaddleOCR) in parallel, anchoring and re-read, and the rule engine and decision, stores the result and writes the audit package (TTL 8 h) and review cases (TTL 30 d) to S3](docs/assets/architecture.png)

![When a document is approved: all critical fields AUSENTE gives 422 LADO_SEM_DADOS, any ILEGIVEL gives 422 CAMPO_CRITICO_ILEGIVEL, any AUSENTE with others read gives REVISAO (or 422 if configured); then each critical field needs a LEGIVEL read, a normalised value, anchoring in the OCR text (two agreeing reads for handwriting), VALIDO from the rule engine and an implemented rule, or the document goes to REVISAO](docs/assets/decision.png)

The same flows as text, with the queue states: [`docs/architecture/async-and-decision.md`](docs/architecture/async-and-decision.md). The invariants with their IDs and tests: [`docs/rules/01-invariants.md`](docs/rules/01-invariants.md).

```
app/
  api/            FastAPI routes, contract models, error mapping
  core/           pipeline, anchoring, re-read, decision
  preprocess/     decoding, PDF/HEIC, orientation, cropping, quality metrics
  providers/      interfaces, openai/, paddleocr/, fake/
  schemas/        declarative field definitions per subtype → JSON schemas
  prompts/        versioned prompts (their hash goes into versao_pipeline)
  regras/         rule engine and reference tables
  armazenamento/  PostgreSQL, S3, queue, TTL and cleanup
avaliacao/        evaluator CLI: ground truth, holdout split, metrics, reports
migrations/       Alembic
tests/
docs/             plan, decisions, phase reports, status (Portuguese)
```

## Running locally

Requirements: Python 3.12, [uv](https://docs.astral.sh/uv/) and Docker.

```bash
make setup   # uv sync --extra ocr, .env from .env.example, local API key, synthetic ground truth
make up      # api, worker, postgres, S3 (RustFS) and cleanup job via Docker Compose
make down
```

The API listens on `http://localhost:8000`. The `preparar` service applies the migrations
and configures the bucket before the API starts. The Docker image bakes in the PaddleOCR
weights; outside Docker they are downloaded from Hugging Face on first use.
`make setup` also creates the key of the `local` system in `.chave-api-local` (outside git)
and writes its hash to `.env`, so local calls send that file's content as `X-API-Key`.

All configuration goes through `app/config.py` (pydantic-settings reading `.env`).
`.env.example` documents every variable; the main groups are:

- providers: `LEITOR_VISUAL_PROVIDER`, `LEITOR_VISUAL_MODELO`, `LEITOR_TEXTO_PROVIDER`,
  `LOCALIZADOR_PROVIDER`, `OPENAI_API_KEY`, `PADDLEOCR_*`
- async mode: `EXTRACAO_SINCRONA`, `TRABALHADOR_CONCORRENCIA`, `FILA_*`
- anchoring and re-read thresholds: `ANCORAGEM_*`, `RELEITURA_*`
- retention: `ARTEFATOS_TTL`, `CASOS_REVISAO_TTL`, `LIMPEZA_INTERVALO_S`
- API authentication: `API_AUTENTICACAO`, `API_CHAVES`, `API_DOCUMENTACAO_ABERTA`
- API limits and quality thresholds: `HTTP_STATUS_FALHA_EXTRACAO`, `ARQUIVO_MAX_BYTES`,
  `QUALIDADE_*`, `CRITICO_AUSENTE`
- rule engine: `REGRAS_*`
- storage: `DATABASE_URL`, `S3_*`
- costs and limits: `PRECOS_MODELOS`, `CAMBIO_USD_BRL`, `PROVIDER_LIMITES`
- logging: `LOG_LEVEL`, `LOG_JSON`

`.env.example` starts with the `fake` providers, so nothing calls a paid API until you set
the OpenAI and PaddleOCR providers and `OPENAI_API_KEY`. Never commit `.env`.

Quick smoke run without Docker (fake providers, SQLite). There is no S3 here, so
`/health` answers `503` with the object storage down and audit writes fail (logged), but
`POST /v1/extracoes` returns results:

```bash
uv sync
uv run gabarito sintetico --saida dados/sintetico
export LEITOR_VISUAL_PROVIDER=fake LEITOR_TEXTO_PROVIDER=fake LOCALIZADOR_PROVIDER=fake \
       FAKE_GRAVACOES_DIR=dados/sintetico/gravacoes EXTRACAO_SINCRONA=true \
       DATABASE_URL=sqlite:////tmp/extracao.db API_AUTENTICACAO=false
uv run alembic upgrade head
uv run uvicorn app.main:app_padrao --factory --port 8000
```

## Tests, lint and types

```bash
make test             # default suite: fakes, SQLite, S3 mocked with moto (what CI runs)
make lint             # ruff check, ruff format --check, mypy --strict
make test-ocr         # runs real PaddleOCR (needs the ocr extra and the weights)
make test-integracao  # against the postgres and S3 from docker compose
```

Tests never call a real provider or use real documents: fixtures are synthetic (generated
CPF numbers, synthetic images) with recorded provider responses. Real calls only happen in
tests marked `provider_real` and in the evaluator. CI (`.github/workflows/ci.yml`) runs
lint, types and the default test suite on every pull request.

## Evaluation

The ground truth becomes an executable test set: every change of provider, model, prompt
or rule runs on it and does not go in if it increases the escaped error.

```bash
make avaliar                         # synthetic ground truth with the fake providers
make avaliar CONFIG=avaliacao/configs/openai-terra-unico.toml PARTICAO=ajuste MODO=batch
make comparar RELATORIOS="<a>/relatorio.json <b>/relatorio.json"
```

Main metrics: escaped error (a wrong or invented critical field marked `APROVADO`),
hallucination (including the erased-field test, where a critical field is digitally
removed and any returned value counts as a hallucination), per-field accuracy, review
rate, 422 rate, cost per document and latency. A holdout partition is never used to tune
anything. The real ground truth holds personal data and is never committed (`gabarito/`
is git-ignored). Details: [`docs/gabarito.md`](docs/gabarito.md).

## Project status

Phases 0 to 3 are implemented and tested. The quality gates still need a larger real
ground-truth set to be measured. Current status, blockers and next steps:
[`docs/STATUS.md`](docs/STATUS.md). Plan, decisions and phase reports (in Portuguese):
[`docs/plano.md`](docs/plano.md), [`docs/decisoes.md`](docs/decisoes.md),
[`docs/relatorios/`](docs/relatorios/).

Working with an AI coding agent: see [`AGENTS.md`](AGENTS.md) and [`CLAUDE.md`](CLAUDE.md).

## License

[MIT](LICENSE) © 2026 Ryan Costa
