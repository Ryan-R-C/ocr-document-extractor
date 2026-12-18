# Estado atual (adoção)

Mapa do Extrator de documentos na adoção da Trama (18/12/2026), sem mudar código do app (RN-802 e RN-804). O estado do dia a dia continua em `docs/ESTADO.md`.

## Stack

Python 3.12 com uv, FastAPI, Pydantic, SQLAlchemy 2 e Alembic, PaddleOCR em CPU, OpenCV, armazenamento compatível com S3 (RustFS no compose).

## Checagem

`make lint && make test`

## Testes

`make test` sem dependências externas (fakes, SQLite, moto); `make test-ocr` e `make test-integracao` à parte. O CI entra com o PR #6.

## Fontes da verdade

- `CLAUDE.md`: invariantes (seção "Invariantes — nunca violar") e decisões em aberto
- `docs/decisoes.md`: decisões tomadas
- `docs/plano.md`: requisitos, fases e portões
- Plano: `docs/plano.md` (fases e portões), com o estado em `docs/ESTADO.md`.

## Skills e hooks do projeto

nenhuma skill própria; hook de início em `.claude/hooks/sessao_inicio.sh` (entra com o PR #6).

## Lacunas conhecidas

Portão 1 não atingido e o gabarito real tem 6 imagens. O repositório é público e ainda guarda dados pessoais em commits antigos.
