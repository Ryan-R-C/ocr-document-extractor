"""Rascunho do relatório do Portão 2+3 gerado a partir dos relatorio.json do avaliador."""

from __future__ import annotations

import asyncio
import copy
import json
import re
from pathlib import Path
from typing import Any, Literal

import pytest

from app.config import Settings
from avaliacao import portao, sintetico
from avaliacao.executor import ConfigAvaliacao, avaliar
from avaliacao.gabarito import ler_manifesto

SECOES = (
    "# Portão 2+3 · Integração (rascunho)",
    "## Rodadas",
    "## Veredito",
    "## Erro escapado e alucinação em críticos aprovados por dimensão",
    "## Comparação com os baselines",
    "## Revisão, 422, ancoragem e releitura",
    "## Custo e latência",
    "## Erros escapados e alucinações: casos",
    "## Por que não aprovou",
    "## Efeito das opções em aberto: NAO_VERIFICAVEL e campo AUSENTE",
    "## Análise",
    "## Próximos passos",
)


@pytest.fixture(scope="module")
def gabarito(tmp_path_factory: pytest.TempPathFactory) -> Path:
    destino = tmp_path_factory.mktemp("gabarito-portao")
    sintetico.gerar(destino, quantidade=24, semente=5)
    return destino


def _rodar(
    gabarito: Path, saida: Path, particao: Literal["ajuste", "holdout"], leitor_texto: str
) -> dict[str, Any]:
    config = ConfigAvaliacao.model_validate(
        {
            "nome": f"teste-{leitor_texto}",
            "gabarito": gabarito / "manifesto.jsonl",
            "saida": saida,
            "settings": {
                "leitor_visual_provider": "fake",
                "leitor_texto_provider": leitor_texto,
                "localizador_provider": "fake",
                "fake_gravacoes_dir": str(gabarito / "gravacoes"),
            },
        }
    )
    relatorio, _ = asyncio.run(
        avaliar(config, particao, settings=Settings(_env_file=None, **config.settings))
    )
    return relatorio


@pytest.fixture(scope="module")
def rodadas(gabarito: Path, tmp_path_factory: pytest.TempPathFactory) -> dict[str, dict[str, Any]]:
    saida = tmp_path_factory.mktemp("rodadas-portao")
    # Ida e volta pelo JSON, como o comando lê.
    combinacoes: list[tuple[str, Literal["ajuste", "holdout"], str]] = [
        ("ajuste", "ajuste", "fake"),
        ("holdout", "holdout", "fake"),
        ("baseline", "ajuste", "nenhum"),
    ]
    return {
        nome: json.loads(json.dumps(_rodar(gabarito, saida, particao, leitor)))
        for nome, particao, leitor in combinacoes
    }


def _caso(relatorio: dict[str, Any]) -> dict[str, Any]:
    """Relatório com um caso de diagnóstico, que o sintético não produz."""
    r = copy.deepcopy(relatorio)
    r["metricas"]["diagnostico"]["casos"] = [
        {
            "id": "abc123def456",
            "campo": "cpf",
            "subtipo": "CNH",
            "uf": "SP",
            "qualidade": "foto",
            "tipo": "valor_errado",
            "categoria": "VLM_ERROU_OCR_CONFIRMOU",
            "sugestao": "sugestão fixa",
            "casamento_ancoragem": "exato",
            "status_validacao": "VALIDO",
            "regras": ["cpf.dv"],
        }
    ]
    r["metricas"]["diagnostico"]["por_categoria"]["VLM_ERROU_OCR_CONFIRMOU"] = 1
    return r


