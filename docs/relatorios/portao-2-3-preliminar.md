# Portão 2+3 · relatório preliminar (primeiro lote real, 6 imagens)

> **Preliminar, não é o portão.** O lote tem 6 imagens de 3 pessoas, todas de SP, conferidas
> por uma pessoa só (decisão 133) e todas na partição de ajuste: não há holdout nem baseline
> da Fase 1 sobre o gabarito real. Serve de teste de fumaça da esteira real (OpenAI
> gpt-6.1-terra + escalada gpt-6.1-sol, PaddleOCR medium) e para achar problemas antes do
> gabarito com volume. O `docs/relatorios/portao-2-3.md` sai só com esse gabarito. As tabelas
> abaixo são da rodada 5; a análise compara as cinco rodadas.

Rascunho gerado em 2026-11-29 por `uv run portao` a partir dos `relatorio.json` das rodadas. Os números são lidos dos relatórios, sem recálculo. As células e seções marcadas _a escrever_ são preenchidas à mão.

Meta do portão: **zero alucinação em campos críticos aprovados** e **erro escapado abaixo de 0,5%**.

> **Holdout:** nada é ajustado olhando o holdout. Se o portão não passar, as mudanças são propostas, validadas na partição de ajuste e mostradas antes de aplicar.

## Rodadas

| Papel | Nome | Partição | Data | Documentos | Variantes | versao_pipeline |
|---|---|---|---|---|---|---|
| ajuste | real-ocr-v2-terra-paddleocr-medium | ajuste | 2026-11-29T09:31:40.580144+00:00 | 6 | 8 | `0.1.0+openai:gpt-6.1-terra+escalada:gpt-6.1-sol+desenho:unico+raciocinio:none/low+ocr:paddleocr+prompt:c70c2712+schemas:0.6+ancoragem:1.0/sem_rotulo_alheio+regras:1.0-c5080cb5` |

## Veredito

Veredito estatístico (decisões 119 a 121): limite superior unilateral de 95% (Clopper-Pearson) abaixo de 0,5% para **demonstrar** a meta; qualquer alucinação em crítico aprovado, ou taxa observada ≥ meta, a **viola**. O veredito pontual (taxa observada × meta) aparece só como referência.

| Partição | Meta | Eventos / críticos aprovados | Taxa | Limite sup. 95% | Status estatístico | Pontual |
|---|---|---|---|---|---|---|
| ajuste | Erro escapado | 0/16 | 0.00% | 17.07% | **não demonstrada por amostra pequena** | atingida |
| ajuste | Alucinação em críticos aprovados | 0/16 | 0.00% | 17.07% | **não demonstrada por amostra pequena** | atingida |

**Veredito provisório (ajuste; holdout ainda não rodado): INCONCLUSIVO (meta não demonstrada por amostra pequena).** O veredito do portão sai do holdout, rodado com a configuração congelada.
Sem erro observado, a demonstração exige 598 críticos aprovados: faltam 582.

## Erro escapado e alucinação em críticos aprovados por dimensão

Campos críticos dos documentos originais (sem as variantes do campo apagado). Esteira: documento `APROVADO`, com IC 95% de Clopper-Pearson e status do erro escapado. Medição: todo campo `LEGIVEL` do VLM principal aprovado direto, na própria rodada e em cada baseline da mesma partição. Célula de medição: erro escapado (erros/aprovados) · alucinações em críticos.

### Ajuste · real-ocr-v2-terra-paddleocr-medium

