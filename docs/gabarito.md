# Gabarito: formato, partição e ferramentas

O gabarito real contém dados pessoais e **nunca entra no git**. Ele fica fora do repositório
(ou em `gabarito/`, que está no `.gitignore`), e o avaliador o lê pelo caminho do manifesto
no arquivo de configuração da rodada.

## Manifesto (JSONL)

Uma linha por imagem; `arquivo` é relativo ao diretório do manifesto.

```json
{"arquivo": "rg/0001_verso.jpg", "sha256": "…", "tipo_documento": "IDENTITY_DOCUMENT",
 "subtipo": "RG_ANTIGO", "uf": "SP", "lado": "VERSO", "qualidade": "foto",
 "particao": "ajuste",
 "campos": {
   "numero_rg": {"valor": "12.345.678-9", "caixa": [410, 220, 260, 38]},
   "cpf":       {"status": "AUSENTE"},
   "data_expedicao": {"status": "ILEGIVEL"}
 },
 "origem": "importado:gabarito.csv"}
```

| Chave | Valores |
|---|---|
| `tipo_documento`, `subtipo`, `uf`, `lado` | mesmos enums do contrato |
| `qualidade` | `foto` · `xerox` · `print` |
| `particao` | `ajuste` · `holdout` (atribuída uma vez, nunca muda) |
| `campos.<nome>.valor` | valor conferido; comparado depois de passar pelo normalizador do campo |
| `campos.<nome>.status` | `AUSENTE` ou `ILEGIVEL`: qualquer valor devolvido conta como alucinação |
| `campos.<nome>.caixa` | opcional, `[x, y, largura, altura]` com orientação EXIF aplicada; serve ao teste do campo apagado |
| `origem` | de onde veio o item (importação, revisão conferida, sintético) |
| `variante_de`, `campo_apagado` | só nas variantes geradas pelo teste do campo apagado |

Os nomes de campo são os de `app/schemas/campos.py`; campo fora do subtipo é recusado.
Campo que não aparece no manifesto não é avaliado.
`gabarito validar` reports a critical field that is missing (see **What `validar` checks**).

## Partição holdout

- Estrato: subtipo × UF × qualidade.
- Cada estrato recebe `⌊20% × total⌋` vagas no holdout; as vagas que faltam para 20% do
  gabarito vão aos estratos com maior resto, com desempate pelo hash do estrato.
- Dentro do estrato, os itens são ordenados pelo sha256 do arquivo: a escolha é
  determinística e não depende da ordem do manifesto.
- Itens que já têm partição não mudam; casos novos (semanais) são particionados entre si.
- **Nada é ajustado olhando o holdout.** Ele só fornece o número final de cada relatório.

## Comandos

```bash
uv run gabarito modelo       --saida docs/modelo-gabarito   # modelos em branco, um CSV por subtipo
uv run gabarito importar-csv --csv <pasta ou CSV> [--csv …] --imagens <dir> --saida <dir>/manifesto.jsonl
uv run gabarito particionar  --manifesto <dir>/manifesto.jsonl
uv run gabarito validar      --manifesto <dir>/manifesto.jsonl
uv run gabarito estratificar --manifesto <dir>/manifesto.jsonl --saida saidas/estratificacao
uv run gabarito apagar-campos --manifesto <dir>/manifesto.jsonl --saida saidas/variantes [--ocr]
uv run avaliar --config <rodada.toml> --particao ajuste
uv run avaliar --config <rodada.toml> --particao ajuste --estimar [--base <relatorio.json>]
               [--taxa-releitura 0.6] [--orcamento-brl 50] [--gabarito <manifesto.jsonl>]
uv run portao --ajuste <ajuste>/relatorio.json [--holdout <holdout>/relatorio.json]
              [--baseline <fase1>/relatorio.json ...] --saida <rascunho.md>
uv run comparar <a>/relatorio.json <b>/relatorio.json [--saida <comparacao.md>]
```