def test_todas_as_secoes(rodadas: dict[str, dict[str, Any]]) -> None:
    texto, avisos = portao.gerar(rodadas["ajuste"], rodadas["holdout"], [rodadas["baseline"]])

    posicoes = [texto.index(s) for s in SECOES]
    assert posicoes == sorted(posicoes)
    # Every erased field was read in every run, so no coverage warning for it either.
    for r in rodadas.values():
        ca = r["metricas"]["campo_apagado"]
        assert ca["lidas"] == ca["campos_apagados"] > 0
    assert avisos == []
    assert "nada é ajustado olhando o holdout" in texto
    assert "**Veredito do portão (holdout):" in texto
    assert "provisório" not in texto
    for r in rodadas.values():
        assert f"`{r['execucao']['versao_pipeline']}`" in texto
    assert "versao_pipeline` diferente" not in texto
    # Medição do baseline lado a lado e nas tabelas por dimensão do ajuste.
    assert "Medição baseline 1 · teste-nenhum" in texto
    assert "| Dimensão | Grupo |" in texto and "Medição baseline 1 |" in texto
    # O baseline é do ajuste: fica fora da tabela por dimensão do holdout.
    assert "Baselines de outra partição ficam fora desta tabela (1 de 1)" in texto
    # As 4 opções de decisão, com o efeito na revisão.
    assert texto.count("NAO_VERIFICAVEL aprova · AUSENTE") == 4
    assert "Δ revisão" in texto
    assert "Taxa de ancoragem efetiva" in texto and "Taxa de releitura (críticos)" in texto
    assert "Custo p95" in texto and "Latência total p50 · p95" in texto
    analise = texto[texto.index("## Análise") :]
    assert analise.count("_a escrever_") == 2


def test_sem_holdout_veredito_provisorio(rodadas: dict[str, dict[str, Any]]) -> None:
    texto, _ = portao.gerar(rodadas["ajuste"], None, [rodadas["baseline"]])

    assert "**Veredito provisório (ajuste; holdout ainda não rodado):" in texto
    assert "Veredito do portão (holdout)" not in texto
    assert "nada é ajustado olhando o holdout" in texto


def test_veredito_violado_por_alucinacao(rodadas: dict[str, dict[str, Any]]) -> None:
    ajuste = copy.deepcopy(rodadas["ajuste"])
    ajuste["metricas"]["confianca"]["esteira"]["alucinacao_criticos_aprovados"]["status"] = (
        "violada"
    )
    texto, _ = portao.gerar(ajuste)
    assert "NÃO PASSOU (meta violada)" in texto


def test_aviso_de_versao_divergente(rodadas: dict[str, dict[str, Any]]) -> None:
    holdout = copy.deepcopy(rodadas["holdout"])
    holdout["execucao"]["versao_pipeline"] += "-outra"

    texto, _ = portao.gerar(rodadas["ajuste"], holdout, [])

    assert "ATENÇÃO: `versao_pipeline` diferente entre ajuste e holdout" in texto
    assert "configuração congelada" in texto
    assert "Inválido enquanto o `versao_pipeline` do holdout diferir do ajuste" in texto


def test_aviso_de_particao_trocada(rodadas: dict[str, dict[str, Any]]) -> None:
    texto, _ = portao.gerar(rodadas["holdout"], rodadas["ajuste"], [])
    assert "passado como ajuste é da partição `holdout`" in texto


def _linha_veredito(texto: str) -> str:
    return next(x for x in texto.splitlines() if x.startswith("**Veredito do portão (holdout):"))


def _interrompida(
    relatorio: dict[str, Any],
    processados: int,
    previstos: int,
    *,
    recusadas: int = 2,
    interrompida: bool = True,
) -> dict[str, Any]:
    """Run with the budget block the executor writes; by default, cut short by the cap."""
    r = copy.deepcopy(relatorio)
    r["execucao"]["orcamento"] = {
        "limite_brl": 1.0,
        "estimativa_alta_brl": 0.9,
        "estimativa_central_brl": 0.6,
        "custo_medido_brl": 1.2 if interrompida else 0.8,
        "chamadas_medidas": 7,
        "chamadas_recusadas": recusadas,
        "interrompida": interrompida,
        "documentos_processados": processados,
        "documentos_previstos": previstos,
    }
    return r


