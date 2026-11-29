# Portão 2+3 · relatório preliminar (primeiro lote real, 6 imagens)

> **Preliminar, não é o portão.** O lote tem 6 imagens de 3 pessoas, todas de SP, conferidas
> por uma pessoa só (decisão 133) e todas na partição de ajuste: não há holdout nem baseline
> da Fase 1 sobre o gabarito real. Serve de teste de fumaça da esteira real (OpenAI
> gpt-6.1-terra + escalada gpt-6.1-sol, PaddleOCR medium) e para achar problemas antes do
> gabarito com volume. O `docs/relatorios/portao-2-3.md` sai só com esse gabarito.

Rascunho gerado em 2026-11-29 por `uv run portao` a partir dos `relatorio.json` das rodadas. Os números são lidos dos relatórios, sem recálculo. As células e seções marcadas _a escrever_ são preenchidas à mão.

Meta do portão: **zero alucinação em campos críticos aprovados** e **erro escapado abaixo de 0,5%**.

> **Holdout:** nada é ajustado olhando o holdout. Se o portão não passar, as mudanças são propostas, validadas na partição de ajuste e mostradas antes de aplicar.

## Rodadas

| Papel | Nome | Partição | Data | Documentos | Variantes | versao_pipeline |
|---|---|---|---|---|---|---|
| ajuste | real-ocr-v2-terra-paddleocr-medium | ajuste | 2026-11-28T22:42:57.478755+00:00 | 6 | 8 | `0.1.0+openai:gpt-6.1-terra+escalada:gpt-6.1-sol+desenho:unico+raciocinio:none+ocr:paddleocr+prompt:c70c2712+schemas:0.6+ancoragem:1.0+regras:1.0-c5080cb5` |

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
| geral | — | 16 | 0.00% (0/16) | 0.00% – 20.59% | não demonstrada por amostra pequena | 0 | 4.17% (1/24) · aluc. 0 |
| Campo | categoria | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/1) · aluc. 0 |
| Campo | cpf | 2 | 0.00% (0/2) | 0.00% – 84.19% | não demonstrada por amostra pequena | 0 | 0.00% (0/2) · aluc. 0 |
| Campo | data_expedicao | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/2) · aluc. 0 |
| Campo | data_nascimento | 2 | 0.00% (0/2) | 0.00% – 84.19% | não demonstrada por amostra pequena | 0 | 0.00% (0/3) · aluc. 0 |
| Campo | nome | 2 | 0.00% (0/2) | 0.00% – 84.19% | não demonstrada por amostra pequena | 0 | 0.00% (0/3) · aluc. 0 |
| Campo | numero_ctps | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/1) · aluc. 0 |
| Campo | numero_registro | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/1) · aluc. 0 |
| Campo | numero_rg | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/2) · aluc. 0 |
| Campo | orgao_emissor | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 33.33% (1/3) · aluc. 0 |
| Campo | serie_ctps | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/1) · aluc. 0 |
| Campo | uf_ctps | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/1) · aluc. 0 |
| Campo | uf_emissao | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/3) · aluc. 0 |
| Campo | validade | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/1) · aluc. 0 |
| Subtipo | CNH | 6 | 0.00% (0/6) | 0.00% – 45.93% | não demonstrada por amostra pequena | 0 | 0.00% (0/6) · aluc. 0 |
| Subtipo | CPF_COMPROVANTE | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/1) · aluc. 0 |
| Subtipo | CTPS_FISICA | 3 | 0.00% (0/3) | 0.00% – 70.76% | não demonstrada por amostra pequena | 0 | 0.00% (0/3) · aluc. 0 |
| Subtipo | RG_ANTIGO | 6 | 0.00% (0/6) | 0.00% – 45.93% | não demonstrada por amostra pequena | 0 | 7.14% (1/14) · aluc. 0 |
| UF | NAO_IDENTIFICADO | 1 | 0.00% (0/1) | 0.00% – 97.50% | não demonstrada por amostra pequena | 0 | 0.00% (0/1) · aluc. 0 |
| UF | SP | 15 | 0.00% (0/15) | 0.00% – 21.80% | não demonstrada por amostra pequena | 0 | 4.35% (1/23) · aluc. 0 |
| Qualidade | foto | 9 | 0.00% (0/9) | 0.00% – 33.63% | não demonstrada por amostra pequena | 0 | 5.88% (1/17) · aluc. 0 |
| Qualidade | print | 7 | 0.00% (0/7) | 0.00% – 40.96% | não demonstrada por amostra pequena | 0 | 0.00% (0/7) · aluc. 0 |

## Comparação com os baselines

Esteira completa de cada partição × modo medição da mesma rodada e de cada baseline da Fase 1 (sem segundo leitor). Na medição, "aprovado" é todo campo `LEGIVEL` do VLM principal; taxa de aprovação e de revisão só valem para a esteira.

> **Aviso:** nenhum baseline informado (`--baseline`).