| Dimensão | Grupo | Aprov. esteira | Erro escapado esteira | IC 95% | Status | Aluc. esteira | Medição da rodada |
|---|---|---|---|---|---|---|---|
| geral | — | 16 | 0.00% (0/16) | 0.00% – 20.59% | não demonstrada por amostra pequena | 0 | 0.00% (0/24) · aluc. 0 |
| Campo | categoria | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/1) · aluc. 0 |
| Campo | cpf | 2 | 0.00% (0/2) | 0.00% – 84.19% | não demonstrada por amostra pequena | 0 | 0.00% (0/2) · aluc. 0 |
| Campo | data_expedicao | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/2) · aluc. 0 |
| Campo | data_nascimento | 2 | 0.00% (0/2) | 0.00% – 84.19% | não demonstrada por amostra pequena | 0 | 0.00% (0/3) · aluc. 0 |
| Campo | nome | 2 | 0.00% (0/2) | 0.00% – 84.19% | não demonstrada por amostra pequena | 0 | 0.00% (0/3) · aluc. 0 |
| Campo | numero_ctps | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/1) · aluc. 0 |
| Campo | numero_registro | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/1) · aluc. 0 |
| Campo | numero_rg | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/2) · aluc. 0 |
| Campo | orgao_emissor | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/3) · aluc. 0 |
| Campo | serie_ctps | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/1) · aluc. 0 |
| Campo | uf_ctps | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/1) · aluc. 0 |
| Campo | uf_emissao | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/3) · aluc. 0 |
| Campo | validade | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/1) · aluc. 0 |
| Subtipo | CNH | 6 | 0.00% (0/6) | 0.00% – 45.93% | não demonstrada por amostra pequena | 0 | 0.00% (0/6) · aluc. 0 |
| Subtipo | CPF_COMPROVANTE | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/1) · aluc. 0 |
| Subtipo | CTPS_FISICA | 3 | 0.00% (0/3) | 0.00% – 70.76% | não demonstrada por amostra pequena | 0 | 0.00% (0/3) · aluc. 0 |
| Subtipo | RG_ANTIGO | 6 | 0.00% (0/6) | 0.00% – 45.93% | não demonstrada por amostra pequena | 0 | 0.00% (0/14) · aluc. 0 |
| UF | NAO_IDENTIFICADO | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/1) · aluc. 0 |
| UF | SP | 15 | 0.00% (0/15) | 0.00% – 21.80% | não demonstrada por amostra pequena | 0 | 0.00% (0/23) · aluc. 0 |
| Qualidade | foto | 9 | 0.00% (0/9) | 0.00% – 33.63% | não demonstrada por amostra pequena | 0 | 0.00% (0/17) · aluc. 0 |
| Qualidade | print | 7 | 0.00% (0/7) | 0.00% – 40.96% | não demonstrada por amostra pequena | 0 | 0.00% (0/7) · aluc. 0 |

## Comparação com os baselines

Esteira completa de cada partição × modo medição da mesma rodada e de cada baseline da Fase 1 (sem segundo leitor). Na medição, "aprovado" é todo campo `LEGIVEL` do VLM principal; taxa de aprovação e de revisão só valem para a esteira.

> **Aviso:** nenhum baseline informado (`--baseline`).

| Métrica | Esteira ajuste | Medição ajuste |
|---|---|---|
| Partição | ajuste | ajuste |
| Leitor visual | openai:gpt-6.1-terra | openai:gpt-6.1-terra |
| Documentos | 6 | 6 |
| Erro escapado (críticos aprovados) | 0.00% (0/16) | 0.00% (0/24) |
| Limite sup. 95% · status | 17.07% · não demonstrada por amostra pequena | 11.73% · não demonstrada por amostra pequena |
| Alucinações em críticos aprovados | 0 | 0 |
| Alucinação: limite sup. 95% · status | 17.07% · não demonstrada por amostra pequena | 5.03% · não demonstrada por amostra pequena |
| Acurácia dos críticos | 100.00% | 100.00% |
| Taxa de aprovação | 66.67% | — |
| Taxa de revisão | 33.33% | — |
| Taxa de 422 | 0.00% | 0.00% |
| Custo médio · p95 | R$ 0.0327 · R$ 0.0454 | R$ 0.0327 · R$ 0.0454 |
| Latência total p50 · p95 | 14368 ms · 21961 ms | 14368 ms · 21961 ms |

## Revisão, 422, ancoragem e releitura

422 por motivo conta ocorrências de motivo ÷ documentos (um documento pode ter mais de um motivo). Ancoragem: campos impressos lidos pelo VLM e ancorados no OCR, antes e depois da releitura. Releitura: críticos relidos ÷ críticos lidos.

| Métrica | ajuste |
|---|---|
| Documentos | 6 |
| Desfechos | APROVADO: 4, REVISAO: 2 |
| Taxa de aprovação | 66.67% |
| Taxa de revisão | 33.33% |
| Taxa de 422 | 0.00% |
| Taxa de erro de provider | 0.00% |
| Taxa de ancoragem (antes da releitura) | 88.64% |
| Taxa de ancoragem dos críticos | 95.83% |
| Taxa de ancoragem efetiva | 88.64% |
| Ancorados com valor errado | 0 |
| Taxa de releitura (críticos) | 4.17% (1/24) |
| Documentos com releitura | 16.67% |
| Releituras não executadas | 0 |
| Corrigidos pela releitura | 0 |

## Custo e latência