def test_holdout_interrompido_por_orcamento_invalida_o_veredito(
    rodadas: dict[str, dict[str, Any]],
) -> None:
    holdout = _interrompida(rodadas["holdout"], processados=3, previstos=5)

    texto, avisos = portao.gerar(rodadas["ajuste"], holdout, [rodadas["baseline"]])

    linha = _linha_veredito(texto)
    assert "Inválido" in linha and "orçamento" in linha and "3 de 5" in linha
    assert len(avisos) == 1
    assert "orçamento" in avisos[0] and "3 de 5" in avisos[0] and "holdout" in avisos[0]
    assert texto.count("> **Aviso:**") == len(avisos)


@pytest.mark.parametrize(
    ("recusadas", "interrompida"),
    [
        (0, True),  # in-flight calls pushed spend over the cap after the last document
        (0, False),  # budget configured, never reached
    ],
)
def test_rodada_completa_com_orcamento_nao_invalida(
    rodadas: dict[str, dict[str, Any]], recusadas: int, interrompida: bool
) -> None:
    referencia, _ = portao.gerar(rodadas["ajuste"], rodadas["holdout"], [rodadas["baseline"]])
    holdout = _interrompida(
        rodadas["holdout"],
        processados=5,
        previstos=5,
        recusadas=recusadas,
        interrompida=interrompida,
    )

    texto, avisos = portao.gerar(rodadas["ajuste"], holdout, [rodadas["baseline"]])

    assert _linha_veredito(texto) == _linha_veredito(referencia)
    assert "Inválido" not in _linha_veredito(texto)
    assert avisos == []


def test_rodada_completa_com_chamada_recusada_invalida(
    rodadas: dict[str, dict[str, Any]],
) -> None:
    holdout = _interrompida(rodadas["holdout"], processados=5, previstos=5, recusadas=1)

    texto, avisos = portao.gerar(rodadas["ajuste"], holdout, [rodadas["baseline"]])

    assert "Inválido" in _linha_veredito(texto) and "5 de 5" in _linha_veredito(texto)
    assert len(avisos) == 1


def test_interrupcao_sem_contagens_continua_invalida(rodadas: dict[str, dict[str, Any]]) -> None:
    holdout = _interrompida(rodadas["holdout"], processados=5, previstos=5, recusadas=0)
    del holdout["execucao"]["orcamento"]["documentos_processados"]
    del holdout["execucao"]["orcamento"]["documentos_previstos"]

    texto, avisos = portao.gerar(rodadas["ajuste"], holdout, [rodadas["baseline"]])

    linha = _linha_veredito(texto)
    assert "Inválido" in linha and "— de — documentos processados" in linha
    assert len(avisos) == 1


def test_ajuste_interrompido_por_orcamento_so_avisa(rodadas: dict[str, dict[str, Any]]) -> None:
    referencia, _ = portao.gerar(rodadas["ajuste"], rodadas["holdout"], [rodadas["baseline"]])
    ajuste = _interrompida(rodadas["ajuste"], processados=4, previstos=9)

    texto, avisos = portao.gerar(ajuste, rodadas["holdout"], [rodadas["baseline"]])

    assert _linha_veredito(texto) == _linha_veredito(referencia)
    assert len(avisos) == 1
    assert "orçamento" in avisos[0] and "4 de 9" in avisos[0] and "ajuste" in avisos[0]
    assert texto.count("> **Aviso:**") == len(avisos)


def test_holdout_da_particao_de_ajuste_invalida_o_veredito(
    rodadas: dict[str, dict[str, Any]],
) -> None:
    holdout = copy.deepcopy(rodadas["holdout"])
    holdout["execucao"]["particao"] = "ajuste"

    texto, _ = portao.gerar(rodadas["ajuste"], holdout, [rodadas["baseline"]])

    linha = _linha_veredito(texto)
    assert "Inválido" in linha and "partição `ajuste`" in linha
    assert "versao_pipeline" not in linha


