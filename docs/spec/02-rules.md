# Regras (índice para a Trama)

As regras do Extrator de documentos já existiam antes da Trama e continuam onde estão. Este arquivo é o que o dono aprova no portão da spec (`/trama-agent:approve spec docs/spec/02-rules.md`).

| Fonte | O que tem | sha256 na aprovação |
| --- | --- | --- |
| `CLAUDE.md` | invariantes (seção "Invariantes — nunca violar") e decisões em aberto | `766709f836673dc3bab05e675b440556fe60775cccfe14b25b98b32373c8abb2` |
| `docs/decisoes.md` | decisões tomadas | `77221e04558893bcb688820448244b66b288b07c8a584bb8ff204c80c9acf1f8` |
| `docs/plano.md` | requisitos, fases e portões | `b121c20bac32b303ee74535b7d966b44d87dcfbbebfb4de3896f264404109277` |

Mudou uma fonte? Atualize o hash dela aqui no mesmo commit (`sha256sum <arquivo>`). A aprovação da spec deixa de valer até o dono aprovar de novo, que é o objetivo: regra nova não entra sem portão.
