# Invariants

The twelve rules that no change may break. They come from the "Invariants — never violate" section of `CLAUDE.md`, which stays the source: this file gives each one a stable ID, the reason, and where the code enforces it and which tests check it. If the two ever differ, `CLAUDE.md` wins; fix this file in the same PR.

"Where it applies" points to the code where the invariant matters; "Checked by" lists the tests that name the invariant. Where it says "no test names it yet", behaviour tests may still cover it; naming the invariant in those tests is a follow-up.

### INV-01 — Three conditions to approve a critical field

**Statement.** No critical field is approved without a VLM read with `LEGIVEL`, anchoring in the second reader (classic OCR) and validation with no failure in the rule engine. A handwritten critical field requires two reads from different models that agree; without that, review.
**Why.** A value that only one reader saw, or that no rule checked, is how a wrong document number gets approved.
**Where it applies.** `app/core/decisao.py`.
**Checked by.** `tests/test_invariante_aprovacao.py`, `tests/test_transposicao.py`.

### INV-02 — The code decides

**Statement.** The VLM transcribes, the OCR confirms and the code decides. Normalisation, validation and status are deterministic code, never model output.
**Why.** A decision has to be reproducible and auditable with the same input.
**Where it applies.** `app/schemas/normalizacao.py`, `app/regras/`, `app/core/decisao.py`.
**Checked by.** No test names it yet.

### INV-03 — Never send the validator's error back to the model

**Statement.** Never send the validator's error back to the model asking for a correction.
**Why.** The model would invent a number that passes the check digit.
**Where it applies.** `app/core/releitura.py`, `app/core/pipeline.py`.
**Checked by.** No test names it yet.

### INV-04 — Never correct digits from the check digit

**Statement.** Never correct digits from the check digit.
**Why.** A check digit can flag a wrong number, but a "fixed" number is a guess presented as a read.
**Where it applies.** `app/core/digitos.py`, `app/regras/digitos.py`, `app/core/pipeline.py`, `app/regras/conjuntos/ctps.py`.
**Checked by.** No test names it yet.

### INV-05 — Blind, single re-read

**Statement.** The targeted re-read never tells the model the expected value or the previous reads. At most one re-read per field.
**Why.** A hint makes the model agree instead of read.
**Where it applies.** `app/core/releitura.py`.
**Checked by.** No test names it yet.

### INV-06 — Schemas sent to the VLM

**Statement.** No `pattern`, `format` or `enum` on value fields; every closed list has the `NAO_IDENTIFICADO` option; no reasoning field inside the JSON.
**Why.** Constraints on value fields push the model to fill a plausible value instead of admitting it cannot read it.
**Where it applies.** `app/schemas/respostas.py`, `app/schemas/campos.py`, `app/providers/openai/adaptador.py`.
**Checked by.** `tests/test_schemas.py`.

### INV-07 — No realistic data in prompts

**Statement.** Prompts have no examples containing realistic data.
**Why.** An example value leaks into reads of blurry fields.
**Where it applies.** `app/prompts/*.md`.
**Checked by.** `tests/test_schemas.py` (`test_prompts_sem_dados_realistas`).

### INV-08 — The core knows no providers

**Statement.** Only `app/providers/<provider>/` imports a provider SDK. Rules, schemas and decision do not depend on a provider.
**Why.** Changing provider or model must not touch the decision code.
**Where it applies.** `app/providers/`.
**Checked by.** `tests/test_providers.py`.

### INV-09 — CPU only

**Statement.** Everything runs on CPU. No dependency that requires a GPU.
**Why.** The service has to run on ordinary servers.
**Where it applies.** `pyproject.toml`, `Dockerfile`.
**Checked by.** No test names it yet.

### INV-10 — No personal data in logs, errors or reports

**Statement.** Logs, error messages and reports carry no personal data: CPF, names and dates masked; only ids.
**Why.** The documents are identity documents of real employees.
**Where it applies.** `app/logs.py`, `avaliacao/`.
**Checked by.** `tests/test_logs.py`, `tests/test_varredura_saidas.py`, `tests/test_avaliador.py`, `tests/test_comparacao.py`, `tests/test_diagnostico.py`, `tests/test_gabarito.py`, `tests/test_gabarito_conteudo.py`, `tests/test_importador.py`, `tests/test_limpeza_falhas.py`.

### INV-11 — Tests never touch real providers or real data

**Statement.** Tests never call a real provider nor use real documents or real personal data. Fixtures use synthetic data and recorded provider responses. Real calls only in tests marked `@pytest.mark.provider_real` and in the evaluator.
**Why.** Cost, privacy, and tests that give the same answer every run.
**Where it applies.** `tests/conftest.py`, `tests/isolamento.py`.
**Checked by.** `tests/test_isolamento.py`.

### INV-12 — Never worsen the escaped error

**Statement.** No change of provider, model, prompt or rule goes in if it worsens the escaped error on the ground truth. The holdout partition of the ground truth is never used to tune anything.
**Why.** The escaped error (a wrong value approved) is the metric the service exists to keep low.
**Where it applies.** `avaliacao/portao.py`, `avaliacao/cli.py`.
**Checked by.** `tests/test_portao.py`, `tests/test_importador.py`.