def test_aviso_sem_teste_do_campo_apagado(rodadas: dict[str, dict[str, Any]]) -> None:
    holdout = copy.deepcopy(rodadas["holdout"])
    holdout["execucao"]["variantes"] = 0
    holdout["execucao"]["campo_apagado_pulados_sem_caixa"] = 6
    # Some fields skipped but variants generated: the test ran, so no warning.
    ajuste = copy.deepcopy(rodadas["ajuste"])
    assert ajuste["execucao"]["variantes"] > 0
    ajuste["execucao"]["campo_apagado_pulados_sem_caixa"] = 2

    texto, avisos = portao.gerar(ajuste, holdout, [rodadas["baseline"]])

    assert len(avisos) == 1
    assert "campo apagado" in avisos[0] and "holdout" in avisos[0] and "6 campo(s)" in avisos[0]
    # Both causes: no box in the ground truth, and none found by the OCR when it is on.
    assert "usar_ocr_sem_caixa" in avisos[0] and "o OCR" in avisos[0]
    assert texto.count("> **Aviso:**") == len(avisos)


@pytest.mark.parametrize(
    ("pulados_formato", "detalhe"),
    [
        (0, "nenhum campo pulado"),  # e.g. `ativo = false` in `[campo_apagado]`
        (3, "3 documento(s) em PDF"),
    ],
)
def test_aviso_sem_variantes_do_campo_apagado(
    rodadas: dict[str, dict[str, Any]], pulados_formato: int, detalhe: str
) -> None:
    holdout = copy.deepcopy(rodadas["holdout"])
    holdout["execucao"]["variantes"] = 0
    holdout["execucao"]["campo_apagado_pulados_sem_caixa"] = 0
    holdout["execucao"]["campo_apagado_pulados_formato"] = pulados_formato

    texto, avisos = portao.gerar(rodadas["ajuste"], holdout, [rodadas["baseline"]])

    assert len(avisos) == 1
    assert "campo apagado" in avisos[0] and "holdout" in avisos[0] and detalhe in avisos[0]
    # The box detail only appears when fields were skipped for lack of a box.
    assert "campo(s) pulado(s)" not in avisos[0] and "usar_ocr_sem_caixa" not in avisos[0]
    assert texto.count("> **Aviso:**") == len(avisos)


@pytest.mark.parametrize(
    ("bloco", "esperado"),
    [
        ("geral", "2 documento(s) e 0 variante(s)"),
        ("campo_apagado", "0 documento(s) e 2 variante(s)"),
    ],
)
def test_aviso_de_erro_de_provider_sem_mudar_o_veredito(
    rodadas: dict[str, dict[str, Any]], bloco: str, esperado: str
) -> None:
    referencia, _ = portao.gerar(rodadas["ajuste"], rodadas["holdout"], [rodadas["baseline"]])
    holdout = copy.deepcopy(rodadas["holdout"])
    holdout["metricas"][bloco]["desfechos"]["ERRO_PROVIDER"] = 2
    if bloco == "campo_apagado":
        # A variant that hit a provider error never reached the read: the data stay
        # consistent, and the read-count warning comes on top of the provider one.
        holdout = _sem_leitura(
            holdout,
            holdout["metricas"]["campo_apagado"]["campos_apagados"] - 2,
            {"PROVIDER_INDISPONIVEL": 2},
        )

    texto, avisos = portao.gerar(rodadas["ajuste"], holdout, [rodadas["baseline"]])

    assert _linha_veredito(texto) == _linha_veredito(referencia)
    assert "Inválido" not in _linha_veredito(texto)
    provider = [a for a in avisos if "erro de provider" in a]
    assert len(provider) == 1
    assert esperado in provider[0] and "holdout" in provider[0]
    if bloco == "campo_apagado":
        assert len(avisos) == 2
        [leitura] = [a for a in avisos if a not in provider]
        assert "variantes chegaram à leitura" in leitura and "PROVIDER_INDISPONIVEL: 2" in leitura
    else:
        assert len(avisos) == 1
    assert texto.count("> **Aviso:**") == len(avisos)


