# Decisões

Formato: data · decisão · motivo · alternativa descartada. **[confirmar]** = tomada para
não travar a fase, mas precisa do seu aval.

## 2026-11-02 · Fase 0

### Projeto e stack

1. **Python 3.12 + uv**, com versões com limite superior no `pyproject.toml` e lockfile
   (`uv.lock`). Segue a sugestão do CLAUDE.md. *Descartado:* Python 3.13 (disponível no
   ambiente, mas fora da sugestão).
2. **pypdfium2 no lugar do PyMuPDF.** O PyMuPDF é AGPL; o pypdfium2 é Apache-2.0/BSD-3.
   *Descartado:* PyMuPDF.
3. **RustFS como S3 local no lugar do MinIO.** A imagem `minio/minio` não existe mais no
   Docker Hub (a API devolve 404, conferido em 2026-11-02) e o quay.io recusou o acesso. O
   RustFS 1.0.4 (Apache-2.0) foi testado aqui com SSE-S3, criptografia padrão do bucket,
   lifecycle, cópia e remoção. Em produção, qualquer S3 com SSE ou KMS serve.
   *Descartado:* SeaweedFS (sem teste de SSE neste ambiente) e Garage (AGPL).
4. **HEIC via pillow-heif** (BSD-3; usa libheif, LGPL, como biblioteca dinâmica).
5. **Logs com structlog em JSON.** O mascaramento se aplica também ao `logging` padrão
   (uvicorn, alembic) e tem duas camadas: chaves sensíveis e padrões no texto livre (CPF,
   CNPJ, datas, RG, sequências longas de dígitos). O timestamp entra depois do
   mascaramento. Nome em texto livre não tem padrão confiável: a regra é nunca pôr valor
   de campo em mensagem.

### Contrato

6. **Enums propostos e aprovados:** `subtipo` (com `NAO_IDENTIFICADO`), `lado`
   (`FRENTE`, `VERSO`, `FRENTE_E_VERSO`, `PAGINA`, `NAO_IDENTIFICADO`), `erro`,
   `acao_sugerida` e motivos de campo. O enum `tipo_documento` ficou só com
   `IDENTITY_DOCUMENT`, `CTPS` e `CPF`, até a lista oficial chegar.
7. **[confirmar] Itens fora do plano no contrato:**
   - motivo `REQUISICAO_MALFORMADA` (400) para JSON inválido, campo obrigatório ausente
     ou campo extra (`extra="forbid"`);
   - `500 ERRO_INTERNO` com `id_processamento`, para que todo erro traga o id.
8. **`null` explícito** em `valor` e `valor_normalizado` na resposta 200, como no exemplo
   do plano. No erro, `campo` e `detalhe` nulos são omitidos, também como no exemplo. O
   FastAPI remove `null` dos exemplos do OpenAPI, então os exemplos do plano são
   reinseridos na geração.
9. **Erros de validação não ecoam o conteúdo enviado**, porque ele pode ter dados pessoais.
   O 400 traz só o campo e o tipo do erro.
10. **Base64:** aceita prefixo `data:...;base64,` e quebras de linha. O limite de tamanho
    vale para o arquivo decodificado (`ARQUIVO_MAX_BYTES`, padrão 10 MB) e é conferido antes
    de decodificar, pelo `Content-Length` e pelo tamanho do texto. Resolução acima de
    `IMAGEM_PIXELS_MAX` também dá 413, com `detalhe: "resolução"`.
11. **PDF:** só a primeira página nesta fase (confirmado na decisão 155). O número de páginas vai para o
    pacote de auditoria.

### Decisão do documento

12. **(Substituída pela 101.) Campo crítico AUSENTE:** dá 422 só quando nenhum campo crítico foi lido.
    Se todos estão AUSENTE, o motivo é `LADO_SEM_DADOS`; havendo ILEGIVEL, é
    `CAMPO_CRITICO_ILEGIVEL`, um por campo. Com algum crítico lido, o documento vai para
    `REVISAO`.
13. **`NAO_VERIFICAVEL` em campo crítico bloqueia `APROVADO` por padrão** (confirmado na 101).
    Configurável em `APROVAR_CRITICO_NAO_VERIFICAVEL`. Com o bloqueio, todo RG fora de SP
    vai para revisão.
14. **Releitura "2 de 3" sem o OCR não aprova:** mantém o padrão do CLAUDE.md. A ancoragem
    é exigida de todo campo crítico; a dupla leitura de modelos diferentes é exigência a
    mais para os manuscritos.
15. **Regras de leitura no código:** `LEGIVEL` com `?` vira `PARCIAL`; `LEGIVEL` sem texto
    vira `ILEGIVEL`; `AUSENTE`/`ILEGIVEL` nunca devolvem valor, mesmo que o modelo tenha
    escrito algo; campo não devolvido pelo VLM vira `ILEGIVEL`; campo fora do subtipo é
    descartado. A normalização só roda em `LEGIVEL` e nunca troca caractere (O→0).
16. **Subtipo `NAO_IDENTIFICADO` → 422 `NENHUM_DOCUMENTO`.** Tipo detectado diferente do
    declarado, ou subtipo de outro tipo → 422 `TIPO_DIVERGENTE`, com ação
    `CORRIGIR_REQUISICAO`.

### Esteira e providers

17. **Schema da leitura visual:** um por tipo declarado, com a classificação (tipo
    detectado, UF, lado, qualidade da captura) e `documento` como `anyOf` por subtipo,
    cada variante com seus campos. A Fase 1 precisa conferir se a saída estruturada da
    OpenAI aceita esse `anyOf`; se não aceitar, a alternativa é classificar e transcrever
    em chamadas separadas.
18. **`versao_pipeline`:**
    `<serviço>+<provider>:<modelo>+escalada:<modelo>+ocr:<provider>+prompt:<hash8>+schemas:<v>+ancoragem:<v>+regras:<v>`.
    Quando o fallback responde, aparece o provider que de fato rodou.
19. **Fakes:** a chave é o sha256 do arquivo recebido. Imagem sem gravação devolve
    `NAO_IDENTIFICADO` sem campos; o fake nunca inventa valor.
20. **Modelo sem preço em `PRECOS_MODELOS` é erro**, porque um custo escondido é pior que
    uma falha. Chamada com zero tokens não consulta preço.
21. **Tempo limite e fallback** ficam numa composição comum a todos os providers. As novas
    tentativas com espera crescente ficam dentro de cada adaptador (Fase 1). Falha do OCR
    também gera 502/504.
22. **Localizador `ocr` é stub** até a Fase 2: não devolve caixas, então não há recortes.

### Armazenamento, auditoria e retenção

23. **Prefixos:** `ttl-8h/`, `ttl-16h/`, `sem-expiracao/` e `revisao/`. O lifecycle de 1 dia
    nos prefixos de TTL, e de TTL+1 dia em `revisao/`, é só rede de segurança. Quem garante
    o TTL é o job `limpeza`, que apaga primeiro os objetos e depois o metadado; se apagar os
    objetos falhar, ele tenta de novo na rodada seguinte.
24. **Criptografia em repouso:** todo `PutObject` e `CopyObject` sai com SSE (`AES256` ou
    `aws:kms`), o bucket tem criptografia padrão e o acesso público é bloqueado onde o S3
    permite. *Descartado:* criptografia no cliente, que complica o acesso de auditoria
    sem ganho claro sobre SSE com KMS.
25. **Caso em revisão:** cópia do pacote em `revisao/<id_caso>/`, com registro próprio e
    `CASOS_REVISAO_TTL` próprio. Recusas 422 não viram caso de revisão.
26. **`chamadas_provider` sem chave estrangeira:** não têm dado pessoal e ficam depois da
    expiração, para o histórico de custo.
27. **Cache:** a chave é sha256 + tipo + `versao_pipeline` configurada. Reaproveita 200 e
    422, nunca 5xx nem resultado vindo do fallback. A resposta do cache ganha
    `id_processamento` novo, registra `origem_cache_id`, custo zero, e expira junto com o
    pacote original.
28. **[confirmar] Falha ao gravar o pacote ou o metadado não bloqueia a resposta:** o erro
    vai para o log, o resultado não entra no cache e o processamento fica sem pacote.
    *Alternativa:* responder 500 quando a auditoria falhar.
29. **Requisições recusadas na validação do schema** (400 antes do serviço) não são
    registradas no banco. As que passam pela esteira são todas registradas, inclusive
    400 e 413 de decodificação, sem pacote.

### Gabarito e avaliador

30. **Formato do gabarito** em `docs/gabarito.md`, aprovado na proposta.
31. **Partição:** 20% de holdout, por estrato, com as vagas restantes distribuídas pelos
    maiores restos. Sem isso, estratos com 1 item nunca iriam para o holdout.