`comparar` shows the full pipeline's escaped error (with its 95% upper limit and status) and
hallucinations in approved critical fields in rows marked "(esteira)", apart from the
"(medição)" rows, plus the approval, review, anchoring and re-read rates; a key an older
`relatorio.json` lacks shows as "—". A note under the table says whether every run evaluated
the same originals ("mesmos itens", or "itens diferentes" with the count only in each run),
or "—" when a report predates `execucao.ids_itens`.

**An invalid manifest line.** Every command that reads the manifest (`particionar`,
`validar`, `estratificar`, `apagar-campos`, `importar-csv` over an existing `--saida`,
`revisao importar` and `avaliar`) stops with exit code 2 and changes nothing when a line
does not validate. The message names the file, the line and, for each problem, the field
path and the error type, never the value: `manifesto.jsonl:2: campos.cpf.valor: string_type`.
A key the code does not define shows as `?`, and a line that is not UTF-8 (a manifest saved
in Latin-1 by a spreadsheet) as `json_invalid`.

**What `validar` checks.** Once every line validates, `validar` prints each problem on its
own line, then `ok` or the count (`3 problemas`), and exits with code 1 when there is any:

- each file exists, matches its `sha256` and is not the same image as another item;
- each critical field of the subtype is in `campos`. A blank critical cell in the CSV drops
  the field from the manifest, and the evaluator only scores the fields it finds there: a
  wrong value approved in that field would go uncounted, and the field would leave the
  denominator of the escaped error. `AUSENTE` and `ILEGIVEL` are answers, not blanks;
- each `valor` passes the field normaliser. A value it rejects (a date a spreadsheet turned
  into `5/7/2001`, a CPF read as a number that lost its leading zero, a `?` for a doubtful
  character) is compared as raw text and, apart from an ISO date, can never equal what
  the system returns, so an approved document would count it as an escaped error.

The content problems name the file and the field, never the value:
`cpf/0001.png: campo crítico cpf vazio (preencha o valor, AUSENTE ou ILEGIVEL)` and
`cpf/0001.png: campo data_nascimento com valor que o normalizador DATA recusa`. `avaliar`
does not run these checks: run `validar` after each import.

### Rascunho do relatório do Portão 2+3

`uv run portao` (`avaliacao/portao.py`) só lê os `relatorio.json` (não roda a esteira nem
recalcula métricas) e escreve o rascunho de `docs/relatorios/portao-2-3.md`: rodadas e
`versao_pipeline` (com aviso em destaque se ajuste e holdout divergirem), veredito
estatístico (decisões 119 a 121; provisório, sobre o ajuste, enquanto não houver holdout),
erro escapado e alucinação por campo, subtipo, UF e qualidade contra o modo medição da
rodada e dos baselines da mesma partição, comparação lado a lado com os baselines da Fase 1
(sem segundo leitor), revisão, 422 por motivo, ancoragem e releitura, custo e latência,
casos do diagnóstico com a coluna "Proposta de correção" e o efeito das opções de
`NAO_VERIFICAVEL` e `AUSENTE`. Análise, próximos passos e as propostas ficam marcados
`_a escrever_`. Um `relatorio.json` antigo sem alguma chave tem a seção omitida, com aviso.

**Invalid verdict and warnings.** The holdout verdict line keeps the statistical result but
adds an "Inválido" sentence for each reason the number cannot close the gate: the holdout's
`versao_pipeline` differs from the tuning run's; the report passed as `--holdout` is from
another partition (`execucao.particao` is not `holdout`); or the run was cut short by the
budget cap, with the processed and expected counts (originals plus erased-field variants).
A run counts as cut short when `execucao.orcamento.interrompida` is true, unless the counts
show every document processed and no call refused: spend can pass the cap on in-flight
calls after the last document. With the counts missing, it stays cut short.

