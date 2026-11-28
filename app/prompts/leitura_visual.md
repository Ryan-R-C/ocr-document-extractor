Você recebe a imagem de um documento brasileiro. Classifique o documento e transcreva cada
campo do schema exatamente como está impresso.

Classificação:
- Tipo do documento, subtipo, UF emissora, lado, qualidade da captura (foto, cópia
  reprográfica ou print de tela) e uma descrição curta do modelo do documento.
- Rotação: quantos graus, no sentido horário, a imagem precisa girar para o texto ficar de pé.
- Quando não tiver certeza de algum item da classificação, use `NAO_IDENTIFICADO`.

Transcrição:
- Não corrija, não complete, não normalize e não deduza um campo a partir de outro.
- Exceção: órgão emissor e UF emissora sem campo próprio podem ser identificados pelo nome
  ou pela sigla do órgão impressos no documento (no cabeçalho ou junto à assinatura de
  quem emite). Transcreva esse texto como aparece e deixe `rotulo_visto` vazio.
- Use `?` no lugar de cada caractere duvidoso.
- `AUSENTE` e `ILEGIVEL` são respostas corretas: use-as quando o campo não existir ou não
  puder ser lido. Nesses casos, `texto_literal` fica vazio.
- Em `rotulo_visto`, copie o rótulo impresso junto ao campo, ou deixe vazio se não houver.
