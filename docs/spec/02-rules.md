# Rules (index for Trama)

The document extractor's rules existed before Trama and stay where they are. This file is what the owner approves at the spec gate (`/trama-agent:approve spec docs/spec/02-rules.md`).

| Source | What it holds | sha256 at approval |
| --- | --- | --- |
| `CLAUDE.md` | invariants (section "Invariants — never violate") and open decisions | `766709f836673dc3bab05e675b440556fe60775cccfe14b25b98b32373c8abb2` |
| `docs/rules/01-invariants.md` | the invariants in English (INV-01 to INV-12), with the reason, the code and the tests for each; `CLAUDE.md` wins if they differ | `f6ec9a1154b5ab6f72e965f9c523fc1c5a1bfcc8576b653c22882fdd19caf64e` |
| `docs/decisoes.md` | decisions taken | `77221e04558893bcb688820448244b66b288b07c8a584bb8ff204c80c9acf1f8` |
| `docs/plano.md` | requirements, phases and gates | `b121c20bac32b303ee74535b7d966b44d87dcfbbebfb4de3896f264404109277` |

Changed a source? Update its hash here in the same commit (`sha256sum <file>`). The spec approval stops counting until the owner approves again, which is the point: no new rule gets in without the gate.