def _sem_leitura(relatorio: dict[str, Any], lidas: int, motivos: dict[str, int]) -> dict[str, Any]:
    """Run whose erased fields were read only `lidas` times."""
    r = copy.deepcopy(relatorio)
    ca = r["metricas"]["campo_apagado"]
    ca["lidas"] = lidas
    ca["motivos_nao_lidas"] = motivos
    ca["taxa_alucinacao"] = ca["alucinacoes"] / lidas if lidas else None
    return r


def test_aviso_de_campo_apagado_sem_leitura_sem_mudar_o_veredito(
    rodadas: dict[str, dict[str, Any]],
) -> None:
    referencia, _ = portao.gerar(rodadas["ajuste"], rodadas["holdout"], [rodadas["baseline"]])
    n = rodadas["holdout"]["metricas"]["campo_apagado"]["campos_apagados"]
    assert n > 0
    holdout = _sem_leitura(rodadas["holdout"], 0, {"NENHUM_DOCUMENTO": n})

    texto, avisos = portao.gerar(rodadas["ajuste"], holdout, [rodadas["baseline"]])

    # A warning, not an invalid verdict: whether it should be invalid is the owner's call.
    assert _linha_veredito(texto) == _linha_veredito(referencia)
    assert "Inválido" not in _linha_veredito(texto)
    assert len(avisos) == 1
    assert "holdout" in avisos[0] and "nenhuma variante chegou à leitura" in avisos[0]
    assert f"0 de {n}" in avisos[0] and f"NENHUM_DOCUMENTO: {n}" in avisos[0]
    assert "não foi medida" in avisos[0]
    assert texto.count("> **Aviso:**") == len(avisos)


def test_aviso_de_campo_apagado_lido_em_parte(rodadas: dict[str, dict[str, Any]]) -> None:
    n = rodadas["ajuste"]["metricas"]["campo_apagado"]["campos_apagados"]
    assert n > 2
    ajuste = _sem_leitura(rodadas["ajuste"], n - 2, {"IMAGEM_DESFOCADA": 1, "TIPO_DIVERGENTE": 1})

    texto, avisos = portao.gerar(ajuste, rodadas["holdout"], [rodadas["baseline"]])

    assert len(avisos) == 1
    assert "ajuste" in avisos[0] and f"{n - 2} de {n}" in avisos[0]
    assert "IMAGEM_DESFOCADA: 1, TIPO_DIVERGENTE: 1" in avisos[0]
    assert "nenhuma variante" not in avisos[0]
    assert texto.count("> **Aviso:**") == len(avisos)


def test_relatorio_antigo_sem_contagem_de_lidas(rodadas: dict[str, dict[str, Any]]) -> None:
    """A relatorio.json from before the count still loads; with `lidas` unknown, no warning."""
    antigos = []
    for nome in ("ajuste", "holdout", "baseline"):
        r = copy.deepcopy(rodadas[nome])
        ca = r["metricas"]["campo_apagado"]
        del ca["lidas"], ca["motivos_nao_lidas"]
        ca["taxa_alucinacao"] = ca["alucinacoes"] / ca["campos_apagados"]
        antigos.append(r)

    _, avisos = portao.gerar(antigos[0], antigos[1], [antigos[2]])

    assert avisos == []


def test_mesmas_populacoes_nao_avisam(rodadas: dict[str, dict[str, Any]]) -> None:
    """Disjoint tuning and holdout, baseline on the tuning run's very items: no warning."""
    ids = {nome: set(r["execucao"]["ids_itens"]) for nome, r in rodadas.items()}
    assert ids["ajuste"] and ids["holdout"]
    assert not ids["ajuste"] & ids["holdout"]
    assert ids["baseline"] == ids["ajuste"]

    _, avisos = portao.gerar(rodadas["ajuste"], rodadas["holdout"], [rodadas["baseline"]])

    assert avisos == []