32. **Campo apagado:** por padrão, 1 campo crítico por item (escolhido pelo hash) e os dois
    métodos (borrar → `ILEGIVEL`; apagar → `AUSENTE`). PDF fica de fora nesta fase. As
    variantes ficam fora das métricas principais; a alucinação é reportada com e sem elas.
33. **Erro escapado** só existe em documento `APROVADO`. Com os stubs, o valor é `0/0`
    (sem significado até a Fase 1); o relatório avisa quando há stub ativo.
34. **Batch/Flex:** o modo existe na interface (`ModoChamada`, `--modo`, preço com
    `fator_batch`/`fator_flex`); rodar fora do padrão falha com mensagem da Fase 1.

## 2026-11-03 · Portão da Fase 0

35. **Portão da Fase 0 aprovado** pelo responsável, com todas as decisões marcadas
    **[confirmar]** acima aceitas como estão (itens 7, 11, 12, 13 e 28). Continuam em aberto:
    a localização e o formato do gabarito real, o mínimo de exemplos por estrato, os nomes
    dos campos e do enum `tipo_documento` no sistema de destino e o modelo dos contratos da
    CTPS física. A Fase 1 começa quando chegar o prompt dela (`docs/prompts-por-fase.md`
    não está no repositório).

## 2026-11-03 · Fase 1

### Aprovadas no plano da fase

36. **Rotação de 90°/180°** é pedida ao VLM na classificação (`rotacao`: 0, 90, 180, 270 ou
    `NAO_IDENTIFICADO`); a imagem é girada antes dos recortes e, no desenho em duas
    etapas, antes da extração. *Descartado:* Tesseract OSD (nova dependência de sistema).
    Efeito para a Fase 2: no desenho único, o OCR roda em paralelo sobre a imagem ainda não
    girada; no desenho em duas etapas, o OCR já recebe a imagem de pé.
37. **"Modelo" do documento** (`modelo_documento`, texto livre curto) fica só no pacote de
    auditoria. O contrato não muda.
38. **Nomes de modelo** seguem o plano: gpt-6.1-terra, gpt-6-luna, gpt-6.1-sol e
    gpt-6-astra. Todos aparecem nos tipos do SDK `openai` 3.44.0 instalado.

### Pré-processamento

39. **OpenCV headless 4.x** (`>=4.12,<5`). A versão 5.0 saiu há pouco; a troca fica para
    quando houver motivo.
40. **Localização do documento:** filtro de mediana, Canny e fechamento morfológico, e
    depois o maior quadrilátero convexo com área entre `DOCUMENTO_AREA_MIN` e
    `DOCUMENTO_AREA_MAX`, com correção de perspectiva. Sem quadrilátero plausível, a
    imagem inteira segue: não localizar nunca reprova.
41. **Métricas de qualidade** (limiares provisórios e conservadores, todos em
    configuração, a calibrar na partição de ajuste):
    - conteúdo: desvio-padrão do cinza; abaixo do limiar, `NENHUM_DOCUMENTO`;
    - nitidez: variância do Laplaciano nas bordas, em escala fixa de 1.000 px; abaixo do
      limiar, `IMAGEM_DESFOCADA`;
    - reflexo: maior mancha estourada (≥ 250) que seja compacta, sem texto dentro, menor
      que metade da imagem e cercada por pixels mais escuros; acima do limiar,
      `REFLEXO_EXCESSIVO`. Fundo branco e prints não contam;
    - corte: o documento que sai do quadro não fecha contorno. A moldura da imagem fecha o
      contorno, e só contam regiões que tocam um ou dois lados do quadro (três ou quatro
      lados é fundo ou barra de status de print). Acima do limiar, `DOCUMENTO_CORTADO`.
42. **Limite de resolução:** o documento recortado cabe em 1600 × 1000 px (respeitando a
    orientação) e nunca é ampliado. São 1.600 patches de 32 px, a estimativa do plano.
43. **Heurísticas de captura** (só sinalizam):
    - print: muitos pixels idênticos ao vizinho e quase nenhum grão;
    - cópia: saturação baixa sem ser print.

    `SINALIZACAO_CAPTURA_FONTE` combina com o VLM (`vlm`, `heuristica`, `qualquer` ou
    `ambas`). O padrão provisório é `qualquer`; o avaliador mede a precisão de cada fonte.
44. **PNG com `compress_level=1`** em todas as imagens internas: sem perda,
    determinístico e várias vezes mais rápido.

### Leitor visual e esteira

45. **Interface do leitor visual simplificada:** o provider recebe imagem, instruções e
    schema e devolve o JSON com as métricas. A interpretação (`app/schemas/respostas.py`)
    é comum a todos os providers. JSON fora do schema é tratado como falha do provider
    (502), nunca como valor.
46. **Dois desenhos atrás de `LEITOR_VISUAL_DESENHO`:**
    - (a) `unico`: classificação e `documento` como `anyOf` por subtipo;
    - (b) `duas_etapas`: classificação com `LEITOR_VISUAL_MODELO_CLASSIFICACAO`, recusa
      cedo de tipo divergente (sem pagar a extração) e extração com o schema do subtipo.

    O padrão fica `unico` até a comparação no gabarito real.
47. **`LEITOR_TEXTO_PROVIDER=nenhum`** para a Fase 1. Sem segundo leitor nada ancora,
    então nada é aprovado (invariante 1).
48. **`versao_pipeline`** passa a incluir o desenho (e o modelo de classificação) e o
    esforço de raciocínio. `VERSAO_SCHEMAS` sobe para 0.2.

### Adaptador OpenAI

49. **Conferido no SDK `openai` 3.44.0 instalado** (tipos e docstrings gerados da
    especificação oficial):
    - Responses API com `text.format = {type: json_schema, strict: true}`;
    - `detail` aceita `high`, `low`, `auto` e `original`;
    - `reasoning.effort` aceita `none`, `minimal`, `low`, `medium`, `high`, `xhigh` e `max`;
    - `service_tier="flex"`;
    - Batch em `/v1/responses` com janela de 24 h;
    - `usage.output_tokens_details.reasoning_tokens` vem dentro de `output_tokens`, então
      os tokens de raciocínio são cobrados como saída.
50. **[confirmar] Não verificado:** a rede do ambiente bloqueia `developers.openai.com` e
    `api.openai.com`. Ficam em configuração até a conferência:
    - tamanho do patch e multiplicador por modelo (`MODELOS_IMAGEM`; padrão 32 px e 1,2,
      conservador);
    - limite de 30.000 patches;
    - suporte a `anyOf` dentro do objeto raiz na saída estruturada estrita;
    - preços (`PRECOS_MODELOS`, os do plano) e desconto de Batch/Flex (50%);
    - se todos os modelos aceitam `effort="none"`.
51. **Política de novas tentativas:**
    - erros transitórios: 429, 5xx e falha de conexão ou timeout;
    - até `PROVIDER_TENTATIVAS_MAX` tentativas (4), com espera exponencial de 0,5 s a 8 s
      e jitter de 0,5 a 1,5×, tudo dentro de `PROVIDER_TIMEOUT_S`;
    - as novas tentativas automáticas do SDK ficam desligadas (`max_retries=0`);
    - 4xx (exceto 429) falha na hora;
    - resposta incompleta, recusa do modelo ou JSON inválido dão 502.
52. **`store: false`** em toda chamada: o registro de auditoria é nosso, não do provider.
53. **Imagem acima do limite de patches** é recusada localmente, antes de enviar, com 413
    `ARQUIVO_GRANDE_DEMAIS` (`detalhe: "limite de imagem do provider"`). Com o limite de
    resolução da decisão 42, isso não deve acontecer.
54. **O custo usa o preço do modelo pedido**, mesmo quando a resposta traz o nome com data
    (`gpt-6.1-terra-2026-...`).

### Avaliador

55. **Modo medição:** todo campo `LEGIVEL` é tratado como aprovado direto, sem segundo
    leitor nem regras. Dele saem o erro escapado e a alucinação usados como baseline das
    Fases 2 e 3.
56. **Batch:**
    - `ColetorBatch` implementa a mesma interface e junta num lote as chamadas feitas
      enquanto não há ociosidade; o desenho em duas etapas gera dois lotes;
    - o estado fica em `saidas/batch/<nome>-<partição>`, com as respostas guardadas pelo
      hash do corpo da requisição;
    - a retomada reaproveita respostas prontas e volta a acompanhar os lotes em andamento;
    - falhas e lotes expirados são reenviados na rodada seguinte;
    - Batch só existe para o provider OpenAI; Flex vai por `service_tier` em cada chamada.
57. **Relatórios usam id de caso** (os 12 primeiros caracteres do sha256 do arquivo), não o
    nome do arquivo, que pode conter dado pessoal.