| Métrica | ajuste |
|---|---|
| Custo médio por documento (meta < R$ 0,15) | R$ 0.0327 |
| Custo p95 | R$ 0.0454 |
| Custo total | R$ 0.1959 |
| Custo do plano (mesma configuração) | R$ 0.0400 |
| Custo da escalada por documento | R$ 0.0008 |
| Latência total p50 · p95 | 14368 ms · 21961 ms |
| Latência preprocessamento p50 · p95 | 168 ms · 322 ms |
| Latência visual_total p50 · p95 | 12261 ms · 16226 ms |
| Latência leitura_texto p50 · p95 | 11231 ms · 15481 ms |
| Latência ancoragem p50 · p95 | 50 ms · 490 ms |
| Latência releitura p50 · p95 | 0 ms · 1893 ms |

## Erros escapados e alucinações: casos

Cada campo crítico errado ou inventado num documento aprovado (inclui as variantes do campo apagado), com a etapa que deixou passar (decisão 115). A sugestão é fixa por categoria; a proposta de correção é escrita à mão e validada na partição de ajuste.

### Ajuste · real-ocr-v2-terra-paddleocr-medium

| Etapa que deixou passar | Casos |
|---|---|
| CAMPO_APAGADO | 0 |
| RELEITURA_INTRODUZIU | 0 |
| DUPLA_LEITURA_CONCORDOU_ERRADO | 0 |
| ANCORAGEM_TOLERANTE_CONFUSAO | 0 |
| ANCORAGEM_TOLERANTE_PONTUACAO | 0 |
| REGRAS_NAO_PEGARAM | 0 |
| VLM_ERROU_OCR_CONFIRMOU | 0 |
| OUTRA | 0 |

Nenhum erro escapado nem alucinação em campo crítico aprovado.

## Por que não aprovou

Lido do rastro da esteira, sem novas chamadas, nos documentos originais (sem as variantes do campo apagado). Bloqueios: as razões de `Decisao.bloqueios` de cada campo crítico (um campo pode ter mais de uma). Ancoragem: status · `detalhe` antes da releitura (→ efetiva, quando a releitura a muda). Validação: status · motivos · regras que não deram `VALIDO`. Releitura: `EXECUTADA` (disparo · concordância e leituras que concordaram), `NAO_EXECUTADA` (disparo · por que foi pulada) ou `NAO_DISPARADA` (`sem_leitura`: campo não lido; `sem_disparo`: lido, ancorado e sem dígito verificador inválido, o bloqueio vem das regras). Só ids, nomes de campo e códigos, nunca valores.

### Ajuste · real-ocr-v2-terra-paddleocr-medium

#### Motivos de bloqueio por campo crítico

2 documento(s) em revisão. Por campo crítico: quantos documentos ele bloqueou e quantas vezes cada motivo apareceu; na linha Total, os documentos em revisão.

| Campo | Docs | ancoragem_nao_aplicavel | leitura_ausente | sem_valor_normalizado | validacao_nao_verificavel | ancoragem_parcial |
|---|---|---|---|---|---|---|
| data_expedicao | 1 | 1 | 1 | 1 | 1 | 0 |
| data_nascimento | 2 | 1 | 1 | 1 | 1 | 1 |
| nome | 1 | 1 | 1 | 1 | 1 | 0 |
| numero_rg | 1 | 1 | 1 | 1 | 1 | 0 |
| **Total** | 2 | 4 | 4 | 4 | 4 | 1 |

#### Detalhe da ancoragem dos críticos lidos

Campos críticos impressos lidos pelo VLM (`LEGIVEL` ou `PARCIAL`), em todos os desfechos, antes da releitura. `exato` e `deduzido:…` ancoram; os outros ficam `PARCIAL` ou `NAO_ANCORADO`.

