# Campos por subtipo

Gerado por `uv run gabarito modelo` a partir de `app/schemas/campos.py`: não edite à mão.

Em todo campo: valor como está na imagem, `AUSENTE` (o campo não existe neste lado ou modelo) ou `ILEGIVEL` (existe, mas nem uma pessoa lê com certeza). Os críticos entram na meta de erro escapado e nunca ficam vazios.

Valores das colunas fixas:

| Coluna | Valores |
|---|---|
| `tipo_documento` | `IDENTITY_DOCUMENT` (RG_ANTIGO, RG_2018_2022, CIN, CNH) · `CPF` (CPF_CARTAO, CPF_COMPROVANTE, CPF_DIGITAL) · `CTPS` (CTPS_FISICA, CTPS_DIGITAL) |
| `uf` | sigla da UF emissora ou `NAO_IDENTIFICADO` (normal no CPF); AC, AL, AP, AM, BA, CE, DF, ES, GO, MA, MT, MS, MG, PA, PB, PR, PE, PI, RJ, RN, RS, RO, RR, SC, SP, SE, TO |
| `lado` | `FRENTE`, `VERSO`, `FRENTE_E_VERSO`, `PAGINA` |
| `qualidade` | `foto`, `xerox`, `print` |

## RG_ANTIGO (`RG_ANTIGO.csv`, tipo_documento `IDENTITY_DOCUMENT`)

| Campo | Crítico | Rótulos usuais | Como preencher |
|---|---|---|---|
| `numero_rg` | **sim** | REGISTRO GERAL, RG | como está impresso, com o dígito verificador (inclusive X) |
| `orgao_emissor` | **sim** | ÓRGÃO EXPEDIDOR, EXPEDIDOR | SIGLA/UF (ex.: SSP/SP), ou só a SIGLA se a UF não aparecer; sem campo próprio: vale o órgão impresso no cabeçalho ou na assinatura |
| `uf_emissao` | **sim** | UF | sigla da UF (SP, RJ…); sem campo próprio: UF do órgão ou do 'Estado de …' |
| `data_expedicao` | **sim** | DATA DE EXPEDIÇÃO, EXPEDIÇÃO | DD/MM/AAAA, como está impresso |
| `nome` | **sim** | NOME | como está impresso |
| `data_nascimento` | **sim** | DATA DE NASCIMENTO, NASCIMENTO | DD/MM/AAAA, como está impresso |
| `filiacao_linha_1` | não | FILIAÇÃO | como está impresso |
| `filiacao_linha_2` | não | FILIAÇÃO | como está impresso |
| `naturalidade` | não | NATURALIDADE | como está impresso |
| `documento_origem` | não | DOC. ORIGEM, DOCUMENTO DE ORIGEM | como está impresso |
| `cpf` | não | CPF | como está impresso (com ou sem pontuação) |

## RG_2018_2022 (`RG_2018_2022.csv`, tipo_documento `IDENTITY_DOCUMENT`)

| Campo | Crítico | Rótulos usuais | Como preencher |
|---|---|---|---|
| `numero_rg` | **sim** | REGISTRO GERAL, RG | como está impresso, com o dígito verificador (inclusive X) |
| `orgao_emissor` | **sim** | ÓRGÃO EXPEDIDOR, EXPEDIDOR | SIGLA/UF (ex.: SSP/SP), ou só a SIGLA se a UF não aparecer; sem campo próprio: vale o órgão impresso no cabeçalho ou na assinatura |
| `uf_emissao` | **sim** | UF | sigla da UF (SP, RJ…); sem campo próprio: UF do órgão ou do 'Estado de …' |
| `data_expedicao` | **sim** | DATA DE EXPEDIÇÃO, EXPEDIÇÃO | DD/MM/AAAA, como está impresso |
| `nome` | **sim** | NOME | como está impresso |
| `data_nascimento` | **sim** | DATA DE NASCIMENTO, NASCIMENTO | DD/MM/AAAA, como está impresso |
| `cpf` | **sim** | CPF | como está impresso (com ou sem pontuação) |
| `nis` | não | NIS, PIS, PASEP | os dígitos impressos |
| `titulo_eleitor` | não | TÍTULO DE ELEITOR | os dígitos impressos |
| `numero_cnh` | não | CNH | os dígitos impressos |
| `numero_ctps` | não | CTPS | como está impresso, com o dígito verificador (inclusive X) |
| `cns` | não | CNS | os dígitos impressos |
| `filiacao_linha_1` | não | FILIAÇÃO | como está impresso |
| `filiacao_linha_2` | não | FILIAÇÃO | como está impresso |
| `naturalidade` | não | NATURALIDADE | como está impresso |
| `documento_origem` | não | DOC. ORIGEM, DOCUMENTO DE ORIGEM | como está impresso |