58. **Comparação do custo com o plano:** a tabela do plano inclui escalada em 30% dos
    documentos, e a Fase 1 não relê. O relatório mostra os dois números lado a lado.

## 2026-11-11 · Fase 2

O plano da Fase 2 foi apresentado com quatro dúvidas. A ordem para seguir veio sem
resposta a elas; as quatro foram decididas pela proposta do plano e estão marcadas
**[confirmar]**.

### Dúvidas do plano

59. **[confirmar] Ancoragem PARCIAL:** o valor aparece no OCR fora da região do rótulo, ou
    sem rótulo encontrado, ou com diferença de um único caractere (edição) dentro da
    região num valor com pelo menos `ANCORAGEM_PARCIAL_TAMANHO_MIN` (8) caracteres. Um
    caractere de diferença fora da região é `NAO_ANCORADO`. *Descartado:* tratar qualquer
    aparição do valor como ANCORADO (o valor de outro campo, em outro lugar, confirmaria o
    errado).
60. **[confirmar] Branch:** a Fase 2 foi feita em `claude/charming-ride-4iq73l`, sem tocar
    em `app/regras/`. A Fase 3 vai para outra sessão e outra branch; a interface comum está
    na decisão 70.
61. **[confirmar] Medição só sintética:** sem gabarito real, a taxa de ancoragem medida é
    do gabarito sintético (com o OCR fake e com o PaddleOCR real). Tempo e memória do OCR
    foram medidos no container.
62. **[confirmar] Pesos do PaddleOCR dentro da imagem Docker** (baixados no build, em
    `/opt/paddlex`, só leitura para o usuário da aplicação): o container sobe sem rede e
    sem esperar download. A imagem passou de 438 MB para 2,73 GB. *Descartado:* volume
    baixado na primeira execução (a primeira requisição pagaria o download e o container
    precisaria de acesso ao Hugging Face).

### PaddleOCR

63. **PaddleOCR 3.7.0 + PaddlePaddle 3.3.1 (CPU) como extra `ocr`** (`uv sync --extra
    ocr`). Os testes não precisam dele: o adaptador importa o pacote só ao criar o motor.
    Conferido na versão instalada: `PaddleOCR(lang="pt")` escolhe PP-OCRv6 medium
    (detecção e reconhecimento latino) e baixa os pesos do Hugging Face.
64. **`opencv-contrib-python` no lugar do `opencv-python-headless`.** O PaddleX confere o
    nome desse pacote (`importlib.metadata`) ao importar os módulos de OCR, então o headless
    não serve, e os dois juntos brigam pelo mesmo módulo `cv2`. Versão travada pelo
    PaddleX (4.10.0.84). A imagem Docker ganhou `libgl1` e `libglib2.0-0`.
    *Descartado:* excluir o pacote com override do uv (o PaddleX recusa o OCR) e enganar a
    checagem de dependências (frágil, API privada).
65. **oneDNN (MKLDNN) desligado** (`PADDLEOCR_MKLDNN=false`): no Paddle 3.3.1 em CPU a
    inferência falha com `ConvertPirAttribute2RuntimeAttribute`, inclusive com
    `FLAGS_enable_pir_api=0`. Reavaliar a cada versão do Paddle: é o que mais pesa na
    latência.
66. **Palavras a partir de `return_word_box=True`:** o PaddleOCR devolve fragmentos por
    linha (palavras, espaços e pontuação) com caixa; fragmentos sem espaço entre si viram
    uma palavra (`01`, `/`, `02` → `01/02`). Id = ordem de leitura. Sem caixas por
    palavra, a linha é dividida proporcionalmente ao número de caracteres. *Descartado* (do
    plano): sempre dividir proporcionalmente.
67. **Uma instância do modelo por thread** num pool próprio (`PADDLEOCR_INSTANCIAS`,
    padrão 1, ~1,3 GB cada), com aquecimento no startup (`LEITOR_TEXTO_AQUECER`). Escala
    horizontal por container. Orientação do documento, retificação e orientação de linha
    do PaddleOCR ficam desligadas: a esteira já recorta e gira.
68. **Modelo padrão PP-OCRv6 medium; mobile como alternativa em configuração.** Medido no
    container (4 CPUs, 12 cartões sintéticos de 1100 × 720): medium p50 11,3 s, p95 16,1 s,
    pico 1,46 GB; PP-OCRv5 mobile (latino) p50 5,2 s, p95 8,8 s, pico 0,82 GB. A escolha
    sai da taxa de ancoragem no gabarito real.
69. **Desenho único com documento girado: o OCR roda de novo na imagem de pé.** O OCR de
    um documento deitado não serve (texto mal lido e caixas em outra orientação). Custa uma
    segunda leitura de OCR só nesses casos; a primeira fica na auditoria. *Descartado* (do
    plano): girar as caixas das palavras.

### Interface com a Fase 3

70. **Dígitos verificadores:** `app/core/digitos.py` define o `Protocol`
    `ChecadorDigitos(tipo_valor, valor_normalizado) -> VALIDO | INVALIDO | NAO_APLICAVEL`.
    A Fase 3 entrega a função em `app/regras/digitos.py`, sem nunca corrigir o valor; a
    esteira a recebe no construtor (`Esteira(..., checar_digitos=...)`). Até a integração
    no portão 2+3, `checar_pendente` devolve `NAO_APLICAVEL` e aparece em `stubs_ativos`.
71. **Regra não implementada nunca aprova.** Com `APROVAR_CRITICO_NAO_VERIFICAVEL=true`, o
    `NAO_VERIFICAVEL` do stub de regras contaria como validado e, com a ancoragem real,
    aprovaria documento sem regra nenhuma. A decisão agora bloqueia todo campo crítico com
    `REGRA_NAO_IMPLEMENTADA`, qualquer que seja a configuração.

### Ancoragem

72. **Comparação por chave:** maiúsculas, sem acento, só letras e dígitos (espaço e
    pontuação ignorados). Acento e cedilha também são ignorados, porque o OCR erra os dois
    (`EXPEDIÇÃO` lido como `EXPEDIO`). `?` do VLM casa com qualquer caractere.
73. **Confusões do OCR por tipo do campo** (pares letra-dígito em `ANCORAGEM_CONFUSOES`):
    em campo numérico (CPF, data, dígitos), a letra do OCR conta como o dígito; em texto,
    UF e categoria, o dígito do OCR conta como a letra; em alfanumérico (RG, série da CTPS,
    CNPJ), os dois sentidos. Só o texto do OCR é tolerado; o do VLM nunca muda.
74. **VLM com caractere incompatível com o tipo** (letra num CPF): ancoragem `PARCIAL` com
    `vlm_incompativel`, motivo `LEITURAS_DIVERGENTES` e `valor_normalizado` nulo. A busca
    no OCR continua, só para localizar o campo para a releitura.
75. **Rótulo reconhecido por semelhança** (`ANCORAGEM_ROTULO_SIMILARIDADE_MIN` = 0,8 sobre a
    chave), entre o `rotulo_visto` do VLM e os rótulos da definição do campo. Rótulo
    colado no valor na mesma palavra (`CPF:123…`) conta como dentro da região.
76. **Região em alturas do rótulo, configurável por subtipo** (`ANCORAGEM_REGIOES`): à
    direita na mesma linha até 25 alturas; abaixo até 3 alturas, com folga horizontal de 8.
    Valores provisórios, a calibrar no gabarito real.
77. **Campo sem rótulo impresso** (MRZ) nunca fica `ANCORADO`: no máximo `PARCIAL` (sem
    rótulo). Hoje todos são informativos.
78. **Manuscrito não passa pela ancoragem** (`NAO_APLICAVEL`): precisa de VLM principal e
    releitura, de modelos diferentes, concordando. A releitura de manuscrito crítico é
    sempre disparada. Hoje nenhum manuscrito é crítico.

### Releitura

79. **Disparo:** campo crítico lido (`LEGIVEL` ou `PARCIAL`) com ancoragem `NAO_ANCORADO`
    ou `PARCIAL`, com leitura `PARCIAL` (caractere duvidoso), com dígito verificador
    inválido ou manuscrito. Campo crítico `ILEGIVEL` ou `AUSENTE` não é relido (não há o
    que localizar). O prompt diz o nome do campo e os rótulos usuais, nunca valor.
80. **Votação** depois da normalização (código):
    - VLM = releitura e o OCR confirma um dos dois → `3_DE_3`, aprovável;
    - OCR confirma a releitura, VLM diferente → `2_DE_3`, vale o valor da releitura;
    - OCR confirma o VLM, releitura diferente → `2_DE_3`, vale o VLM;
    - VLM = releitura sem o OCR → `2_DE_3` sem OCR: fica em revisão (decisão em aberto do
      CLAUDE.md);
    - nada concorda → `LEITURAS_DIVERGENTES`.

    "O OCR confirma" usa o mesmo critério da ancoragem (exato, na região do rótulo). As
    regras rodam depois da releitura, sobre o valor final, sem novo ciclo.