| Grupo | Valor | Lidos | exato | deduzido:orgao | deduzido:carimbo | deduzido:estado | sem_rotulo |
|---|---|---|---|---|---|---|---|
| geral | — | 24 | 15 | 4 | 2 | 2 | 1 |
| subtipo | CNH | 6 | 6 | 0 | 0 | 0 | 0 |
| subtipo | CPF_COMPROVANTE | 1 | 1 | 0 | 0 | 0 | 0 |
| subtipo | CTPS_FISICA | 3 | 1 | 0 | 2 | 0 | 0 |
| subtipo | RG_ANTIGO | 14 | 7 | 4 | 0 | 2 | 1 |
| campo | categoria | 1 | 1 | 0 | 0 | 0 | 0 |
| campo | cpf | 2 | 2 | 0 | 0 | 0 | 0 |
| campo | data_expedicao | 2 | 2 | 0 | 0 | 0 | 0 |
| campo | data_nascimento | 3 | 2 | 0 | 0 | 0 | 1 |
| campo | nome | 3 | 3 | 0 | 0 | 0 | 0 |
| campo | numero_ctps | 1 | 1 | 0 | 0 | 0 | 0 |
| campo | numero_registro | 1 | 1 | 0 | 0 | 0 | 0 |
| campo | numero_rg | 2 | 2 | 0 | 0 | 0 | 0 |
| campo | orgao_emissor | 3 | 0 | 3 | 0 | 0 | 0 |
| campo | serie_ctps | 1 | 0 | 0 | 1 | 0 | 0 |
| campo | uf_ctps | 1 | 0 | 0 | 1 | 0 | 0 |
| campo | uf_emissao | 3 | 0 | 1 | 0 | 2 | 0 |
| campo | validade | 1 | 1 | 0 | 0 | 0 | 0 |

#### Documentos não aprovados

Motivos: em `REVISAO`, os campos críticos que bloquearam; em 422 e erro, os códigos (com o campo, quando há).

| Id | Subtipo | UF | Lado | Qualidade | Desfecho | Motivos |
|---|---|---|---|---|---|---|
| d537e5a3eea9 | RG_ANTIGO | SP | FRENTE | foto | REVISAO | numero_rg, data_expedicao, nome, data_nascimento |
| fe97558ef068 | RG_ANTIGO | SP | FRENTE_E_VERSO | foto | REVISAO | data_nascimento |

#### Campos críticos que bloquearam a aprovação

| Id | Campo | Bloqueios | Leitura | Ancoragem | Validação | Releitura |
|---|---|---|---|---|---|---|
| d537e5a3eea9 | numero_rg | leitura_ausente, sem_valor_normalizado, ancoragem_nao_aplicavel, validacao_nao_verificavel | AUSENTE | NAO_APLICAVEL · sem_leitura | NAO_VERIFICAVEL | NAO_DISPARADA · sem_leitura |
| d537e5a3eea9 | data_expedicao | leitura_ausente, sem_valor_normalizado, ancoragem_nao_aplicavel, validacao_nao_verificavel | AUSENTE | NAO_APLICAVEL · sem_leitura | NAO_VERIFICAVEL | NAO_DISPARADA · sem_leitura |
| d537e5a3eea9 | nome | leitura_ausente, sem_valor_normalizado, ancoragem_nao_aplicavel, validacao_nao_verificavel | AUSENTE | NAO_APLICAVEL · sem_leitura | NAO_VERIFICAVEL | NAO_DISPARADA · sem_leitura |
| d537e5a3eea9 | data_nascimento | leitura_ausente, sem_valor_normalizado, ancoragem_nao_aplicavel, validacao_nao_verificavel | AUSENTE | NAO_APLICAVEL · sem_leitura | NAO_VERIFICAVEL | NAO_DISPARADA · sem_leitura |
| fe97558ef068 | data_nascimento | ancoragem_parcial | LEGIVEL | PARCIAL · sem_rotulo | VALIDO | EXECUTADA · ANCORAGEM_PARCIAL · 2_DE_3 (vlm, releitura) |

## Efeito das opções em aberto: NAO_VERIFICAVEL e campo AUSENTE

Decisão recalculada (decisão 122) em cada combinação de `APROVAR_CRITICO_NAO_VERIFICAVEL` × `CRITICO_AUSENTE`, com as mesmas leituras da rodada. Δ revisão é em pontos percentuais contra a opção da rodada. 422 por motivo conta documentos (decisão 123).

### Ajuste · real-ocr-v2-terra-paddleocr-medium

| Opção | Aprovado | Revisão | Δ revisão | 422 | 422 por motivo | Erro escapado | Alucinações em críticos aprovados |
|---|---|---|---|---|---|---|---|
| NAO_VERIFICAVEL bloqueia · AUSENTE revisão (rodada) | 66.67% (4) | 33.33% (2) | +0.00 pp | 0.00% (0) | — | 0.00% (0/16) | 0 |
| NAO_VERIFICAVEL bloqueia · AUSENTE 422 | 66.67% (4) | 16.67% (1) | -16.67 pp | 16.67% (1) | CAMPO_CRITICO_AUSENTE: 1 | 0.00% (0/16) | 0 |
| NAO_VERIFICAVEL aprova · AUSENTE revisão | 66.67% (4) | 33.33% (2) | +0.00 pp | 0.00% (0) | — | 0.00% (0/16) | 0 |
| NAO_VERIFICAVEL aprova · AUSENTE 422 | 66.67% (4) | 16.67% (1) | -16.67 pp | 16.67% (1) | CAMPO_CRITICO_AUSENTE: 1 | 0.00% (0/16) | 0 |

