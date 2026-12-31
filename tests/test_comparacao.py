"""Side-by-side comparison of evaluator runs (`uv run comparar`)."""

from __future__ import annotations

import asyncio
import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest

from app.config import Settings
from avaliacao import sintetico
from avaliacao.comparacao import carregar, comparar
from avaliacao.estatistica import avaliar_meta
from avaliacao.executor import ConfigAvaliacao, avaliar
from avaliacao.gabarito import ler_manifesto

CRITICOS = 40

# Full-pipeline rows, in table order.
LINHAS_ESTEIRA = (
    "Erro escapado (esteira)",
    "Erro escapado (esteira): limite sup. 95% · status",
    "Alucinações em críticos aprovados (esteira, com campo apagado)",
    "Taxa de aprovação",
    "Taxa de revisão",
    "Taxa de ancoragem (antes da releitura)",
    "Taxa de ancoragem efetiva (depois da releitura)",
    "Taxa de releitura (críticos lidos)",
)


def _relatorio(
    nome: str,
    particao: str = "ajuste",
    escapados: int = 0,
    alucinacoes: int = 0,
    taxa_revisao: float = 0.25,
) -> dict[str, Any]:
    """The measurement-mode figures are fixed; the pipeline ones vary with the arguments."""
    return {
        "execucao": {
            "nome": nome,
            "leitor_visual": "fake:fake",
            "desenho": "unico",
            "raciocinio": "none/low",
            "modo": "padrao",
            "particao": particao,
        },
        "metricas": {
            "geral": {
                "documentos": 4,
                "subtipo_correto": 1.0,
                "uf_correta": 0.75,
                "lado_correto": None,
                "acuracia_criticos": 0.5,
                "acuracia": 0.25,
                "medicao": {"taxa_erro_escapado": 0.0, "alucinacoes_criticos": 0},
                "taxa_422": 0.125,
                "custo_brl": {"media": 0.01, "p95": 0.02},
                "latencia_ms": {"total": {"p50": 1200.0, "p95": 2500.4}},
                "criticos_aprovados": CRITICOS,
                "erros_escapados": escapados,
                "taxa_erro_escapado": escapados / CRITICOS,
                "alucinacoes_criticos_aprovados_incluindo_campo_apagado": alucinacoes,
                "taxa_aprovacao": 1 - taxa_revisao - 0.125,
                "taxa_revisao": taxa_revisao,
                "segundo_leitor": {
                    "taxa_ancoragem": 0.9,
                    "taxa_ancoragem_efetiva": 0.95,
                    "taxa_releitura": 0.1,
                    "releituras": 4,
                    "criticos_lidos": CRITICOS,
                },
            },
            "confianca": {
                "esteira": {"erro_escapado": avaliar_meta(escapados, CRITICOS, 0.005).como_dict()}
            },
            "campo_apagado": {"alucinacoes": 0},
            "tokens": {"extracao": {"entrada_media": 12345.0}},
        },
    }


def _linha(tabela: str, titulo: str) -> list[str]:
    for linha in tabela.splitlines():
        if linha.startswith(f"| {titulo} |"):
            return [c.strip() for c in linha.strip("|").split("|")][1:]
    raise AssertionError(f"linha {titulo!r} ausente")


def test_tabela_lado_a_lado() -> None:
    tabela = comparar([_relatorio("a"), _relatorio("b")])
    assert "| Métrica | a | b |" in tabela
    assert _linha(tabela, "Documentos") == ["4", "4"]
    assert _linha(tabela, "UF correta") == ["75.00%", "75.00%"]
    assert _linha(tabela, "Lado correto") == ["—", "—"]
    assert _linha(tabela, "Latência total p50 / p95") == ["1200 ms / 2500 ms"] * 2
    assert _linha(tabela, "Latência da leitura visual p50 / p95") == ["— / —"] * 2
    assert _linha(tabela, "Tokens de entrada (média por chamada)") == ["extracao 12.345"] * 2
    assert "Atenção" not in tabela