## CIN (`CIN.csv`, tipo_documento `IDENTITY_DOCUMENT`)

| Campo | Crítico | Rótulos usuais | Como preencher |
|---|---|---|---|
| `cpf` | **sim** | NÚMERO DO DOCUMENTO, CPF | como está impresso (com ou sem pontuação) |
| `nome` | **sim** | NOME | como está impresso |
| `data_nascimento` | **sim** | DATA DE NASCIMENTO | DD/MM/AAAA, como está impresso |
| `data_expedicao` | **sim** | DATA DE EXPEDIÇÃO, EXPEDIÇÃO | DD/MM/AAAA, como está impresso |
| `validade` | **sim** | VALIDADE | DD/MM/AAAA, ou INDETERMINADA quando impressa assim |
| `orgao_emissor` | **sim** | ÓRGÃO EXPEDIDOR | SIGLA/UF (ex.: SSP/SP), ou só a SIGLA se a UF não aparecer |
| `uf_emissao` | **sim** | UF | sigla da UF (SP, RJ…) |
| `filiacao_linha_1` | não | FILIAÇÃO | como está impresso |
| `filiacao_linha_2` | não | FILIAÇÃO | como está impresso |
| `naturalidade` | não | NATURALIDADE, LOCAL DE NASCIMENTO | como está impresso |
| `mrz` | não | — | como está impresso |
| `nis` | não | NIS | os dígitos impressos |
| `titulo_eleitor` | não | TÍTULO DE ELEITOR | os dígitos impressos |

## CNH (`CNH.csv`, tipo_documento `IDENTITY_DOCUMENT`)

| Campo | Crítico | Rótulos usuais | Como preencher |
|---|---|---|---|
| `nome` | **sim** | NOME | como está impresso |
| `cpf` | **sim** | CPF | como está impresso (com ou sem pontuação) |
| `data_nascimento` | **sim** | DATA NASCIMENTO, DATA, LOCAL E UF DE NASCIMENTO | DD/MM/AAAA, como está impresso |
| `numero_registro` | **sim** | Nº REGISTRO, REGISTRO | os dígitos impressos |
| `validade` | **sim** | VALIDADE | DD/MM/AAAA, como está impresso |
| `categoria` | **sim** | CAT. HAB., CATEGORIA | como está impressa (A, B, AB, ACC…) |
| `documento_identidade` | não | DOC. IDENTIDADE | como está impresso, com o dígito verificador (inclusive X) |
| `orgao_emissor_identidade` | não | ÓRG. EMISSOR | SIGLA/UF (ex.: SSP/SP), ou só a SIGLA se a UF não aparecer |
| `filiacao_linha_1` | não | FILIAÇÃO | como está impresso |
| `filiacao_linha_2` | não | FILIAÇÃO | como está impresso |
| `primeira_habilitacao` | não | 1ª HABILITAÇÃO | DD/MM/AAAA, como está impresso |
| `data_emissao` | não | DATA EMISSÃO | DD/MM/AAAA, como está impresso |
| `local_emissao` | não | LOCAL | como está impresso |
| `observacoes` | não | OBSERVAÇÕES | como está impresso |