81. **Recorte da releitura:** caixa do localizador com margem (`RELEITURA_MARGEM`, mínimo em
    px), ampliado até `RELEITURA_ALTURA_MIN_PX` (até 4×). O mesmo recorte vai para a
    auditoria.
82. **Falha na releitura não derruba o documento:** erro do provider, tempo esgotado ou
    resposta fora do schema deixam o campo sem releitura (e em revisão), com o motivo na
    auditoria.
83. **Localizador por OCR:** caixa da evidência da ancoragem; sem ela, a região do rótulo
    (à direita e abaixo); sem rótulo, sem caixa (o campo vai para revisão sem releitura).

### Casos em revisão e avaliação

84. **Casos em revisão por linha de comando** (`uv run revisao exportar|importar`). O modelo
    de correção vem com os valores em branco, para não induzir quem confere; as leituras
    ficam ao lado, em `leituras.json`. A importação confere o sha256 da imagem, recusa
    imagem repetida, grava com origem `revisao:<id_caso>` na partição de ajuste (padrão) e
    marca o caso como `CONFERIDO`. Erros de validação não ecoam valores.
85. **O modo medição passa a usar a leitura do VLM principal** (antes do segundo leitor),
    para continuar sendo o baseline da Fase 1. Novo "modo segundo leitor": aprova todo
    crítico `LEGIVEL` com ancoragem efetiva, sem as regras.
86. **Gabarito sintético** com os rótulos nas palavras do OCR, um caso de confusão O/0 e
    releituras gravadas (modelo de escalada) nos casos de dígito trocado e caractere
    duvidoso. As configurações sintéticas usam o localizador por OCR.
87. **Fila do OCR conta para o tempo limite:** com uma instância por processo, requisições
    simultâneas esperam o modelo, e a espera entra no `PROVIDER_TIMEOUT_S`. Em produção,
    concorrência por container ≈ `PADDLEOCR_INSTANCIAS`, ou o modo assíncrono.

## 2026-11-12 · Modo assíncrono (fora da sequência de fases, na mesma branch)

Pedido para diminuir a latência percebida e controlar a concorrência no OCR. Plano
aprovado com as sugestões para as cinco dúvidas.

88. **Modo assíncrono entra já** (resolve a decisão em aberto sobre o tempo de resposta do
    chamador):
    - `POST /v1/extracoes/assincronas` responde 202 com `id_processamento`, `situacao`,
      `url_consulta` (também no header `Location`), `posicao_fila` e `Retry-After`;
    - `GET /v1/extracoes/{id}` responde 202 enquanto não conclui; concluída, devolve o
      mesmo corpo e o mesmo código HTTP do síncrono; id desconhecido ou expirado dá 404
      `NAO_ENCONTRADO`/`EXTRACAO_NAO_ENCONTRADA`.

    *Descartado:* `Prefer: respond-async` no mesmo endpoint (contrato menos explícito).
89. **O síncrono fica, desligado por padrão** (`EXTRACAO_SINCRONA=false`; 404
    `MODO_SINCRONO_DESLIGADO`). O `.env.example` liga para uso local. Com ele desligado, a
    API não carrega o OCR: sobe em segundos e usa ~110 MB.
90. **Só consulta (polling), sem webhook** por enquanto.
91. **Fila no próprio Postgres** (`tarefas_extracao`, `SELECT … FOR UPDATE SKIP LOCKED`).
    A imagem fica no S3 em `fila/<id>/`, criptografada, e é apagada ao concluir; o
    resultado fica no pacote de auditoria, como no síncrono. Nenhuma coluna guarda valor de
    campo; o corpo de erro gerado pela própria fila não tem dado pessoal. *Descartado:*
    Redis/SQS (infraestrutura nova).
92. **Erros de requisição continuam síncronos** (400/413 no POST). O cache vale nos dois
    modos: documento já processado responde 202 `CONCLUIDA` e a consulta devolve o
    resultado na hora.
93. **Trabalhador** (`uv run trabalhador`, serviço no compose):
    - concorrência = `TRABALHADOR_CONCORRENCIA` (padrão: `PADDLEOCR_INSTANCIAS`), para a
      fila do OCR nunca estourar o tempo limite (decisão 87);
    - escala horizontal com mais containers;
    - aquece o OCR antes da primeira tarefa e para de forma limpa em SIGTERM.
94. **Falhas na fila:**
    - erro transitório (502/504) volta para a fila com espera crescente
      (`FILA_ESPERA_INICIAL_S` × 2ⁿ, até `FILA_ESPERA_MAX_S`) até `FILA_TENTATIVAS_MAX`;
      depois disso, o 502/504 é o resultado;
    - trabalhador que morre: a reserva (`FILA_RESERVA_S`) vence e outro retoma; reservada
      mais vezes que o limite, a tarefa termina com 500 `ERRO_INTERNO` (protege contra uma
      imagem que derruba o processo);
    - falha ao gravar o pacote de auditoria também dá 500 na consulta (não há resultado
      gravado para devolver);
    - o custo das tentativas devolvidas vai só para o log (`tarefa_devolvida`).
95. **TTL:** a tarefa expira com o TTL dos artefatos contado da chegada; o processamento
    também conta da chegada, não do início no trabalhador. A limpeza apaga tarefas vencidas
    e a imagem da fila; o lifecycle de 2 dias em `fila/` é só rede de segurança.
96. **O 422 automático do FastAPI sai do OpenAPI:** a validação vira 400 pelo handler, e
    aquele 422 nunca acontece.
97. **OCR: medium continua o padrão.** O mobile perde de 3 a 5 pontos de ancoragem no
    sintético em todas as variações (condição combinada: só trocar sem perda). O limite da
    detecção (`PADDLEOCR_DET_LADO_MAX`) existe e fica desligado. Medido isolado no container,
    com cartões de 1100 px: em 960 px o p50 cai de 10,2 para 9,2 s e o pico de memória de
    1,46 para 1,24 GB, sem perda de ancoragem; em 640 px a ancoragem cai 1 ponto. Em foto
    real (~1600 px após o recorte) o ganho tende a ser maior; decide-se no gabarito real.

## 2026-11-12 · Fase 3

### Fontes e respostas do responsável

98. **[confirmar] Fontes legais sem conferência no texto oficial.** A rede deste ambiente
    recusa os sites das referências (Planalto, Câmara, Arpen-SP, LegJur, Portal do Trânsito,
    A Tarde, NetCPA, Barbieri, Banco Central) e os das tabelas oficiais (IBGE fecha a
    conexão; o download da CBO exige captcha, que não foi contornado). As regras seguem a
    tabela do plano e as respostas abaixo; toda fonte não conferida está marcada
    `[confirmar]` no campo `fonte` da regra. Conferidos de fato: o validate-docbr 2.0.1
    (código-fonte), o espécime TD1 do ICAO 9303 e o exemplo de CNPJ alfanumérico da
    Receita (`12.ABC.345/01DE-35`), que passam nos testes.
99. **Campo sem regra aplicável é `VALIDO`** (responsável, 2026-11-12). Com valor
    normalizado e nenhuma regra que o avalie (o `nome`, por exemplo), a validação "não
    tem falha"; a auditoria registra `sem_regra`. `NAO_VERIFICAVEL` fica para quando a
    regra existe e não consegue verificar (RG fora de SP, data de apoio não lida, tabela
    ausente). Campo sem valor normalizado é `NAO_VERIFICAVEL`. *Descartado:* tratar
    "sem regra" como `NAO_VERIFICAVEL`, que, com o bloqueio, nunca aprovaria nada.
100. **CTPS digital: número e série derivados do CPF** (responsável, 2026-11-12), em
     campos separados (`numero_ctps` = 7 primeiros dígitos, `serie_ctps` = 4 últimos).
     O código monta os dois a partir do CPF lido; eles não vão ao VLM, herdam leitura e
     validação do CPF e são informativos. A regra "número = 7 primeiros do CPF" passa a
     valer por construção.
