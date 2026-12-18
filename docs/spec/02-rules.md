# Regras (índice para a Trama)

As regras do Extrator de documentos já existiam antes da Trama e continuam onde estão. Este arquivo é o que o dono aprova no portão da spec (`/trama-agent:approve spec docs/spec/02-rules.md`).

| Fonte | O que tem | sha256 na aprovação |
| --- | --- | --- |
| `CLAUDE.md` | invariantes (seção "Invariantes — nunca violar") e decisões em aberto | `fc6666a675e75eb321f56710ae32d26ce12f5e40bda868a3cc26cf59a454b7fc` |
| `docs/decisoes.md` | decisões tomadas | `f182b0342f43f098fb30948cb0c6ed75c04b5c27fa0493207a1a374692ccbb4a` |
| `docs/plano.md` | requisitos, fases e portões | `a267e86501881e3adfac04d0a029a09673ed7961d8e4a2b3ee81041f9c1aca21` |

Mudou uma fonte? Atualize o hash dela aqui no mesmo commit (`sha256sum <arquivo>`). A aprovação da spec deixa de valer até o dono aprovar de novo, que é o objetivo: regra nova não entra sem portão.
