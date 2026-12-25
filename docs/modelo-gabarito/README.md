# Gabarito: modelos para preencher e instruções

O gabarito é o conjunto de imagens reais de documentos com o valor de cada campo conferido
por uma pessoa. É contra ele que o sistema mede o erro que escapa e decide se pode ir para
produção (Portão 2+3). Um gabarito errado faz o sistema parecer melhor ou pior do que é:
capriche na conferência.

Nesta pasta:

| Arquivo | Para quê |
|---|---|
| `RG_ANTIGO.csv`, `RG_2018_2022.csv`, `CIN.csv`, `CNH.csv` | documento de identidade |
| `CPF_CARTAO.csv`, `CPF_COMPROVANTE.csv`, `CPF_DIGITAL.csv` | CPF |
| `CTPS_FISICA.csv`, `CTPS_DIGITAL.csv` | carteira de trabalho |
| `campos.md` | cada campo de cada subtipo: se é crítico, rótulos e como preencher |

Exemplo já preenchido, com dados fictícios: `docs/exemplos/exemplo-gabarito/`.

Os CSVs usam `;` e UTF-8, e abrem direto no Excel ou no LibreOffice em português. Salve
sempre como **CSV UTF-8 (separado por ponto e vírgula)**.

## 1. Dados pessoais: antes de começar

- **Fora do repositório:** as imagens e os CSVs preenchidos têm dados pessoais reais e
  **nunca entram no repositório**. Ficam em `gabarito/` (ignorada pelo git) ou fora do projeto.
  Para enviar, use um meio seguro, nunca e-mail aberto nem chat.
- **Nome do arquivo sem dado pessoal:** use um id sequencial, como `rg/000123_verso.jpg` ou
  `cnh/000045.png`. Nunca nome, CPF ou data no nome do arquivo.
- **Base legal:** confirme que há base legal ou consentimento para usar os documentos.

## 2. Organização da entrega

```
gabarito/
  imagens/          as imagens, em subpastas por tipo se quiser (rg/, cnh/, ctps/…)
  RG_ANTIGO.csv     uma linha por imagem desse subtipo
  CNH.csv
  …                 só os CSVs dos subtipos que existem no lote
```

- **Uma linha por imagem.** Frente e verso em arquivos separados são duas linhas, cada uma
  com o seu `lado`. Frente e verso na mesma imagem é uma linha com `FRENTE_E_VERSO`.
- **A imagem como foi recebida:** não recorte, não gire, não melhore. O sistema precisa ver o
  que vê em produção.
- **Pelo subtipo real:** a linha vai no CSV do **subtipo real** do documento, mesmo que ele
  tenha sido enviado como outro tipo.

## 3. Colunas fixas

| Coluna | O que pôr |
|---|---|
| `arquivo` | caminho da imagem a partir de `gabarito/`, por exemplo `imagens/rg/000123_verso.jpg` |
| `tipo_documento` | o tipo **declarado** no envio: `IDENTITY_DOCUMENT` (RG, CIN, CNH), `CPF` ou `CTPS` |
| `subtipo` | o nome do CSV, por exemplo `RG_ANTIGO` |
| `uf` | a UF emissora (sigla). Documento federal sem UF, como o CPF: `NAO_IDENTIFICADO` |
| `lado` | `FRENTE`, `VERSO`, `FRENTE_E_VERSO` ou `PAGINA` (CTPS e comprovantes de uma página) |
| `qualidade` | `foto` (fotografia do documento), `xerox` (cópia ou digitalização de cópia) ou `print` (captura de tela ou PDF/imagem digital) |

Não há coluna de partição: a separação entre ajuste e holdout é sorteada pelo sistema uma
única vez.

## 4. Como preencher cada campo

Em **toda** coluna `campo:…` vai uma de três coisas:

| O que vai | Quando |
|---|---|
| o valor | o campo está na imagem e dá para ler com certeza |
| `AUSENTE` | o campo não existe neste lado ou modelo de documento (ex.: nome na frente do RG antigo) |
| `ILEGIVEL` | o campo existe, mas nem uma pessoa consegue ler com certeza (borrão, reflexo, rasura, corte) |

1. **Transcreva como está impresso,** com a pontuação do documento: `123.456.789-09`,
   `12.345.678-9`, `05/07/2001`, `SSP/SP`. Máscara e espaços não contam como erro, mas
   dígito, letra e data errados contam.
2. **Nunca corrija o documento.** Se o dígito verificador impresso está errado, ou se há erro de
   digitação no nome, registre o que está impresso.
3. **Na dúvida entre um valor e `ILEGIVEL`, use `ILEGIVEL`.** Um valor chutado no gabarito vira
   erro do sistema quando ele acerta, ou acerto quando ele erra.
4. **Não deixe campo crítico vazio.** Os críticos estão em negrito em `campos.md`. Preencha
   também os informativos; vazio quer dizer "não avaliado".
5. **Data** sempre `DD/MM/AAAA`. Validade por extenso ("INDETERMINADA") vai como está.

### Regras específicas (decisões 129 a 135 e 141)