def test_metrica_ausente_vira_traco() -> None:
    antigo = _relatorio("antigo")
    del antigo["metricas"]["campo_apagado"]
    del antigo["metricas"]["tokens"]
    tabela = comparar([antigo, _relatorio("novo")])
    assert _linha(tabela, "Alucinações no campo apagado") == ["—", "0"]
    assert _linha(tabela, "Tokens de entrada (média por chamada)") == ["—", "extracao 12.345"]


def test_campo_apagado_mostra_quantos_foram_lidos() -> None:
    medido = _relatorio("medido")
    medido["metricas"]["campo_apagado"] = {"alucinacoes": 1, "campos_apagados": 5, "lidas": 4}
    sem_leitura = _relatorio("sem_leitura")
    sem_leitura["metricas"]["campo_apagado"] = {
        "alucinacoes": 0,
        "campos_apagados": 5,
        "lidas": 0,
    }
    # An older report, without the count, keeps the bare number.
    tabela = comparar([medido, sem_leitura, _relatorio("antigo")])
    assert _linha(tabela, "Alucinações no campo apagado") == [
        "1 (lidas 4 de 5)",
        "não medido (lidas 0 de 5)",
        "0",
    ]


def test_esteira_mostra_o_que_a_medicao_nao_ve() -> None:
    """Same VLM reads (same measurement figures), different OCR, anchoring or rules: only
    the full-pipeline rows tell the two runs apart."""
    a = _relatorio("a")
    b = _relatorio("b", escapados=2, alucinacoes=1, taxa_revisao=0.5)
    tabela = comparar([a, b])
    assert _linha(tabela, "Erro escapado (medição)") == ["0.00%", "0.00%"]
    assert _linha(tabela, "Alucinações em críticos (medição)") == ["0", "0"]
    assert _linha(tabela, "Erro escapado (esteira)") == ["0.00% (0/40)", "5.00% (2/40)"]
    assert _linha(tabela, "Erro escapado (esteira): limite sup. 95% · status") == [
        "7.22% · não demonstrada por amostra pequena",
        "14.92% · violada",
    ]
    assert _linha(tabela, "Alucinações em críticos aprovados (esteira, com campo apagado)") == [
        "0",
        "1",
    ]
    assert _linha(tabela, "Taxa de aprovação") == ["62.50%", "37.50%"]
    assert _linha(tabela, "Taxa de revisão") == ["25.00%", "50.00%"]
    assert _linha(tabela, "Taxa de ancoragem (antes da releitura)") == ["90.00%"] * 2
    assert _linha(tabela, "Taxa de ancoragem efetiva (depois da releitura)") == ["95.00%"] * 2
    assert _linha(tabela, "Taxa de releitura (críticos lidos)") == ["10.00% (4/40)"] * 2
    # Figures only: which run is better is the owner's call.
    assert "melhor" not in tabela.lower() and "pior" not in tabela.lower()


def test_relatorio_antigo_sem_as_chaves_da_esteira_mostra_traco() -> None:
    antigo = _relatorio("antigo")
    geral = antigo["metricas"]["geral"]
    for chave in (
        "criticos_aprovados",
        "erros_escapados",
        "taxa_erro_escapado",
        "alucinacoes_criticos_aprovados_incluindo_campo_apagado",
        "taxa_aprovacao",
        "taxa_revisao",
        "segundo_leitor",
    ):
        del geral[chave]
    del antigo["metricas"]["confianca"]
    # Has the escaped error but predates the confidence section.
    sem_confianca = _relatorio("sem_confianca")
    del sem_confianca["metricas"]["confianca"]
    tabela = comparar([antigo, sem_confianca, _relatorio("novo")])
    for titulo in LINHAS_ESTEIRA:
        assert _linha(tabela, titulo)[0] == "—", titulo
        assert _linha(tabela, titulo)[2] != "—", titulo
    assert _linha(tabela, "Erro escapado (esteira)")[1] == "0.00% (0/40)"
    assert _linha(tabela, "Erro escapado (esteira): limite sup. 95% · status")[1] == "—"


def _rodar(gabarito: Path, saida: Path, leitor_texto: str) -> dict[str, Any]:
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
        avaliar(config, "ajuste", settings=Settings(_env_file=None, **config.settings))
    )
    # Round trip through JSON, as the command reads it.
    resultado: dict[str, Any] = json.loads(json.dumps(relatorio))
    return resultado