| Métrica | Esteira ajuste | Medição ajuste |
|---|---|---|
| Partição | ajuste | ajuste |
| Leitor visual | openai:gpt-6.1-terra | openai:gpt-6.1-terra |
| Documentos | 6 | 6 |
| Erro escapado (críticos aprovados) | 0.00% (0/16) | 4.17% (1/24) |
| Limite sup. 95% · status | 17.07% · não demonstrada por amostra pequena | 18.29% · violada |
| Alucinações em críticos aprovados | 0 | 0 |
| Alucinação: limite sup. 95% · status | 17.07% · não demonstrada por amostra pequena | 5.12% · não demonstrada por amostra pequena |
| Acurácia dos críticos | 95.83% | 95.83% |
| Taxa de aprovação | 66.67% | — |
| Taxa de revisão | 33.33% | — |
| Taxa de 422 | 0.00% | 0.00% |
| Custo médio · p95 | R$ 0.0318 · R$ 0.0402 | R$ 0.0318 · R$ 0.0402 |
| Latência total p50 · p95 | 12367 ms · 16761 ms | 12367 ms · 16761 ms |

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
| Taxa de ancoragem (antes da releitura) | 86.36% |
| Taxa de ancoragem dos críticos | 91.67% |
| Taxa de ancoragem efetiva | 86.36% |
| Ancorados com valor errado | 0 |
| Taxa de releitura (críticos) | 0.00% (0/24) |
| Documentos com releitura | 0.00% |
| Releituras não executadas | 2 |
| Corrigidos pela releitura | 0 |

## Custo e latência

| Métrica | ajuste |
|---|---|
| Custo médio por documento (meta < R$ 0,15) | R$ 0.0318 |
| Custo p95 | R$ 0.0402 |
| Custo total | R$ 0.1908 |
| Custo do plano (mesma configuração) | R$ 0.0400 |
| Custo da escalada por documento | R$ 0.0000 |
| Latência total p50 · p95 | 12367 ms · 16761 ms |
| Latência preprocessamento p50 · p95 | 116 ms · 210 ms |
| Latência visual_total p50 · p95 | 10482 ms · 13313 ms |
| Latência leitura_texto p50 · p95 | 8816 ms · 10870 ms |
| Latência ancoragem p50 · p95 | 42 ms · 354 ms |
| Latência releitura p50 · p95 | 0 ms · 503 ms |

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

**Evolução nas quatro rodadas reais** (mesmas 6 imagens, partição de ajuste; nenhum ajuste
olhou holdout, que não existe neste lote):

| Rodada | Mudança (decisões) | Aprovados / revisão / 422 | Críticos aprovados | Ancoragem dos críticos | Erro escapado · alucinação |
|---|---|---|---|---|---|
| 1 | normalização canônica do órgão, série da CTPS, UF por nome (129 a 134) | 1 / 4 / 1 | 1 | 29% | 0 · 0 |
| 2 | ancoragem de campos deduzidos, rótulo em duas linhas, valor acima da linha (135 a 139) | 2 / 3 / 1 | 4 | 94% | 0 · 0 |
| 3 | prompt: órgão e UF pelo órgão impresso (140) | 3 / 2 / 1 | 10 | 89% | 0 · 0 |
| 4 | documento cortado segue pela esteira (141) | 4 / 2 / 0 | 16 | 92% | 0 · 0 |

- **Nenhum erro escapado nem alucinação aprovada** em nenhuma rodada. O modo medição (só o VLM)
  errou 1 crítico em 24 na rodada 4 (o órgão na frente do RG), barrado pela ancoragem e pelas
  regras. Com 16 críticos aprovados, o limite superior do erro escapado é 17%: a meta de
  0,5% exige cerca de 600 críticos aprovados.
- **O que ainda vai para revisão:** a frente do RG antigo (correto: ela não tem os demais
  campos críticos) e o RG frente e verso, com a data de nascimento `PARCIAL · sem_rotulo`
  (rótulo apagado, que o OCR não lê) e releitura não executada.
- **A releitura dirigida não rodou em nenhuma rodada real.** Causa achada depois da rodada 4:
  o adaptador mandava `reasoning.effort = "none"` também ao gpt-6.1-sol, que só aceita `low` a
  `max` (400 da API). Corrigido na decisão 142 e conferido com uma chamada real num recorte
  sintético; o efeito no lote real ainda não foi medido. O custo da escalada aparece como
  zero nas rodadas acima por isso.
- **Custo e latência:** R$ 0,032 por documento (plano: R$ 0,040; meta: < R$ 0,15), p95 de
  R$ 0,040; latência p95 de 16,8 s, dominada pelo PaddleOCR em CPU (p50 de 8,8 s) e pela
  leitura visual (p50 de 10,5 s), que correm em paralelo.
- **Opções em aberto:** com `CRITICO_AUSENTE=422`, a frente do RG sairia como 422
  `CAMPO_CRITICO_AUSENTE` em vez de revisão (−16,7 pp de revisão neste lote), sem efeito no erro
  escapado. `APROVAR_CRITICO_NAO_VERIFICAVEL` não muda nada neste lote (todos os RGs são de SP,
  com dígito verificador).

## Próximos passos

1. **Gabarito com volume:** cerca de 1.400 a 2.000 documentos, com dupla conferência,
   distribuídos como a produção (subtipo × UF × qualidade), particionados uma única vez.
2. **Rodada real com a releitura corrigida** (decisão 142) neste lote, para medir a escalada.
3. **Baseline da Fase 1 sobre o gabarito real** (4 configurações sem segundo leitor) e só
   então a rodada do portão; holdout uma única vez, com a configuração congelada.
4. **Lacuna L1 (rótulo vizinho), aguardando decisão:** a ancoragem aceita o `rotulo_visto` do
   VLM, que pode escolher o rótulo de outro campo para ancorar o próprio valor.
5. **Calibração:** limiares de qualidade e da ancoragem na partição de ajuste do gabarito real;
   a seção "Por que não aprovou" (decisão 143) mostra os bloqueios por campo e por detalhe
   da ancoragem.

> **Holdout:** nada é ajustado olhando o holdout. Se o portão não passar, as mudanças são propostas, validadas na partição de ajuste e mostradas antes de aplicar.
