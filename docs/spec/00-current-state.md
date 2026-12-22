# Estado atual (adoção)

Mapa do Extrator de documentos na adoção da Trama (18/12/2026), sem mudar código do app, como pede o modo de adoção da Trama. O estado do dia a dia continua em `docs/STATUS.md`.

## Stack

Python 3.12 com uv, FastAPI, Pydantic, SQLAlchemy 2 e Alembic, PaddleOCR em CPU, OpenCV, armazenamento compatível com S3 (RustFS no compose).

## Checagem

`make lint && make test`

## Testes

`make test` sem dependências externas (fakes, SQLite, moto); `make test-ocr` e `make test-integracao` à parte. O CI está em `.github/workflows/ci.yml`.

## Fontes da verdade

- `CLAUDE.md`: invariantes (seção "Invariantes — nunca violar") e decisões em aberto
- `docs/decisoes.md`: decisões tomadas
- `docs/plano.md`: requisitos, fases e portões
- Plano: `docs/plano.md` (fases e portões), com o estado em `docs/STATUS.md`.

## Skills e hooks do projeto

nenhuma skill própria; hook de início em `.claude/hooks/sessao_inicio.sh`.

## Lacunas conhecidas

Portão 1 não atingido (aceito na decisão 158) e o gabarito real tem 6 imagens.
