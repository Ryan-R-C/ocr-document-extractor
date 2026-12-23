# Regras (índice para a Trama)

As regras do Extrator de documentos já existiam antes da Trama e continuam onde estão. Este arquivo é o que o dono aprova no portão da spec (`/trama-agent:approve spec docs/spec/02-rules.md`).

| Fonte | O que tem | sha256 na aprovação |
| --- | --- | --- |
| `CLAUDE.md` | invariantes (seção "Invariantes — nunca violar") e decisões em aberto | `b89a6f83feded49b80ebd1c8596266bc9e405c55a346c4ba226ec9449ffc3e04` |
| `docs/decisoes.md` | decisões tomadas | `77221e04558893bcb688820448244b66b288b07c8a584bb8ff204c80c9acf1f8` |
| `docs/plano.md` | requisitos, fases e portões | `a267e86501881e3adfac04d0a029a09673ed7961d8e4a2b3ee81041f9c1aca21` |

Mudou uma fonte? Atualize o hash dela aqui no mesmo commit (`sha256sum <arquivo>`). A aprovação da spec deixa de valer até o dono aprovar de novo, que é o objetivo: regra nova não entra sem portão.
