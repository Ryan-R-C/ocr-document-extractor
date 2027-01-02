# Rules

Where the rules of the document extractor live. This page is an index only: each source below stays the reference for its own content.

## Invariants

[`01-invariants.md`](01-invariants.md) lists the twelve invariants (INV-01 to INV-12) in English, each with the reason, the code that enforces it and the tests that check it. The source is the "Invariants — never violate" section of [`CLAUDE.md`](../../CLAUDE.md); if the two differ, `CLAUDE.md` wins.

## Rule engine

The validation rules are `Regra` objects (defined in `app/regras/base.py`) grouped by document in [`app/regras/conjuntos/`](../../app/regras/conjuntos/). `app/regras/conjuntos/__init__.py` joins them into `REGRAS`, the rule set in force; order does not change the result, because results are aggregated by severity. Each `Regra` carries its `id`, `versao`, a description and its `fonte` (the legal or documentary source).

| File | Rule IDs | What it checks |
| --- | --- | --- |
| `comuns.py` | `digitos.*`, `datas.*` | All documents: check digits for CPF, CNPJ (numeric or alphanumeric), CNH registration, NIS/PIS/PASEP, voter ID (título de eleitor) and CNS; dates that exist on the calendar, are not before the minimum year and (except expiry) not in the future; a plausible age; issue, first-licence and contract dates not before the date of birth. |
| `rg.py` | `rg.*`, `rg_antigo.validade` | RG: number format (in SP, 8 digits plus a modulo-11 check digit that can be X; no check digit elsewhere); issuing body in the table and consistent with the issuing state; 32-digit civil-registry certificate number in the source document (check digits, code 55, year of registration); place of birth (municipality and state) in the IBGE table; validity of the old RG model (flag). |
| `cin.py` | `cin.*` | CIN: expiry derived from age at issue (5 years up to 11, 10 from 12 to 59, no expiry from 60); flag when expired on the processing date; MRZ checksums and match with the printed fields (bonus). |
| `cnh.py` | `cnh.*` | CNH: category from a closed list; expiry as a ceiling by age at issue, with one version from 2021 and one for earlier licences; flag when expired on the processing date, counting the Contran extension; first licence at 18 or older and not after the issue date. |
| `ctps.py` | `ctps.*`, `ctps_fisica.*`, `ctps_digital.cbo` | CTPS: number and series lengths (paper card); on the new paper model, number and series match the printed CPF; alphanumeric CNPJ only in contracts admitted from 2026-07-31; admission before leaving and a plausible age at admission; salary currency consistent with the admission date; CBO occupation code in the official table (digital card). |

Reference tables (issuing bodies, municipalities) and their sources are in `app/regras/tabelas/` (`fontes.toml`). The CBO table is listed in `fontes.toml` but its file is not in the repository yet, so `ctps_digital.cbo` returns not verifiable until it is added. The check-digit algorithms are in `app/regras/digitos.py`, and the engine that runs the rules is `app/regras/motor.py`.

## Decisions and plan

- [`docs/decisoes.md`](../decisoes.md): the decisions taken, by date and phase (in Portuguese).
- [`docs/plano.md`](../plano.md): requirements, phases and gates; the rule engine section is `#motor-de-regras` (in Portuguese).
- [`docs/adr/`](../adr/): architecture decision records.
- [`docs/spec/02-rules.md`](../spec/02-rules.md): the index of these sources with their hashes, which the owner approves at the Trama spec gate.