101. **Status do documento por campo crítico:**
     - `NAO_VERIFICAVEL` crítico bloqueia `APROVADO` (responsável, 2026-11-12; confirma a
       decisão 13), configurável em `APROVAR_CRITICO_NAO_VERIFICAVEL`. Com isso, todo RG
       fora de SP vai para revisão;
     - crítico `AUSENTE` com outro crítico lido vai para `REVISAO` (responsável), ou 422
       `CAMPO_CRITICO_AUSENTE` com `CRITICO_AUSENTE=422`;
     - crítico `ILEGIVEL` dá 422 `CAMPO_CRITICO_ILEGIVEL`, um motivo por campo, mesmo com
       outros críticos lidos, como pede o prompt da Fase 3. Substitui a decisão 12, que só
       dava 422 quando nenhum crítico era lido;
     - todos os críticos `AUSENTE` continuam dando 422 `LADO_SEM_DADOS`.
102. **[confirmar] Teto de validade da CNH:** desde 12/04/2021, 10 anos até os 69 e 3 a
     partir dos 70. A faixa de 50 a 69 com 10 anos segue a resposta do responsável sobre
     a Lei 15.428/2026 ("considerar 10 anos"); a data de início dessa lei não foi
     conferida, então a regra vale desde 12/04/2021 (a CNH de 50 a 69 emitida entre 2021 e
     a lei, com 5 anos, continua válida, porque prazo menor é permitido). Antes de
     12/04/2021: 5 anos até 65 e 3 acima de 65. Idade na data de emissão; tolerância de
     `REGRAS_CNH_VALIDADE_TOLERANCIA_DIAS` (31). Sem a data de emissão (campo informativo)
     não se sabe qual tabela vale: a validade sai `NAO_VERIFICAVEL` e a CNH vai para
     revisão.
103. **Órgão emissor: tabela SSP/UF** (responsável, 2026-11-12), com as 27 UFs. Aceita
     `SSP/SP`, `SSP-SP`, `SSP SP`, `SSPSP`, `S.S.P./SP` e `SSP` sem sufixo; sufixo diferente
     da UF de emissão é `SUSPEITO`; órgão fora da tabela é `NAO_VERIFICAVEL` (e, por ser
     crítico, revisão). A regra vale para o RG, como no plano; na CIN o órgão não tem
     regra. Outros órgãos (IFP, DETRAN, PC, IIRGD...) entram editando o CSV, com fonte.

### Dígitos verificadores

104. **validate-docbr 2.0.1** (MIT) para CPF, CNPJ numérico e alfanumérico, CNH, PIS, título,
     CNS e certidão; todos existem na versão instalada. O tamanho e o alfabeto exatos são
     checados antes, porque o `CPF.validate` da biblioteca completa com zeros à esquerda um
     número curto (isso seria corrigir o valor). DV falho que persiste depois da releitura é
     `INVALIDO`.
105. **[confirmar] RG de SP:** 8 dígitos com pesos 2 a 9, módulo 11; resto que dá 10 vira X
     e 11 vira 0. Em SP, número fora de 8 + DV (modelo antigo) é `NAO_VERIFICAVEL`; fora de
     SP também (`sem_dv_na_uf`); letra fora da posição do DV é `SUSPEITO`. O formato por UF
     além de SP fica pendente: não há fonte com os formatos de cada UF.

### Regras

106. **Datas comuns:** ano mínimo 1900 (`INVALIDO`); data futura, exceto validade,
     `INVALIDO`; expedição, emissão, 1ª habilitação e contratos antes do nascimento,
     `INVALIDO`; idade no processamento fora de 14 a 120 anos, `SUSPEITO`. Limites em
     `REGRAS_*`.
107. **[confirmar] CIN:** validade pela idade na expedição: até 11 anos, 5; de 12 a 59, 10; a
     partir de 60, indeterminada. O tipo `VALIDADE` aceita "INDETERMINADA"; indeterminada
     antes dos 60 é `INVALIDO`; data com 60+ é `SUSPEITO`; diferença maior que
     `REGRAS_CIN_VALIDADE_TOLERANCIA_DIAS` (31) para o prazo é `SUSPEITO`. Validade anterior
     ao processamento sinaliza `DOCUMENTO_VENCIDO`.
108. **MRZ (bônus):** TD1 de 3 × 30, com os quatro dígitos de controle; o número que passa de
     9 caracteres continua nos dados opcionais. Confere nascimento, validade, CPF (quando o
     número da MRZ tem 11 dígitos) e nomes (o último pode vir truncado). Tudo certo:
     `MRZ_CONFERIDA`. Checksum ou conferência falha: o campo `mrz` fica `SUSPEITO`, sem
     afetar os críticos; fora do formato: `NAO_VERIFICAVEL`. **QR fica pendente:** a esteira
     não lê QR, e ausente ele não pesa contra (responsável, 2026-11-12).
109. **[confirmar] RG antigo:** a partir de 01/03/2032 sinaliza `DOCUMENTO_VENCIDO`, exceto
     para quem tinha 60 anos em 01/03/2022. A matrícula de certidão (32 dígitos no
     documento de origem) é conferida só quando aparece: DVs, código 55 nas posições 9–10
     e ano do registro entre o nascimento e o processamento; falha é `SUSPEITO`.
110. **[confirmar] CTPS:**
     - física: número com 7 dígitos (5 ou 6 em modelos antigos) e série com 4 (3 a 5);
       fora disso, `SUSPEITO`;
     - CNPJ alfanumérico em contrato com admissão antes de 31/07/2026: `SUSPEITO`;
     - saída antes da admissão, ou admissão antes dos 14 anos: `SUSPEITO`;
     - moeda do salário pela data de admissão: Cr$ (até 12/02/1967), NCr$ (13/02/1967 a
       14/05/1970), Cr$ (15/05/1970 a 27/02/1986), Cz$ (28/02/1986 a 15/01/1989), NCz$
       (16/01/1989 a 15/03/1990), Cr$ (16/03/1990 a 31/07/1993), CR$ (01/08/1993 a
       30/06/1994), R$ (desde 01/07/1994), com folga de 180 dias depois de cada troca. As
       datas vêm de memória, sem conferência no Banco Central. `CR$` em caixa alta pode ser
       o cruzeiro transcrito em maiúsculas e aceita os dois períodos. O plano não lista o
       NCr$, que aparece em contratos de 1967 a 1970;
     - digital: CBO do contrato (novo campo informativo `contrato_cbo`) na tabela oficial.
111. **Tabelas versionadas** em `app/regras/tabelas/` (`fontes.toml` com fonte, data e
     versão; `uv run tabelas municipios|cbo` para atualizar). IBGE e CBO estão ausentes
     até alguém baixá-las (decisão 98); enquanto isso, naturalidade e CBO saem
     `NAO_VERIFICAVEL`, e os dois campos são informativos. A versão das tabelas entra em
     `VERSAO_REGRAS` (`1.0-<hash>`), e daí em `versao_pipeline`.
112. **Data do processamento** no fuso `REGRAS_FUSO` (America/Sao_Paulo);
     `REGRAS_DATA_PROCESSAMENTO` fixa a data para uma avaliação reproduzível. A prorrogação
     do Contran (vencidas de 05/06 a 08/12/2026 valem até 09/12/2026) deixa de ter efeito
     sozinha depois de 09/12/2026.

### Avaliação

113. **Gabarito sintético coerente com as regras:** DVs válidos onde há verificador (RG de
     SP, CNH, PIS, título, CNS, CNPJ), órgão SSP/UF em 80% dos RGs, validade da CIN e da
     CNH pelo prazo, 1ª habilitação depois dos 18, contratos com admissão antes da saída.
     As UFs sorteadas continuam as 8 primeiras, sem SP: no sintético todo RG vai para
     revisão (decisão 101).
114. **Teste do campo apagado com o OCR da variante:** o teste copiava para a variante a
     leitura do OCR fake do original, que ainda "via" o valor apagado. Com as regras
     ativas, isso aprovava a alucinação. Agora as palavras dentro da caixa apagada saem da
     gravação, como faria o OCR real sobre a imagem borrada.

## 2026-11-20 · Preparação do Portão 2+3 (avaliador)

Feito antes do gabarito real, sobre o sintético e sem provider real. Quatro entregas em
paralelo (diagnóstico, confiança, recálculo da decisão, estimativa de custo).

### Diagnóstico da etapa que deixou passar (`avaliacao/diagnostico.py`)

115. **Uma categoria por caso, por precedência:** `CAMPO_APAGADO` → `RELEITURA_INTRODUZIU`
     → `DUPLA_LEITURA_CONCORDOU_ERRADO` → `ANCORAGEM_TOLERANTE_CONFUSAO` →
     `ANCORAGEM_TOLERANTE_PONTUACAO` → `REGRAS_NAO_PEGARAM` → `VLM_ERROU_OCR_CONFIRMOU` →
     `OUTRA`. Etapas mais específicas e mais tardias primeiro; com releitura trocando o valor
     e o VLM principal também errado, a culpa vai para quem confirmou (a ancoragem).
     Descartado: várias categorias por caso (contagem ambígua).