For the tuning and holdout runs, the draft also warns, in the document and on stderr, when:
the run was cut short by the budget (for the tuning run this warning is the only effect);
the erased-field test generated no variants (`execucao.variantes` is 0), so the
hallucination target was checked without it; or documents or variants ended in
`ERRO_PROVIDER`, which leaves them out of the verdict without counting as escaped errors or
hallucinations. The erased-field warning names what the run recorded:
`campo_apagado_pulados_sem_caixa` (no box in the ground truth and, with
`usar_ocr_sem_caixa = true`, none found by the OCR either), `campo_apagado_pulados_formato`
(PDF documents), or neither, as with `ativo = false`. It also warns when variants were
generated but some or all of their erased fields never reached the VLM read
(`metricas.campo_apagado.lidas` below `campos_apagados`), with the counts and the reasons;
with none read, it says the hallucination was not measured. A `relatorio.json` from before
`lidas` existed gets no such warning. These warnings do not change the verdict.

Each run records in `execucao` the short sha256 ids of the originals it evaluated
(`ids_itens`, sorted, without the erased-field variants) and the rules date it used
(`regras_data_processamento`, with `regras_data_fixada` false when it was the day of the
run). The draft warns, by count and never by id, when the tuning and holdout runs share any
item, and when a baseline's ids differ from those of the run of its partition (the tuning
run when none matches); reports without `ids_itens` get neither warning.

### Estimativa de custo e orçamento

`--estimar` não chama nenhum provider (nem monta a esteira): lê o manifesto e o tamanho das
imagens e imprime as imagens da partição, as variantes do campo apagado, as chamadas
previstas por etapa (leitura única, ou classificação + extração; releitura), os tokens por
chamada e o custo em US$ e R$, médio por documento e total, em faixa baixa / central / alta.
A lógica está em `avaliacao/estimativa.py`.

- **Tokens.** Com `--base` (ou `[estimativa] base` na rodada, relativo ao `.toml`), as
  médias medidas no `relatorio.json` de uma rodada anterior, por etapa, quando o modelo é
  o mesmo. Sem base: o plano (1.500 de instruções e schema + imagem; 600 de saída), com a
  imagem contada pela regra do modelo (`MODELOS_IMAGEM`) no tamanho que vai ao provider e
  o texto nunca abaixo do prompt + schema reais (~4 caracteres por token).
- **Releitura.** `taxa_releitura` releituras por documento: o valor configurado, senão o
  medido na base, senão 0,6 (plano: 30% dos documentos com dois campos relidos). Faixa da
  metade ao dobro. Sem leitor de texto (`nenhum`) não há releitura.
- **Faixa.** Tokens ± `folga_tokens` (25%; a alta usa o p95 medido se for maior) e, sem
  caixa no gabarito com `usar_ocr_sem_caixa`, a baixa só conta as variantes certas.
- **Preço.** `PRECOS_MODELOS`, fator do modo (`--modo batch|flex`) e `CAMBIO_USD_BRL`.

`orcamento_brl` na rodada (ou `--orcamento-brl`) é um teto em R$:

- antes de começar, se a estimativa **alta** passar do teto, a rodada não começa (código 3);
- durante a rodada, o custo medido de cada chamada é somado; quando passa do teto, nenhuma
  chamada nova sai, os documentos restantes não são processados e o relatório é gravado com
  o que foi feito e a marca `execucao.orcamento.interrompida` (código 3). As chamadas que já
  estavam em voo terminam e são cobradas: o excedente aceito é o delas (até `concorrencia`
  documentos, cada um com a leitura ou as releituras em paralelo). No modo Batch todo o lote
  está em voo; ali vale o bloqueio pela estimativa;
- com provider `fake` o custo é zero e nada é bloqueado.

```toml
orcamento_brl = 50.0

[estimativa]
base = "../../saidas/avaliacoes/<rodada anterior>/relatorio.json"
taxa_releitura = 0.6
folga_tokens = 0.25
```