- **Órgão emissor e UF do RG:** quando o documento não tem campo "órgão expedidor", mas o órgão
  aparece impresso em outro lugar (no verso do RG antigo de SP, "IIRGD.SSP.SP" junto à
  assinatura; na frente, "Estado de São Paulo · Secretaria da Segurança Pública"), preencha
  `orgao_emissor` = `SSP/SP` e `uf_emissao` = `SP`. Sem a UF identificável, só a sigla (`SSP`).
  Sem órgão identificável, `AUSENTE`.
- **A UF de emissão nunca vem da naturalidade.** "Cidade - SP" na naturalidade é a UF de
  nascimento, não a de emissão.
- **Frente do RG antigo:** órgão e UF como acima; número, nome, datas e filiação são
  `AUSENTE` (ficam no verso).
- **CTPS física:**
  - `numero_ctps` e `serie_ctps` só com os dígitos, sem traço;
  - a série no carimbo "00000-UF" vai como `00000`, e a UF do carimbo vai em `uf_ctps`;
  - `cpf` só quando estiver impresso na página, senão `AUSENTE`;
  - contratos manuscritos: transcreva só o que dá para ler com certeza, senão `ILEGIVEL`.
- **CTPS digital:** número e série não entram (o sistema tira do CPF).
- **CPF** (cartão, comprovante ou digital): `uf` = `NAO_IDENTIFICADO`.
- **CNH:** a data de nascimento vem junto com o local no mesmo campo; preencha só a data em
  `data_nascimento`. O local não tem coluna.
- **Documento cortado:** preencha normalmente o que aparece. O que ficou fora da imagem é
  `AUSENTE` se o campo não aparece, e `ILEGIVEL` se aparece só em parte.

## 5. Conferência

- **Duas pessoas por linha:** uma preenche e outra confere célula a célula contra a imagem.
- **Divergências:** são resolvidas olhando a imagem. Se continuar a dúvida, `ILEGIVEL`.
- **Quem preencheu e quem conferiu:** pode ir numa coluna extra, por exemplo `conferente`.
  Colunas que não começam com `campo:` ou `caixa:` são ignoradas pelo importador.
- **Opcional:** a coluna `caixa:<campo>`, com `x,y,largura,altura` em pixels, marca onde o valor
  está na imagem e melhora o teste do campo apagado. Pode ficar de fora.

## 6. Quanto e o quê

- **Volume:** cerca de **1.400 a 2.000 documentos** no total. A meta de erro escapado (abaixo
  de 0,5%) só fica demonstrada com cerca de 600 campos críticos aprovados sem erro no
  holdout, que é 20% do gabarito. A quantidade mínima por subtipo e UF ainda é uma decisão
  em aberto.
- **Distribuição:** a mesma da produção (subtipos, UFs e qualidade de imagem), com no mínimo 5
  exemplos em cada combinação subtipo × UF × qualidade que aparece na produção.
- **Casos difíceis:** inclua também fotos ruins, cópias, documentos cortados e documentos
  antigos e gastos. O sistema precisa ser medido no que vai receber.

## 7. Conferir o arquivo antes de entregar

Com as imagens e os CSVs em `gabarito/`:

```bash
uv run gabarito importar-csv --csv gabarito --imagens gabarito --saida gabarito/manifesto.jsonl
```
```bash
uv run gabarito validar --manifesto gabarito/manifesto.jsonl
```
```bash
uv run gabarito estratificar --manifesto gabarito/manifesto.jsonl --saida gabarito/estratificacao
```

- **Importar:** lê todos os CSVs da pasta e aponta, por arquivo e linha, o que estiver
  errado. Não mostra o conteúdo, porque pode ter dados pessoais. Os erros mais comuns:
  - imagem não encontrada;
  - campo de outro subtipo;
  - valor fora da lista nas colunas fixas;
  - a mesma imagem em dois CSVs.
- **Validar:** confere os arquivos e os hashes, se todo campo crítico tem valor, `AUSENTE`
  ou `ILEGIVEL`, e se cada valor passa no normalizador do campo (data `DD/MM/AAAA`, CPF
  com 11 dígitos). Também não mostra o conteúdo.
- **Estratificar:** mostra as combinações com poucos exemplos.

O `particionar`, que sorteia ajuste e holdout, roda depois, uma única vez.

## Checklist rápido

- [ ] Nenhum dado pessoal no nome dos arquivos
- [ ] Uma linha por imagem, no CSV do subtipo real
- [ ] Todo campo crítico com valor, `AUSENTE` ou `ILEGIVEL`
- [ ] Valores como impressos, sem correção
- [ ] Datas em `DD/MM/AAAA`
- [ ] Órgão e UF do RG conforme a seção 4; UF nunca da naturalidade
- [ ] Série da CTPS só com dígitos; UF do carimbo em `uf_ctps`
- [ ] CPF com `uf` = `NAO_IDENTIFICADO`
- [ ] Cada linha conferida por uma segunda pessoa
- [ ] Importar, validar e estratificar sem erros
- [ ] Entrega por meio seguro, fora do repositório