116. **Tipo de casamento recalculado no avaliador** a partir das palavras do OCR que
     ancoraram o campo (exato, pontuação ou confusão), sem mexer em `app/core/ancoragem.py`.
     Com releitura confirmada, vale a ancoragem que aprovou o campo. Descartado: gravar o
     tipo no `ResultadoAncoragem`.
117. **`REGRAS_NAO_PEGARAM` = troca de campo:** com ancoragem exata, o erro passou pelo OCR
     e pelas regras; conta como das regras só quando o valor errado é o valor de outro campo
     do mesmo documento no gabarito. Os ids das regras aplicadas saem em todo caso, para
     reclassificação manual. Descartados: "o campo tinha regra e deu VALIDO" (todo CPF
     escapado viraria regra) e distância de edição (limiar arbitrário).
118. **O registro guarda só booleanos, status e ids** (correto antes e depois da releitura,
     casamento, status das regras, ids das regras), nunca valores (invariante 10).

### Confiança estatística (`avaliacao/estatistica.py`, `confianca.py`)

119. **Clopper-Pearson exato, sem scipy.** O veredito usa o limite superior unilateral de
     95%: "demonstrada" (limite < meta), "não demonstrada por amostra pequena" ou "violada"
     (taxa observada ≥ meta, ou qualquer alucinação). O relatório mostra também o IC
     bilateral. Com 0 erros, a meta de 0,5% exige 598 críticos aprovados. Descartado: o
     superior do bilateral (equivale a 97,5% unilateral).
120. **Alucinação usa a mesma tolerância de 0,5% para "demonstrada"**, e qualquer
     alucinação viola. Descartado: declarar a meta zero indemonstrável (status sem
     informação).
121. **A seção "Metas" continua com o veredito pontual** (taxa observada × meta); o
     veredito estatístico fica na seção de confiança. O relatório do portão usa o
     estatístico.

### Recálculo da decisão (`avaliacao/redecisao.py`)

122. **As 4 combinações de `APROVAR_CRITICO_NAO_VERIFICAVEL` × `CRITICO_AUSENTE` são
     recalculadas chamando `decisao.decidir` de verdade** sobre os intermediários do
     rastro. Só `Rastro.preparados` (campos depois da releitura) foi exposto; o pacote de
     auditoria e o contrato não mudam. O resultado passa pelo próprio `metricas.registrar`.
     A opção da rodada também é recalculada e comparada com a resposta da esteira;
     divergência aparece no relatório. Conferido no sintético: idêntico às 4 rodadas reais.
     Descartados: reimplementar a decisão no avaliador e rodar 4 vezes com provider pago.
123. **"422 por motivo" nesta seção conta documentos**, não ocorrências (a métrica
     `taxa_422_por_motivo` existente conta ocorrências).

### Estimativa de custo e orçamento (`avaliacao/estimativa.py`)

124. **`--estimar` não chama provider.** Tokens: médias medidas de um `relatorio.json`
     anterior (`--base`, só para a mesma etapa e o mesmo modelo) ou o plano, mas nunca
     abaixo do tamanho real do prompt + schema: no desenho único da identidade são cerca de
     5.000 tokens de texto, contra 1.500 do plano. Faixa de ±25% nos tokens.
125. **Taxa de releitura padrão 0,6 por documento** (premissa do plano), faixa de ×0,5 a ×2
     até a calibração no gabarito real.
126. **`orcamento_brl` comparado com a estimativa alta**, e a rodada não começa se passar.
     Durante a rodada, novas chamadas são recusadas depois que o custo medido passa do teto;
     as chamadas em voo terminam (excedente de até `concorrencia` documentos) e o relatório
     parcial é gravado, servindo de `--base` na próxima. No modo Batch só vale o bloqueio
     pela estimativa. Com provider `fake`, custo zero e nada bloqueado.

### Rascunho do relatório do portão (`avaliacao/portao.py`)

127. **`uv run portao` só lê os `relatorio.json`** (ajuste, holdout e baselines da Fase 1) e
     não recalcula métricas. Veredito combinado: "NÃO PASSOU" se alguma meta está violada,
     "PASSOU" só com as duas demonstradas, "INCONCLUSIVO" no resto; sem holdout, é
     provisório. `versao_pipeline` diferente entre ajuste e holdout invalida o veredito.
     Baseline de outra partição sai das tabelas por dimensão (populações diferentes).
     Descartado: usar o veredito pontual da seção "Metas" (decisão 121).

## 2026-11-20 · Tabelas das regras

128. **Tabela do IBGE carregada:** a API de localidades voltou a responder neste ambiente;
     `uv run tabelas municipios` gravou 5.571 municípios das 27 UFs
     (`app/regras/tabelas/municipios.csv`, versão 2026-11-20). A naturalidade do RG passa
     a ser verificada (município × UF); nome fora da tabela, inclusive nome histórico ainda
     não cadastrado em `municipios_historicos`, continua `NAO_VERIFICAVEL` com
     `FORA_DA_TABELA`. Campo informativo: não muda a decisão. A CBO continua ausente: a
     página de download do MTE exige captcha, que não foi contornado.

## 2026-11-28 · Primeiro gabarito real e normalização

Respostas do responsável à revisão do primeiro lote do gabarito real (6 imagens, fora do git
em `gabarito/gabarito-ocr-v2/`).

129. **Órgão emissor identificado no documento vale, com ou sem UF.** O RG antigo de SP não
     tem campo "órgão expedidor" com rótulo: no verso aparece "IIRGD.SSP.SP" (sob a
     assinatura do delegado), na frente "Estado de São Paulo · Secretaria da Segurança
     Pública". Se identificado, o órgão é registrado no gabarito e pode ser devolvido, com
     a UF quando ela também foi identificada; `IIRGD.SSP.SP` → `SSP/SP`. Novo tipo de valor
     `ORGAO_EMISSOR` (`orgao_emissor` e `orgao_emissor_identidade`), canônico `SIGLA/UF` ou
     só `SIGLA`: "SSP/SP", "SSP-SP", "SSP SP", "SSPSP", "S.S.P./SP" e "IIRGD.SSP.SP" dão
     `SSP/SP`; o nome por extenso da secretaria de segurança dá `SSP`. Só `SSP` é separado
     quando vem colado à UF (como na tabela de órgãos), para não partir siglas como `SESP`.
     No avaliador, a mesma sigla com e sem UF conta como igual (`equivalentes`); UFs
     diferentes não. Descartado: comparar o órgão como texto livre (contava `SSP-SP` ×
     `SSP/SP` como erro).
130. **UF a partir do nome do estado:** o normalizador de UF aceita "ESTADO DE SÃO PAULO",
     "São Paulo" etc. (a frente do RG antigo só traz o nome do estado).
131. **Série da CTPS física é só número.** O sufixo "-UF" do carimbo ("04217-SP") é a UF, não a
     série. Novo tipo `SERIE_CTPS`: dígitos, com o sufixo de UF descartado; sufixo que não é
     UF, ou letra no meio, não normaliza. Descartado: série alfanumérica (contava a leitura
     literal do carimbo como erro). Pendente: a série também pode ser identificada pelo CPF
     impresso na CTPS física (número = 7 primeiros dígitos, série = 4 seguintes, como na
     digital); ainda não implementado, ver a pergunta registrada no relatório da revisão.
132. **Texto: indicador ordinal (º) e sinal de grau (°) são o mesmo caractere** na
     normalização (impressão e leitura confundem os dois, como em "Nº"/"N°").
133. **Gabarito sem dupla conferência:** o primeiro lote foi conferido por uma pessoa só.
     Fica registrado como limitação: o erro escapado medido nele inclui o erro do próprio
     gabarito. As 6 linhas ficam todas na partição `ajuste` (com 6 imagens, o holdout
     teria 1 item e não serviria para o número final).

`VERSAO_SCHEMAS` passa a 0.4.
134. **CPF impresso confere número e série da CTPS física, sem preencher.** Nas CTPS físicas
     mais novas, número = 7 primeiros dígitos do CPF e série = 4 seguintes. A CTPS física
     ganha o campo informativo `cpf` (com dígito verificador) e a regra
     `ctps_fisica.cpf_confere`: com CPF válido, se número e série batem, os dois ficam
     confirmados; se só um bate (modelo novo), o outro fica `SUSPEITO`
     (`VALOR_INCOERENTE`); se nenhum bate, é modelo antigo e a regra não se aplica. O CPF
     nunca preenche nem corrige a série (invariante 4). Descartado: derivar a série do CPF
     quando não lida, como na CTPS digital (na física o número pode ser independente do
     CPF, e um valor derivado entraria como lido). `VERSAO_SCHEMAS` passa a 0.5.

## 2026-11-28 · Primeira rodada real e ancoragem