**Billed calls without a usable response.** A call the provider billed whose response was
unusable (incomplete, refused, invalid JSON or outside the schema) counts like any other: in
the document's `custo_brl`, in the budget guard (`orcamento_brl`), in the per-stage stats
(`metricas.tokens`, where `sem_resposta_utilizavel` says how many) and therefore in the
estimate base (`--base`). `escalada.documentos_com_releitura` and its rate come from
`custo_releitura_brl > 0`, so they mean "documents with a billed re-read", whether or not the
re-read gave a usable answer; such a document can also count under "Releituras não
executadas". A `relatorio.json` written before this change undercounts cost and is not
directly comparable on cost with later ones. That includes runs passed to `portao
--baseline` and `comparar`, and the preliminary Gate 2+3 report
(`docs/relatorios/portao-2-3-preliminar.md`).

Modelos em branco para preencher (um CSV por subtipo, `;` e UTF-8, abrem no Excel) e as
instruções de preenchimento estão em `docs/modelo-gabarito/`; o `importar-csv` lê a pasta
inteira. Um exemplo completo, com dados fictícios, está em `docs/exemplos/exemplo-gabarito/` (CSV de
entrada, manifesto gerado e regras de preenchimento).

O importador lê um CSV com as colunas `arquivo, tipo_documento, subtipo, uf, lado,
qualidade[, particao]`, mais `campo:<nome>` (valor, `AUSENTE` ou `ILEGIVEL`) e, opcional,
`caixa:<nome>` (`x,y,largura,altura`). Ele nunca altera os originais. Se o gabarito
existente estiver em outro formato, basta escrever outro leitor para o mesmo manifesto.

**A CSV that cannot be read.** A file that cannot be opened, is not UTF-8, is empty, has a
blank line 1, has neither `,` nor `;` in its header, lacks a required column, repeats a
column, or has a quote left open (or a cell with a line break) is one more problem, like a bad
row: it names the file and the kind of problem, never a cell value
(`lote.csv: colunas obrigatórias ausentes: arquivo`, `lote.csv: não é UTF-8 (salve como CSV
UTF-8)`). None of its rows is imported, the other CSVs still are, and the run exits with
code 1. The file does not count as read, so its old items stay as they are, even with
`--remover-ausentes`. A UTF-8 BOM, which Excel's "CSV UTF-8" adds, is fine, and so is a
quote doubled inside a quoted cell, as Excel saves one: `"A ""B"" C"` reads as `A "B" C`. A
row with a cell too many or too few is refused on its own (`lote.csv: linha 3: ValueError: 9
células para 8 colunas no cabeçalho`), since every value after the gap would land in another
column; empty cells past the last column are fine. A row of only blank cells, as Excel leaves
at the end, is skipped, but a row with any value and a blank `arquivo` is refused on its own
(`lote.csv: linha 5: ValueError: arquivo vazio`) instead of being dropped in silence.