@pytest.fixture(scope="module")
def gabarito(tmp_path_factory: pytest.TempPathFactory) -> Path:
    destino = tmp_path_factory.mktemp("gabarito-comparacao")
    sintetico.gerar(destino, quantidade=6, semente=5)
    return destino


def test_rodadas_reais_lado_a_lado_sem_valor_de_campo(gabarito: Path, tmp_path: Path) -> None:
    """Two real runs with the same fake VLM, with and without the OCR: the measurement rows
    match and the pipeline rows come from each report. No field value reaches the output
    (invariant 10)."""
    com_ocr = _rodar(gabarito, tmp_path, "fake")
    sem_ocr = _rodar(gabarito, tmp_path, "nenhum")
    texto = comparar([com_ocr, sem_ocr])
    erro_medicao = _linha(texto, "Erro escapado (medição)")
    assert erro_medicao[0] == erro_medicao[1] != "—"
    for titulo in LINHAS_ESTEIRA:
        assert _linha(texto, titulo)[0] != "—", titulo
    assert _linha(texto, "Taxa de aprovação")[0] != _linha(texto, "Taxa de aprovação")[1]
    # Same ground truth and partition: the same originals.
    assert "Itens avaliados: mesmos itens em todas as rodadas." in texto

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


def test_particoes_diferentes_avisam() -> None:
    tabela = comparar([_relatorio("a", "ajuste"), _relatorio("b", "holdout")])
    assert "partições diferentes" in tabela


def test_particao_desconhecida_avisa_sem_quebrar() -> None:
    sem_particao = copy.deepcopy(_relatorio("sem"))
    del sem_particao["execucao"]["particao"]
    tabela = comparar([sem_particao, _relatorio("com")])
    assert _linha(tabela, "Partição") == ["—", "ajuste"]
    assert "partições diferentes" in tabela


def test_nome_com_barra_vertical_nao_quebra_a_tabela() -> None:
    tabela = comparar([_relatorio("a|b"), _relatorio("c")])
    cabecalho = next(linha for linha in tabela.splitlines() if linha.startswith("| Métrica"))
    assert cabecalho == "| Métrica | a\\|b | c |"


def _com_ids(nome: str, ids: list[str]) -> dict[str, Any]:
    r = _relatorio(nome)
    r["execucao"]["ids_itens"] = ids
    return r


def _nota_itens(tabela: str) -> str:
    return next(x for x in tabela.splitlines() if "Itens avaliados" in x or "itens diferentes" in x)


def test_mesmos_itens() -> None:
    ids = ["0a1b2c3d4e5f", "111111111111"]
    tabela = comparar([_com_ids("a", ids), _com_ids("b", list(reversed(ids)))])
    assert _nota_itens(tabela) == "Itens avaliados: mesmos itens em todas as rodadas."
    assert "Atenção" not in tabela


def test_itens_diferentes_dizem_quantos_so_em_cada() -> None:
    a = _com_ids("a", ["0a1b2c3d4e5f", "111111111111"])
    b = _com_ids("b", ["111111111111", "222222222222", "333333333333"])
    c = _com_ids("c", ["0a1b2c3d4e5f", "111111111111"])
    tabela = comparar([a, b, c])
    nota = _nota_itens(tabela)
    assert nota == "> Atenção: itens diferentes: 1 só em a, 2 só em b; não compare os números."
    # Counts only, never the ids.
    assert "222222222222" not in tabela


def test_relatorio_sem_ids_mostra_traco() -> None:
    """A report from before `ids_itens`: the populations can't be compared, and no warning."""
    tabela = comparar([_relatorio("antigo"), _com_ids("novo", ["0a1b2c3d4e5f"])])
    assert _nota_itens(tabela) == "Itens avaliados: —."
    assert "Atenção" not in tabela


def test_carregar_le_os_json(tmp_path: Path) -> None:
    caminho = tmp_path / "relatorio.json"
    caminho.write_text(json.dumps(_relatorio("x")), encoding="utf-8")
    assert carregar([caminho])[0]["execucao"]["nome"] == "x"