Primeira rodada da esteira real (gpt-6.1-terra + gpt-6.1-sol, PaddleOCR medium) no lote de 6
imagens: 0 erro escapado e 0 alucinação aprovada, mas só 1 aprovado. Causas na ancoragem.

135. **Campos deduzidos são ancorados pelo texto de origem (opção "a" do responsável).**
     Órgão e UF do RG (antigo e 2018–2022) e série e UF da CTPS física não têm rótulo próprio
     no documento. A definição do campo declara a dedução (`DefinicaoCampo.deducao`) e a
     ancoragem aceita o valor do VLM quando o texto de onde ele se deduz está no OCR, por
     código determinístico (`confirmar_deducao`), sem exigir rótulo nem região:
     - órgão: uma janela do OCR que normaliza para o mesmo órgão, só com sigla de órgão
       conhecido (`SSP`); se o texto traz o órgão com UF, só essa forma vale
       ("IIRGD.SSP" não confirma `SSP/RJ` dentro de "IIRGD.SSP.SP");
     - UF do RG: o órgão com essa UF ("IIRGD.SSP.SP") ou "ESTADO DE <nome>"; a UF da
       naturalidade ("CIDADE - SP") nunca confirma a de emissão;
     - série e UF da CTPS: o carimbo "dígitos-UF".
     A invariante 1 continua: o campo precisa de leitura `LEGIVEL` do VLM, desta
     confirmação pelo OCR e das regras. Descartados: (b) tornar os campos informativos;
     (c) manter, com todo RG antigo de SP em revisão.
136. **Rótulo em duas linhas** ("REGISTRO" sobre "GERAL"): a busca de rótulos também
     considera pares de trechos curtos empilhados e alinhados à esquerda.
137. **Valor acima da linha do rótulo** (formulário com linha pontilhada): nova medida
     `acima_max_alturas` na região de ancoragem, desligada no padrão e 3 alturas na CTPS
     física (`ANCORAGEM_REGIOES`).
138. **Aquecimento do OCR no avaliador:** o PaddleOCR é carregado antes da primeira leitura,
     como a API faz no startup (a primeira leitura passava dos 30 s do tempo limite).
139. **Teste do campo apagado sem campos deduzidos:** apagar um ponto da imagem não apaga a
     informação de onde o campo se deduz, e devolver o valor deduzido não é alucinação.

`VERSAO_SCHEMAS` passa a 0.6. Em aberto: documento cortado com todos os críticos visíveis
(a CNH do lote foi recusada como `DOCUMENTO_CORTADO`).
140. **Prompt: exceção estreita para órgão e UF emissora.** Os prompts de extração
     (`leitura_visual.md`, `extracao.md`) proíbem deduzir um campo de outro; o modelo
     devolvia órgão e UF do verso do RG antigo como `AUSENTE`, contra a decisão 129. Nova
     exceção: órgão e UF sem campo próprio podem ser identificados pelo nome ou sigla do órgão
     impressos (cabeçalho ou assinatura de quem emite), transcritos como aparecem e com
     `rotulo_visto` vazio. Sem exemplo de valor (invariante 7). Conferido no lote real de 6
     imagens (invariante 12): aprovados 2 → 3, críticos aprovados 4 → 10, erro escapado 0 →
     0, alucinação 0 → 0; o modo medição (só o VLM) teve 1 erro em 18 críticos, barrado pela
     esteira. A amostra é pequena demais para demonstrar a meta (limite superior 25,9%).
141. **Documento cortado segue pela esteira (responsável, 2026-11-28).** O corte (contorno
     colado na borda além de `QUALIDADE_CORTE_MAX`) deixa de reprovar no pré-processamento:
     fica registrado na auditoria (`AvaliacaoQualidade.cortado`) e a decisão de sempre
     cuida do que o corte esconder (crítico `AUSENTE` → revisão; `ILEGIVEL` → 422). Caso
     real: a CNH do primeiro lote tinha o rodapé do verso cortado, com todos os críticos
     visíveis e ancorados. `QUALIDADE_CORTE_REPROVA=true` volta ao 422 `DOCUMENTO_CORTADO`,
     que continua no contrato. Descartado: manter o 422 por padrão.

## 2026-11-29 · Escalada com a OpenAI real

142. **Esforço de raciocínio próprio para a releitura.** A releitura dirigida (modelo de
     escalada) nunca rodou nas rodadas reais: o adaptador mandava o mesmo
     `reasoning.effort = "none"` da leitura principal, e o gpt-6.1-sol responde 400 ("'none' is
     not supported…; supported values are low, medium, high, xhigh, max", texto do próprio erro
     da API). O campo ficava sem releitura e ia para revisão; o custo da escalada aparecia como
     zero. Nova configuração `LEITOR_VISUAL_ESFORCO_RACIOCINIO_ESCALADA` (padrão `low`, o menor
     aceito), usada nas chamadas de releitura; entra em `versao_pipeline`
     (`raciocinio:<principal>/<escalada>`). A estimativa de custo avisa que os tokens de
     raciocínio da escalada não estão no plano. Conferido com uma chamada real num recorte
     sintético. Descartado: omitir o parâmetro na releitura (o padrão do modelo pode ser um
     esforço maior e mais caro, sem controle).
143. **O avaliador explica por que cada documento não foi aprovado** (`avaliacao/nao_aprovados.py`),
     sem novas chamadas: por documento não aprovado, os campos críticos que bloquearam, com
     leitura, ancoragem (status e detalhe), validação (motivos e regras) e releitura
     (`EXECUTADA`, `NAO_EXECUTADA` com o motivo, ou `NAO_DISPARADA`); agregados de motivos por
     campo e de detalhe da ancoragem dos críticos. Só ids, códigos e nomes de campo. O
     registro é separado de `metricas.registrar` para o recálculo das opções (decisão 122) não
     herdar os bloqueios da rodada. Motivo: na primeira rodada real foi preciso rodar a esteira
     à parte, com custo de API, para saber por que os RGs foram para revisão.
144. **Gerador sintético cobre os casos do primeiro lote real.** Novos: RG antigo com órgão só
     na linha "IIRGD.SSP.<UF>" e frente com "ESTADO DE <nome>"/"SECRETARIA DA SEGURANÇA
     PÚBLICA"; CTPS física (valor acima da linha, série em carimbo "dígitos-UF", modelo novo com
     CPF e antigo sem); página de contrato da CTPS física (422 `LADO_SEM_DADOS`); comprovante e
     CPF digital; CNH cortada; crítico borrado (`ILEGIVEL`); VLM tirando a UF da naturalidade
     (não ancora). Casos por posição fixa (ciclo de 12, blocos de 24) para não sumirem com a
     semente. O exemplo de gabarito passa a 13 linhas, com todos os subtipos.
145. **Imagens sintéticas determinísticas byte a byte.** O `Image.effect_noise` do Pillow usa o
     `rand()` global da libc, que a semente do Python não controla (o sha256 mudava conforme a
     ordem dos testes). O ruído passa a vir de `numpy.random.default_rng((semente, índice))`; o
     teste do exemplo volta a comparar o sha256. A estimativa de custo e o campo apagado
     passam a usar a mesma função de campos apagáveis (sem os deduzidos, decisão 139).

## 2026-11-29 · Lacuna L1 e estratificação

146. **Lacuna L1 (rótulo de outro campo) fechável por configuração, ainda desligada.** A
     ancoragem aceita o `rotulo_visto` do VLM (decisão 75); o VLM pode declarar o rótulo de um
     campo vizinho ("FILIAÇÃO" no `nome`) e ancorar ali o valor errado, aprovando-o em campo
     crítico sem regra. Nova configuração `ANCORAGEM_ROTULO_VISTO`: `aceitar` (padrão, o
     comportamento atual), `sem_rotulo_alheio` (descarta o rótulo visto quando ele se parece
     mais com o rótulo de outro campo do subtipo; mantém as variantes legítimas) e
     `so_definicao` (só os rótulos da definição). Vale na ancoragem e na localização, e entra
     em `versao_pipeline` (`ancoragem:<versão>/<modo>`). Os campos deduzidos (decisão 135) não
     dependem de rótulo. Medido no sintético (partição de ajuste): os três modos dão o mesmo
     resultado (20 aprovados, 0 erro escapado, ancoragem dos críticos 97,5%). O padrão só muda
     com a decisão do responsável; recomendado `sem_rotulo_alheio`.
147. **Estratificação conta a UF `NAO_IDENTIFICADO`** numa linha própria, nos subtipos em que ela
     aparece (o normal no CPF, documento federal). Antes esses itens sumiam da contagem.
