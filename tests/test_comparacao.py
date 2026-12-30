"""Side-by-side comparison of evaluator runs (`uv run comparar`)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from avaliacao.comparacao import carregar, comparar


def _relatorio(nome: str, particao: str = "ajuste") -> dict[str, Any]:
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


def test_carregar_le_os_json(tmp_path: Path) -> None:
    caminho = tmp_path / "relatorio.json"
    caminho.write_text(json.dumps(_relatorio("x")), encoding="utf-8")
    assert carregar([caminho])[0]["execucao"]["nome"] == "x"
