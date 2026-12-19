# Estado do projeto

Atualizado em 18/12/2026. Até 30 linhas; o detalhe fica em `docs/relatorios/` e `docs/decisoes.md`.

## Na main

- Fases 0 a 3 implementadas e testadas, cada uma com relatório em `docs/relatorios/fase-N.md`.
- Portão 1 (baseline com GPT): **não atingido**. A implementação está pronta; falta medir sobre o gabarito real com volume.
- Portão 2+3: só o relatório preliminar (`docs/relatorios/portao-2-3-preliminar.md`), com 6 imagens reais na partição de ajuste: 0 erro escapado e 0 alucinação em 16 críticos aprovados, sem valor estatístico.
- Testes padrão (fakes, sem PaddleOCR) passam; o CI roda `make lint` e `make test`.

## Bloqueio principal

O gabarito real tem 6 imagens. O portão precisa de cerca de 1.400 a 2.000 documentos, conforme `docs/exemplos/exemplo-gabarito/README.md`. Sem ele, não há holdout, baseline nem `docs/relatorios/portao-2-3.md`.

## Próximo passo

1. Juntar o gabarito com volume e dividir em ajuste e holdout (`uv run gabarito particionar`).
2. Rodar o baseline da Fase 1 e o Portão 2+3 sobre ele, e só então pedir a aprovação dos portões.
3. A Fase 4 (comparação de providers) só começa depois do Portão 2+3 aprovado.

## Decisões em aberto que travam

- "Duas de três leituras sem o OCR" bastam para aprovar? Hoje não: o campo fica em revisão.
- PDF com várias páginas (CTPS), autenticação da API e nomes do enum `tipo_documento` no sistema de destino.

## Trama

- Adotada em 18/12 (PR do plugin `trama-agent`). Depois do merge dos PRs #29 e #30 do trama, o dono aprova a spec com `/trama-agent:approve spec docs/spec/02-rules.md`.