## CPF_CARTAO (`CPF_CARTAO.csv`, tipo_documento `CPF`)

| Campo | Crítico | Rótulos usuais | Como preencher |
|---|---|---|---|
| `cpf` | **sim** | CPF, NÚMERO DE INSCRIÇÃO NO CPF | como está impresso (com ou sem pontuação) |
| `nome` | não | NOME | como está impresso |
| `data_nascimento` | não | DATA DE NASCIMENTO, NASCIMENTO | DD/MM/AAAA, como está impresso |

## CPF_COMPROVANTE (`CPF_COMPROVANTE.csv`, tipo_documento `CPF`)

| Campo | Crítico | Rótulos usuais | Como preencher |
|---|---|---|---|
| `cpf` | **sim** | CPF, NÚMERO DE INSCRIÇÃO NO CPF | como está impresso (com ou sem pontuação) |
| `nome` | não | NOME | como está impresso |
| `data_nascimento` | não | DATA DE NASCIMENTO, NASCIMENTO | DD/MM/AAAA, como está impresso |

## CPF_DIGITAL (`CPF_DIGITAL.csv`, tipo_documento `CPF`)

| Campo | Crítico | Rótulos usuais | Como preencher |
|---|---|---|---|
| `cpf` | **sim** | CPF, NÚMERO DE INSCRIÇÃO NO CPF | como está impresso (com ou sem pontuação) |
| `nome` | não | NOME | como está impresso |
| `data_nascimento` | não | DATA DE NASCIMENTO, NASCIMENTO | DD/MM/AAAA, como está impresso |

## CTPS_FISICA (`CTPS_FISICA.csv`, tipo_documento `CTPS`)

| Campo | Crítico | Rótulos usuais | Como preencher |
|---|---|---|---|
| `numero_ctps` | **sim** | NÚMERO | os dígitos impressos |
| `serie_ctps` | **sim** | SÉRIE | só os dígitos da série (o sufixo -UF do carimbo vai em uf_ctps); no carimbo 'dígitos-UF' |
| `uf_ctps` | **sim** | UF | sigla da UF (SP, RJ…); a UF do carimbo da série |
| `cpf` | não | CPF | como está impresso (com ou sem pontuação) |
| `nome` | não | NOME | como está impresso |
| `data_nascimento` | não | DATA DE NASCIMENTO | DD/MM/AAAA, como está impresso |
| `data_emissao` | não | DATA DE EMISSÃO | DD/MM/AAAA, como está impresso |
| `contrato_empregador` | não | EMPREGADOR | como está impresso; manuscrito |
| `contrato_cnpj` | não | CNPJ, CGC | como está impresso (com ou sem pontuação); manuscrito |
| `contrato_cargo` | não | CARGO | como está impresso; manuscrito |
| `contrato_admissao` | não | ADMISSÃO | DD/MM/AAAA, como está impresso; manuscrito |
| `contrato_saida` | não | SAÍDA | DD/MM/AAAA, como está impresso; manuscrito |
| `contrato_salario` | não | REMUNERAÇÃO | como está impresso; manuscrito |

## CTPS_DIGITAL (`CTPS_DIGITAL.csv`, tipo_documento `CTPS`)

| Campo | Crítico | Rótulos usuais | Como preencher |
|---|---|---|---|
| `cpf` | **sim** | CPF | como está impresso (com ou sem pontuação) |
| `nome` | não | NOME | como está impresso |
| `contrato_empregador` | não | EMPREGADOR | como está impresso |
| `contrato_cnpj` | não | CNPJ, CGC | como está impresso (com ou sem pontuação) |
| `contrato_cargo` | não | CARGO | como está impresso |
| `contrato_admissao` | não | ADMISSÃO | DD/MM/AAAA, como está impresso |
| `contrato_saida` | não | SAÍDA | DD/MM/AAAA, como está impresso |
| `contrato_cbo` | não | CBO | os dígitos impressos |

`numero_ctps`, `serie_ctps`: derivados do CPF pelo código; não entram no gabarito.
