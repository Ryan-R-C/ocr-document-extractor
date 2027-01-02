# Asynchronous extraction and the document decision

Drawn from the code. When a diagram and the code or the rules disagree, the code and the rules win (`CLAUDE.md`, `docs/rules/`, `docs/decisoes.md`); fix the diagram in the same PR. Status names such as `APROVADO` and `REVISAO` are the names in the API contract (`app/api/contrato.py`), kept as they are.

## Asynchronous request

Source: `app/api/rotas.py`, `app/servico.py`, `app/trabalhador.py`, `app/armazenamento/fila.py`. The synchronous `POST /v1/extracoes` is off by default in production (`EXTRACAO_SINCRONA=false`).

```mermaid
sequenceDiagram
    participant C as Calling system
    participant API as API (FastAPI)
    participant Q as Queue (PostgreSQL)
    participant W as Worker
    participant S3 as Object storage (S3)

    C->>API: POST /v1/extracoes/assincronas + X-API-Key
    API->>API: validate the file now (400, 413)
    API->>Q: enqueue a PENDENTE task
    API-->>C: 202 + Location + Retry-After
    W->>Q: reserve one task (SELECT … FOR UPDATE SKIP LOCKED)
    W->>W: preprocess, read (VLM + PaddleOCR), anchor, re-read, rules, decide
    W->>S3: audit package (TTL 8 h) and review cases (TTL 30 d)
    W->>Q: CONCLUIDA with the HTTP code only
    C->>API: GET /v1/extracoes/{id}
    alt still queued or running
        API-->>C: 202 + Retry-After
    else done
        API-->>C: 200, or 422 on extraction failure, with the same body as the synchronous route
    else unknown, another system's or expired
        API-->>C: 404
    end
```

## Task states in the queue

Source: `app/armazenamento/fila.py`.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> PENDENTE: enqueued
    PENDENTE --> PROCESSANDO: a worker reserves it (FILA_RESERVA_S)
    PROCESSANDO --> PENDENTE: transient provider error, retry with growing wait
    PROCESSANDO --> PROCESSANDO: reservation expired, another worker takes it
    PROCESSANDO --> CONCLUIDA: result written; after FILA_TENTATIVAS_MAX, the error is final
    CONCLUIDA --> [*]: deleted when the result expires
```

## When a document is approved

Source: `app/core/decisao.py` and invariant INV-01 (`docs/rules/01-invariants.md`). This is the same decision as `docs/assets/decision.png`, in text.

```mermaid
flowchart TD
    D[Critical fields read] --> A{All critical fields AUSENTE?}
    A -- yes --> R1[422 LADO_SEM_DADOS]
    A -- no --> B{Any critical field ILEGIVEL?}
    B -- yes --> R2[422 CAMPO_CRITICO_ILEGIVEL]
    B -- no --> C{Any critical field AUSENTE<br/>while others were read?}
    C -- yes --> REV1[REVISAO, or 422 if CRITICO_AUSENTE says so]
    C -- no --> E{For every critical field:<br/>LEGIVEL read, normalised value,<br/>anchored in the OCR text,<br/>VALIDO in the rule engine,<br/>rule implemented?}
    E -- "yes (handwriting: two agreeing reads)" --> OK[APROVADO]
    E -- no --> REV2[REVISAO]
```