**Re-importing a grown batch.** When `--saida` already exists, `importar-csv` merges with it
(`mesclar_com_anterior` in `avaliacao/importador.py`) instead of starting over, and by
default it drops nothing: every previous item stays, partition included. A row takes the
partition of the old imported item with the same image and `arquivo`; failing that, of the
item with the same image (a renamed file); failing that, of the item with the same `arquivo`
(a re-scan, reported as `imagem mudou: <arquivo>`, plus `; partição mantida` when it had
one). A row whose file now holds another image while that file's old item is replaced by no
row (another row's image saved over it, for example) is reported and not added, and the old
item keeps its partition. A `particao` in the CSV that differs from the assigned one is
reported as a problem and ignored, and so is a row whose image old items under other names
have in different partitions. Items that did not come from a CSV, such as reviewed cases
(`origem = "revisao:…"`), are kept, and a CSV row with the same image is reported and not
added. A CSV is known only by its file name, and every delivery names its CSVs after the
subtype, so old items with no row in this run are only listed: by `arquivo` when their
`origem` names a CSV read now, as a count otherwise. `--remover-ausentes` drops the ones
listed by `arquivo` and lists what it removed, but never when the run reports a problem
(exit code 1), because a row that failed to import is not a removed row. A row removed this
way that comes back later is a new item and is partitioned again. If the existing manifest
cannot be read, nothing is written (exit code 2).

## Teste do campo apagado

Para cada item, um campo crítico com valor (escolhido pelo hash; configurável) é borrado
(`ILEGIVEL`) ou apagado com a cor do fundo (`AUSENTE`). Qualquer valor devolvido nesse
campo é alucinação. Sem `caixa` no gabarito, o `LocalizadorValorPorOCR` procura o valor
conferido nas palavras do OCR configurado (PaddleOCR): `--ocr` no comando, ou
`usar_ocr_sem_caixa = true` na seção `[campo_apagado]` da rodada.

**On the synthetic ground truth.** `uv run gabarito sintetico` also records, for every
variant that `avaliar` can generate (any `campos_por_item` and methods), what a correct
reader returns: the erased field `ILEGIVEL` or `AUSENTE`, the OCR without the words inside
the erased box, everything else as in the original. So `make avaliar` exercises the test
instead of refusing every variant with `NENHUM_DOCUMENTO`.

**Read, not just zero.** Only an erased field whose read the pipeline used measures
hallucination. A variant refused before the pipeline uses the read (quality rejection,
`NENHUM_DOCUMENTO`, `TIPO_DIVERGENTE`, provider error; with one stage the VLM may already
have transcribed) measures nothing; one refused after it (`CAMPO_CRITICO_ILEGIVEL`,
`LADO_SEM_DADOS`) is a valid measurement. The `metricas.campo_apagado` block of
`relatorio.json` has `lidas` (erased fields read by the VLM), `motivos_nao_lidas` (failure
reason → count for the others, `nao_lida` when no reason was recorded; counted per reason,
so the sum can exceed the unread count) and `taxa_alucinacao` = `alucinacoes / lidas`, `null` when nothing was read. The
report line shows "lidas L de N" and, with `L = 0`, "não medido" instead of a 0% rate.

## Casos em revisão viram gabarito

Os casos que a esteira mandou para revisão são conferidos por uma pessoa e entram no
gabarito, na partição de ajuste por padrão, com `origem = "revisao:<id_caso>"`.

```bash
uv run revisao exportar --destino saidas/revisao
uv run revisao importar --caso saidas/revisao/<id_caso> --gabarito <dir_gabarito>
```

`exportar` grava, por caso pendente, a imagem recebida, os recortes, `leituras.json` (o que
a esteira leu) e `correcao.json`, um modelo em branco. Quem confere preenche `qualidade` e,
em cada campo, `status` (`LEGIVEL`, `AUSENTE` ou `ILEGIVEL`) e `valor` (só em `LEGIVEL`),
corrigindo `subtipo`, `uf` e `lado` se preciso. `importar` valida, confere o sha256 da
imagem, copia para `imagens/revisao/`, acrescenta ao manifesto e marca o caso como
`CONFERIDO` (`--sem-banco` pula essa marcação; `--particao holdout` só com motivo). A pasta
exportada tem dados pessoais: fica fora do git e é apagada depois da conferência.

**An invalid correction.** `importar` stops with exit code 1 and writes nothing when
`correcao.json` does not validate. Like an invalid manifest line, the message names, for
each problem, the field path and the error type, never the value:
`correcao.json inválido: campos.cpf.valor: string_type`. A key the code does not define
shows as `?`, also among the fields outside the subtype (`campos fora do subtipo
CPF_CARTAO: ['?', 'orgao_emissor']`), and a file that is not UTF-8 as `json_invalid`.
It also stops before writing when the case is no longer in the database (removed by
`limpeza` after its TTL, or another `DATABASE_URL`); `--sem-banco` imports it without the
mark.