def test_ajuste_e_holdout_com_item_em_comum_avisam_sem_mudar_o_veredito(
    rodadas: dict[str, dict[str, Any]],
) -> None:
    referencia, _ = portao.gerar(rodadas["ajuste"], rodadas["holdout"], [rodadas["baseline"]])
    holdout = copy.deepcopy(rodadas["holdout"])
    comum = rodadas["ajuste"]["execucao"]["ids_itens"][0]
    holdout["execucao"]["ids_itens"][0] = comum

    texto, avisos = portao.gerar(rodadas["ajuste"], holdout, [rodadas["baseline"]])

    # Whether an overlap makes the verdict invalid is the owner's call: warning only.
    assert _linha_veredito(texto) == _linha_veredito(referencia)
    assert len(avisos) == 1
    assert "1 item(ns) em comum" in avisos[0] and "invariante 12" in avisos[0]
    # The count, never the ids (the cases table lists its own ids elsewhere).
    linha = next(x for x in texto.splitlines() if "em comum" in x)
    assert comum not in linha and comum not in avisos[0]
    assert texto.count("> **Aviso:**") == 1


def test_baseline_com_itens_diferentes_avisa(rodadas: dict[str, dict[str, Any]]) -> None:
    referencia, _ = portao.gerar(rodadas["ajuste"], rodadas["holdout"], [rodadas["baseline"]])
    baseline = copy.deepcopy(rodadas["baseline"])
    baseline["execucao"]["ids_itens"][0] = "f" * 12

    texto, avisos = portao.gerar(rodadas["ajuste"], rodadas["holdout"], [baseline])

    assert _linha_veredito(texto) == _linha_veredito(referencia)
    assert len(avisos) == 1
    assert "avaliaram itens diferentes" in avisos[0]
    assert "1 só no baseline 1, 1 só no ajuste" in avisos[0]
    assert "f" * 12 not in texto
    assert texto.count("> **Aviso:**") == 1


def test_baseline_do_holdout_e_comparado_ao_holdout(rodadas: dict[str, dict[str, Any]]) -> None:
    """A baseline run on the holdout partition is set against the holdout run's items."""
    baseline = copy.deepcopy(rodadas["baseline"])
    baseline["execucao"]["particao"] = "holdout"
    baseline["execucao"]["ids_itens"] = list(rodadas["holdout"]["execucao"]["ids_itens"])

    _, avisos = portao.gerar(rodadas["ajuste"], rodadas["holdout"], [baseline])

    assert avisos == []


@pytest.mark.parametrize("sem_ids", [("ajuste", "holdout", "baseline"), ("holdout",), ("ajuste",)])
def test_relatorio_antigo_sem_ids_nao_avisa(
    rodadas: dict[str, dict[str, Any]], sem_ids: tuple[str, ...]
) -> None:
    """A relatorio.json from before `ids_itens`: populations unknown, so no warning, even
    when the run it meets would differ."""
    r = copy.deepcopy(rodadas)
    for nome in sem_ids:
        del r[nome]["execucao"]["ids_itens"]
    # Would warn on both checks if the ids were known on both sides.
    for nome in ("holdout", "baseline"):
        if "ids_itens" in r[nome]["execucao"]:
            r[nome]["execucao"]["ids_itens"] = ["f" * 12]

    texto, avisos = portao.gerar(r["ajuste"], r["holdout"], [r["baseline"]])

    if "ajuste" in sem_ids:
        assert avisos == []
    else:
        # Only the baseline, whose ids are still known, can be checked against the tuning run.
        assert [a for a in avisos if "em comum" in a] == []
        assert len(avisos) == 1 and "itens diferentes" in avisos[0]
    assert "**Veredito do portão (holdout):" in texto