## Análise

**Evolução nas cinco rodadas reais** (mesmas 6 imagens, partição de ajuste; não há holdout
neste lote):

| Rodada | Mudança (decisões) | Aprovados / revisão / 422 | Críticos aprovados | Ancoragem dos críticos | Releituras executadas | Erro escapado · alucinação |
|---|---|---|---|---|---|---|
| 1 | normalização do órgão, série da CTPS, UF por nome (129 a 134) | 1 / 4 / 1 | 1 | 29% | 0 (12 não executadas) | 0 · 0 |
| 2 | campos deduzidos, rótulo em duas linhas, valor acima da linha (135 a 139) | 2 / 3 / 1 | 4 | 94% | 0 | 0 · 0 |
| 3 | prompt: órgão e UF pelo órgão impresso (140) | 3 / 2 / 1 | 10 | 89% | 0 | 0 · 0 |
| 4 | documento cortado segue pela esteira (141) | 4 / 2 / 0 | 16 | 92% | 0 (2 não executadas) | 0 · 0 |
| 5 | releitura com esforço próprio (142); L1 fechada por padrão (146, 148) | 4 / 2 / 0 | 16 | 96% | 1 de 1 | 0 · 0 |

- **Nenhum erro escapado nem alucinação aprovada** em nenhuma rodada. Com 16 críticos aprovados,
  o limite superior do erro escapado é 17%: a meta de 0,5% exige cerca de 600 críticos
  aprovados. O modo medição (só o VLM) errou 1 crítico em 24 na rodada 4 (órgão na frente do
  RG) e nenhum na rodada 5: a leitura do VLM varia entre rodadas.
- **A releitura funciona com a OpenAI real desde a rodada 5** (decisão 142): 1 releitura,
  sem falha, a R$ 0,0008 por documento. Ela não mudou o desfecho: no RG frente e verso, a
  data de nascimento tem o rótulo apagado (`PARCIAL · sem_rotulo`); o VLM principal e a
  escalada concordam ("2 de 3"), mas o OCR não entra na concordância porque, sem o rótulo, o
  valor dele fica fora da região. O OCR **lê o mesmo valor** (é por isso que a ancoragem dá
  `PARCIAL` e não `NAO_ANCORADO`). O caso cai na decisão em aberto do `CLAUDE.md` ("duas de
  três sem o OCR basta?"), hoje resolvida como revisão.
- **L1 fechada sem custo neste lote** (`sem_rotulo_alheio`): os desfechos não mudaram.
- **O que vai para revisão:** a frente do RG antigo (correto: os outros críticos não existem
  nela) e o RG frente e verso (acima).
- **Custo e latência:** R$ 0,033 por documento (plano: R$ 0,040; meta: < R$ 0,15), p95 de
  R$ 0,045; latência p95 de 22 s, dominada pelo PaddleOCR em CPU (p50 de 11,2 s) e pela
  leitura visual (p50 de 12,3 s), em paralelo; a releitura soma até 1,9 s quando roda.
- **Opções em aberto:** com `CRITICO_AUSENTE=422`, a frente do RG sairia como 422
  `CAMPO_CRITICO_AUSENTE` (−16,7 pp de revisão), sem efeito no erro escapado.
  `APROVAR_CRITICO_NAO_VERIFICAVEL` não muda nada neste lote.

## Próximos passos

1. **Gabarito com volume:** cerca de 1.400 a 2.000 documentos, com dupla conferência,
   distribuídos como a produção (subtipo × UF × qualidade), particionados uma única vez.
2. **Decisão em aberto, agora com um caso real:** quando o OCR lê o mesmo valor, mas sem o
   rótulo por perto (rótulo apagado), e o VLM principal e a escalada concordam, o campo pode
   ser aprovado? Hoje vai para revisão.
3. **Baseline da Fase 1 sobre o gabarito real** (4 configurações sem segundo leitor) e só
   então a rodada do portão; holdout uma única vez, com a configuração congelada.
4. **Calibração** dos limiares de qualidade e da ancoragem na partição de ajuste do gabarito
   real, com a seção "Por que não aprovou" (decisão 143).

> **Holdout:** nada é ajustado olhando o holdout. Se o portão não passar, as mudanças são propostas, validadas na partição de ajuste e mostradas antes de aplicar.