148. **`sem_rotulo_alheio` passa a ser o padrão** (responsável, 2026-11-29). Rodada real no lote de
     6 imagens com a releitura corrigida (decisão 142) e o novo padrão: 4 aprovados, 2 em
     revisão, 0 em 422, 16 críticos aprovados, 0 erro escapado e 0 alucinação (iguais à rodada
     anterior); ancoragem dos críticos 96%; a releitura rodou pela primeira vez com a OpenAI
     real (1 de 1, R$ 0,0008 por documento). O caso que ela não resolveu (data com o rótulo
     apagado, VLM e escalada concordando, OCR com o mesmo valor fora da região) está no
     relatório preliminar e cai na decisão em aberto "duas de três sem o OCR".

## 2026-11-29 · Modelo do gabarito para preencher

149. **Um CSV em branco por subtipo, gerado da definição dos campos** (`uv run gabarito modelo`,
     versionado em `docs/modelo-gabarito/`, com as instruções de preenchimento e `campos.md`).
     Cada modelo tem só as colunas do subtipo, separador `;` e UTF-8 com BOM, para abrir direto
     no Excel em português; um teste falha se os modelos versionados divergirem da definição.
     O `importar-csv` aceita vários CSVs ou uma pasta, aponta a mesma imagem em dois CSVs e
     ignora linhas em branco. Descartados: um CSV único com as 40 colunas de todos os
     subtipos (fácil errar a coluna) e planilha .xlsx (dependência nova e conversão para o
     importador).

## 2026-12-18 · Respostas do responsável às decisões em aberto

Respostas à lista de 2026-12-04, aprovadas pelo responsável.

150. **Falha de extração responde 422**, padrão de `HTTP_STATUS_FALHA_EXTRACAO` (o 400 continua
     possível por configuração).
151. **Retenção:** `ARTEFATOS_TTL=8h`. Casos em revisão com prazo de 30 dias
     (`CASOS_REVISAO_TTL=30d`, novo padrão; antes, sem expiração) e acesso só para quem revisa.
     Os casos já ficam à parte: prefixo próprio no armazenamento de objetos (`revisao/<id_caso>/`,
     cópia do pacote de auditoria) e tabela própria (`casos_revisao`). A API não expõe casos em
     revisão; o acesso é por `uv run revisao exportar|importar`, com as credenciais do banco e
     do S3. Restringir esse prefixo e essa tabela ao papel de revisor é configuração de
     infraestrutura (política do bucket e permissões do banco), a fazer no ambiente de
     produção.
152. **Escopo:** CRNM, DPRNM e comprovante de endereço ficam fora até o Portão 2+3 passar
     (continuam recusados como hoje). O comprovante de situação cadastral conta como CPF, no
     subtipo `CPF_COMPROVANTE`, que já existe.
153. **Nomes do contrato:** ficam os nomes em português do plano até o dono do sistema de
     destino mandar a lista. O envelope `DocInfo`, com chaves em inglês, do relatório do
     fornecedor anterior não é adotado.
154. **Autenticação da API:** uma chave de API para cada sistema que chama o serviço. Desenho e
     implementação nas decisões seguintes.
155. **PDF da CTPS com várias páginas:** só a primeira página por enquanto (confirma a decisão 11).
156. **Contratos manuscritos da CTPS física são informativos** (como já estão na definição dos
     campos). Resolve o conflito entre a tabela de campos e a seção "Nunca fazer" do plano.
157. **CBO:** o arquivo é baixado à mão do site do MTE (captcha) e importado com
     `uv run tabelas cbo --arquivo`.
158. **Portão 1:** fica registrado que seguir para as Fases 2 e 3 com o Portão 1 "não atingido"
     (`docs/relatorios/fase-1.md`) foi aceito. O baseline da Fase 1 roda no gabarito real antes
     da rodada do Portão 2+3.

Continuam esperando o gabarito com volume: quantidade mínima por subtipo e UF, "duas de três
sem o OCR" (segue em revisão), modelo inicial, PaddleOCR ou serviço em nuvem, calibração das
sinalizações de captura e providers da Fase 4.

### Autenticação por chave de API (implementação da decisão 154)

159. **Chave no header `X-API-Key`, checada num middleware ASGI puro, o mais externo.** Ele não
     lê o corpo: sem chave ou com chave inválida, a resposta é 401 antes do 413 e da validação.
     Fecha por padrão: só `/health` e a documentação (`/openapi.json`, `/docs`, `/redoc`) ficam
     abertos, e rota nova nasce protegida. O 401 segue o contrato de erro (`NAO_AUTENTICADO`,
     motivos `CHAVE_API_AUSENTE` e `CHAVE_API_INVALIDA`, ação `CORRIGIR_REQUISICAO`, header
     `WWW-Authenticate`); o OpenAPI declara o esquema `apiKey`. Header repetido é recusado.
     Descartados: dependência do FastAPI (roda depois do parse do corpo) e proteger só `/v1`.
160. **Só o hash da chave fica na configuração.** `API_CHAVES` é `{"<sistema>": "<sha256>"}`,
     comparado com `hmac.compare_digest`; os valores são `SecretStr`, e erros de configuração
     não mostram o valor recebido (efeito para todas as configurações). Hash fora do formato ou
     repetido entre sistemas é recusado. `API_AUTENTICACAO=true` por padrão; ligada e sem chave,
     tudo fica 401, com aviso no log ao subir. `uv run chave-api gerar --sistema NOME` gera a
     chave (mostrada uma única vez) e a entrada com o hash; `make setup` cria uma chave
     `local` em `.chave-api-local` (fora do git) para o `make up`.
161. **Cada sistema só vê o que criou.** Processamento e tarefa guardam o `sistema` (migração
     0003, coluna anulável). O `GET /v1/extracoes/{id}` de outro sistema recebe o mesmo 404 de um
     id desconhecido. O cache por hash da imagem é escopado por sistema (o sistema entra na
     chave do cache, e o dono é conferido de novo). Registro sem sistema (antigo, ou criado com
     a autenticação desligada) só casa com sistema nulo: fica invisível para sistemas
     autenticados até expirar pelo TTL. O `sistema` (nunca a chave) entra no `auditoria.json` e
     nos logs; recusas geram `autenticacao_recusada` só com motivo e id.
162. **Troca de chave sem queda e revogação.** `API_CHAVES` aceita, por sistema, um hash ou uma
     lista de até 2 (`{"erp": ["<sha256 nova>", "<sha256 antiga>"]}`); as duas chaves autenticam
     como o mesmo sistema e enxergam as mesmas extrações. A comparação passa por todos os
     hashes de todos os sistemas, sem parar no primeiro; hash repetido em qualquer lugar é
     recusado e as mensagens citam só a posição (entrada e hash). Procedimento de troca:
     (1) `uv run chave-api gerar --sistema NOME`; (2) pôr o hash novo junto do antigo, numa
     lista, e reiniciar todas as instâncias; (3) o sistema que chama passa a usar a chave nova;
     (4) tirar o hash antigo e reiniciar de novo. Revogação (chave vazada): tirar o hash dela e
     reiniciar todas as instâncias. Descartado: um hash por sistema (a troca derrubava o
     chamador até ele trocar do lado dele; um nome de sistema novo deixaria as extrações já
     enfileiradas no nome antigo e elas dariam 404).
163. **Documentação do OpenAPI pode exigir a chave.** `API_DOCUMENTACAO_ABERTA` (padrão `true`):
     com `false`, `/docs`, `/redoc` e `/openapi.json` passam a exigir a chave como as rotas
     `/v1`, o que reduz o que um desconhecido descobre da API; recomendado em produção. Com
     `false`, o `/openapi.json` continua disponível para quem manda o `X-API-Key`, como `curl`
     ou o gerador de cliente de um sistema integrado, e `/docs` e `/redoc` ficam fechados para
     uso no navegador, que não envia o header ao abrir a página nem quando o Swagger UI busca o
     `/openapi.json`; a intenção é essa. O `/health` continua sempre aberto. O log
     `autenticacao_recusada` passa a levar a rota (o caminho, sem a query string), para achar um
     chamador mal configurado.

## 2026-12-23 · Subtype confirmation by the printed title

164. **The subtype is not confirmed by the printed title read by the OCR** (owner, 2026-12-23).
     The VLM's classification stays the only source of the subtype. The owner turned down a
     deterministic check of the document title in the OCR text because the title cannot always
     be read: it may be cropped, missing from some layouts, or printed in many variants. Known
     consequence, kept on record: a document that is not a CPF document but prints someone
     else's CPF (a utility bill, for example) and that the VLM classifies as `CPF_COMPROVANTE`
     can have that CPF anchored and approved; the evaluation on the ground truth is where such
     cases show up. Discarded: requiring the title, or sending to review when it is missing,
     which would send to review every document whose title cannot be read.