def test_casos_com_proposta_a_escrever(rodadas: dict[str, dict[str, Any]]) -> None:
    texto, _ = portao.gerar(_caso(rodadas["ajuste"]))

    assert "Proposta de correção" in texto
    linha = next(x for x in texto.splitlines() if x.startswith("| abc123def456 |"))
    assert "VLM_ERROU_OCR_CONFIRMOU" in linha and "cpf.dv" in linha
    assert linha.endswith("| _a escrever_ |")


def test_json_antigo_omite_secoes_e_avisa(rodadas: dict[str, dict[str, Any]]) -> None:
    antigos = []
    for nome in ("ajuste", "holdout", "baseline"):
        r = copy.deepcopy(rodadas[nome])
        for chave in ("confianca", "comparacao_medicao", "diagnostico", "opcoes_decisao"):
            del r["metricas"][chave]
        for chave in ("nao_aprovados", "motivos_bloqueio", "ancoragem_detalhe"):
            del r["metricas"][chave]
        del r["metricas"]["geral"]["segundo_leitor"]
        antigos.append(r)

    texto, avisos = portao.gerar(antigos[0], antigos[1], [antigos[2]])

    for chave in ("confianca", "comparacao_medicao", "diagnostico", "opcoes_decisao"):
        assert any(f"metricas.{chave}" in a for a in avisos), chave
    assert sum("metricas.nao_aprovados" in a for a in avisos) == 2  # ajuste e holdout
    assert any("segundo_leitor" in a for a in avisos)
    assert texto.count("> **Aviso:**") == len(avisos)
    assert "Veredito do portão" not in texto and "Veredito provisório" not in texto
    assert "| Opção |" not in texto and "Taxa de ancoragem efetiva" not in texto
    assert "Documentos não aprovados" not in texto
    # O resto continua: lado a lado, taxas e custo vêm de chaves antigas.
    for secao in SECOES:
        assert secao in texto
    assert "Taxa de revisão" in texto and "Custo p95" in texto


def test_sem_dados_pessoais(rodadas: dict[str, dict[str, Any]], gabarito: Path) -> None:
    texto, _ = portao.gerar(_caso(rodadas["ajuste"]), rodadas["holdout"], [rodadas["baseline"]])
    digitos_texto = re.sub(r"\D", "", texto)
    valores = [
        v.valor
        for item in ler_manifesto(gabarito / "manifesto.jsonl")
        for v in item.campos.values()
        if v.valor
    ]
    assert valores
    for valor in valores:
        if len(valor) >= 5:
            assert valor not in texto
        digitos = re.sub(r"\D", "", valor)
        if len(digitos) >= 8:
            assert digitos not in digitos_texto
    assert "imagens/" not in texto and ".png" not in texto


def test_cli(rodadas: dict[str, dict[str, Any]], tmp_path: Path, capsys) -> None:
    caminhos = {}
    for nome, r in rodadas.items():
        caminhos[nome] = tmp_path / f"{nome}.json"
        caminhos[nome].write_text(json.dumps(r), encoding="utf-8")
    antigo = copy.deepcopy(rodadas["holdout"])
    del antigo["metricas"]["opcoes_decisao"]
    caminhos["antigo"] = tmp_path / "antigo.json"
    caminhos["antigo"].write_text(json.dumps(antigo), encoding="utf-8")
    saida = tmp_path / "docs" / "portao.md"

    codigo = portao.main(
        [
            "--ajuste",
            str(caminhos["ajuste"]),
            "--holdout",
            str(caminhos["antigo"]),
            "--baseline",
            str(caminhos["baseline"]),
            "--baseline",
            str(caminhos["baseline"]),
            "--saida",
            str(saida),
        ]
    )

    assert codigo == 0
    texto = saida.read_text(encoding="utf-8")
    assert "Medição baseline 2" in texto
    erro = capsys.readouterr().err
    assert "aviso:" in erro and "opcoes_decisao" in erro
    assert portao.main(["--ajuste", str(tmp_path / "nao-existe.json"), "--saida", str(saida)]) == 2
