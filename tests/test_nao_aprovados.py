"""Por que cada documento não foi aprovado: bloqueios lidos do rastro, sem novas chamadas.

Roda o avaliador com os fakes sobre o gabarito sintético, com três casos montados nas
gravações (para não depender dos comportamentos sorteados pelo gerador):
- REVISAO por crítico AUSENTE (o VLM não viu o campo);
- REVISAO por ancoragem PARCIAL `sem_rotulo` (o OCR não tem o rótulo do campo);
- 422 CAMPO_CRITICO_ILEGIVEL.
Só dados sintéticos.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from app.api.contrato import StatusLeitura, Subtipo
from app.config import Settings
from app.core.ancoragem import chave
from app.core.decisao import CampoPreparado
from app.core.releitura import Disparo, ResultadoReleitura
from app.providers.fake import gravacoes
from app.providers.fake.gravacoes import CampoGravado, Gravacao
from app.schemas.campos import definicao, nomes_criticos
from avaliacao import nao_aprovados, portao, relatorio, relatorio_nao_aprovados, sintetico
from avaliacao.executor import ConfigAvaliacao, avaliar
from avaliacao.gabarito import ItemGabarito, ler_manifesto


@dataclass(frozen=True)
class Casos:
    ausente: tuple[str, str]  # (id, campo crítico lido como AUSENTE)
    sem_rotulo: tuple[str, str]  # (id, campo crítico sem rótulo no OCR)
    ilegivel: tuple[str, str]  # (id, campo crítico ILEGIVEL)


def _id(item: ItemGabarito) -> str:
    return item.sha256[:12]


def _lido_exato(item: ItemGabarito, gravacao: Gravacao | None) -> bool:
    """Todos os críticos lidos LEGIVEL, iguais ao gabarito e presentes no OCR, sem releitura
    gravada: o documento só deixa de ser aprovado pelo que o teste mudar (ou pelas regras)."""
    if gravacao is None or gravacao.leitura_visual is None or gravacao.leitura_texto is None:
        return False
    if gravacao.releituras:
        return False
    ocr = {p.texto for p in gravacao.leitura_texto.palavras}
    criticos = [n for n in nomes_criticos(item.subtipo) if n in item.campos]
    for nome in criticos:
        esperado = item.campos[nome]
        lido = gravacao.leitura_visual.campos.get(nome)
        if not esperado.tem_valor or lido is None or lido.status is not StatusLeitura.LEGIVEL:
            return False
        if lido.texto_literal != esperado.valor or not set(lido.texto_literal.split()) <= ocr:
            return False
    return bool(criticos)


def _montar_casos(gabarito: Path) -> Casos:
    pasta = gabarito / "gravacoes"
    candidatos = [
        (item, gravacao)
        for item in ler_manifesto(gabarito / "manifesto.jsonl")
        if item.particao == "ajuste" and item.variante_de is None
        for gravacao in [gravacoes.carregar(pasta, item.sha256)]
        if _lido_exato(item, gravacao)
    ]

    def criticos(item: ItemGabarito) -> list[str]:
        return [n for n in nomes_criticos(item.subtipo) if n in item.campos]

    # 1. Crítico AUSENTE com outro crítico lido: REVISAO (CRITICO_AUSENTE=REVISAO).
    item_a, grav_a = next((i, g) for i, g in candidatos if len(criticos(i)) >= 2)
    campo_a = criticos(item_a)[0]
    assert grav_a is not None and grav_a.leitura_visual is not None
    lv = grav_a.leitura_visual
    campos = {**lv.campos, campo_a: CampoGravado(status=StatusLeitura.AUSENTE)}
    gravacoes.salvar(
        pasta,
        item_a.sha256,
        grav_a.model_copy(update={"leitura_visual": lv.model_copy(update={"campos": campos})}),
    )

    # 2. O OCR perde as palavras do rótulo do CPF: o valor casa exato, mas sem rótulo.
    item_b, grav_b = next((i, g) for i, g in candidatos if i is not item_a and "cpf" in criticos(i))
    assert grav_b is not None and grav_b.leitura_texto is not None
    assert grav_b.leitura_visual is not None
    defn = definicao(item_b.subtipo, "cpf")
    assert defn is not None
    visto = grav_b.leitura_visual.campos["cpf"].rotulo_visto
    tokens = {chave(t) for r in (*defn.rotulos, visto) for t in r.split()} - {""}
    lt = grav_b.leitura_texto
    palavras = [p for p in lt.palavras if chave(p.texto) not in tokens]
    assert len(palavras) < len(lt.palavras)
    gravacoes.salvar(
        pasta,
        item_b.sha256,
        grav_b.model_copy(update={"leitura_texto": lt.model_copy(update={"palavras": palavras})}),
    )

    # 3. Crítico ILEGIVEL: 422 CAMPO_CRITICO_ILEGIVEL com o nome do campo.
    item_c, grav_c = next((i, g) for i, g in candidatos if i not in (item_a, item_b))
    campo_c = criticos(item_c)[-1]
    assert grav_c is not None and grav_c.leitura_visual is not None
    lv = grav_c.leitura_visual
    campos = {**lv.campos, campo_c: CampoGravado(status=StatusLeitura.ILEGIVEL)}
    gravacoes.salvar(
        pasta,
        item_c.sha256,
        grav_c.model_copy(update={"leitura_visual": lv.model_copy(update={"campos": campos})}),
    )
    return Casos((_id(item_a), campo_a), (_id(item_b), "cpf"), (_id(item_c), campo_c))


@pytest.fixture(scope="module")
def gabarito(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Casos]:
    destino = tmp_path_factory.mktemp("gabarito-nao-aprovados")
    sintetico.gerar(destino, quantidade=24, semente=3)
    return destino, _montar_casos(destino)


@pytest.fixture(scope="module")
def rodada(
    gabarito: tuple[Path, Casos], tmp_path_factory: pytest.TempPathFactory
) -> tuple[dict[str, Any], str]:
    pasta_gabarito, _ = gabarito
    config = ConfigAvaliacao.model_validate(
        {
            "nome": "nao-aprovados",
            "gabarito": pasta_gabarito / "manifesto.jsonl",
            "saida": tmp_path_factory.mktemp("saida-nao-aprovados"),
            "settings": {
                "leitor_visual_provider": "fake",
                "leitor_texto_provider": "fake",
                "localizador_provider": "fake",
                "fake_gravacoes_dir": str(pasta_gabarito / "gravacoes"),
            },
            "campo_apagado": {"ativo": False},
        }
    )
    rel, pasta = asyncio.run(
        avaliar(config, "ajuste", settings=Settings(_env_file=None, **config.settings))
    )
    # Ida e volta pelo JSON, como o portão lê.
    return json.loads(json.dumps(rel, default=str)), (pasta / "relatorio.md").read_text("utf-8")


def _doc(m: dict[str, Any], id_: str) -> dict[str, Any]:
    return next(d for d in m["nao_aprovados"] if d["id"] == id_)


def _campo(doc: dict[str, Any], nome: str) -> dict[str, Any]:
    return next(c for c in doc["campos"] if c["campo"] == nome)


def _secao(texto: str, titulo: str = "## Por que não aprovou") -> str:
    """Do título até a próxima seção de nível 2 (ou o fim)."""
    resto = texto.split(titulo, 1)[1]
    return titulo + resto.split("\n## ", 1)[0]


def test_revisao_por_critico_ausente(
    rodada: tuple[dict[str, Any], str], gabarito: tuple[Path, Casos]
) -> None:
    m, _ = rodada
    id_, campo = gabarito[1].ausente
    doc = _doc(m["metricas"], id_)
    assert doc["desfecho"] == "REVISAO" and doc["motivos"] == []
    assert {"subtipo", "uf", "lado", "qualidade"} <= doc.keys()
    c = _campo(doc, campo)
    assert c["bloqueios"] == [
        "leitura_ausente",
        "sem_valor_normalizado",
        "ancoragem_nao_aplicavel",
        "validacao_nao_verificavel",
    ]
    assert c["leitura"] == "AUSENTE"
    assert (c["ancoragem"], c["ancoragem_detalhe"]) == ("NAO_APLICAVEL", "sem_leitura")
    assert c["validacao"] == "NAO_VERIFICAVEL"
    assert (c["releitura"], c["releitura_resultado"]) == ("NAO_DISPARADA", "sem_leitura")
    motivos = m["metricas"]["motivos_bloqueio"]["por_campo"][campo]
    assert motivos["documentos"] >= 1 and motivos["motivos"]["leitura_ausente"] >= 1


def test_revisao_por_ancoragem_sem_rotulo(
    rodada: tuple[dict[str, Any], str], gabarito: tuple[Path, Casos]
) -> None:
    m, _ = rodada
    id_, campo = gabarito[1].sem_rotulo
    doc = _doc(m["metricas"], id_)
    assert doc["desfecho"] == "REVISAO"
    c = _campo(doc, campo)
    assert "ancoragem_parcial" in c["bloqueios"]
    assert c["leitura"] == "LEGIVEL"
    assert (c["ancoragem"], c["ancoragem_detalhe"]) == ("PARCIAL", "sem_rotulo")
    assert c["ancoragem_efetiva"] == "PARCIAL"
    # A releitura rodou (o fake sem gravação devolve ILEGIVEL) e não houve concordância.
    assert c["releitura"] == "EXECUTADA"
    assert c["releitura_disparo"] == "ANCORAGEM_PARCIAL"
    assert c["releitura_resultado"] == "sem_concordancia"
    ad = m["metricas"]["ancoragem_detalhe"]
    assert ad["total"]["sem_rotulo"] >= 1 and ad["por_campo"][campo]["sem_rotulo"] >= 1


def test_recusa_com_motivo_e_campo(
    rodada: tuple[dict[str, Any], str], gabarito: tuple[Path, Casos]
) -> None:
    m, _ = rodada
    id_, campo = gabarito[1].ilegivel
    doc = _doc(m["metricas"], id_)
    assert doc["desfecho"] == "RECUSADO"
    assert {"codigo": "CAMPO_CRITICO_ILEGIVEL", "campo": campo} in doc["motivos"]
    assert doc["campos"] == []


def test_agregados_batem_com_as_metricas(rodada: tuple[dict[str, Any], str]) -> None:
    m = rodada[0]["metricas"]
    g = m["geral"]
    desfechos = g["desfechos"]
    docs = m["nao_aprovados"]
    assert len(docs) == g["documentos"] - desfechos.get("APROVADO", 0)
    assert sum(d["desfecho"] == "REVISAO" for d in docs) == desfechos["REVISAO"]
    assert m["motivos_bloqueio"]["documentos_em_revisao"] == desfechos["REVISAO"]
    # Todo documento em revisão tem pelo menos um crítico com bloqueio.
    assert all(d["campos"] for d in docs if d["desfecho"] == "REVISAO")
    # REVISAO antes dos 422, e por id dentro de cada desfecho.
    ordem = [(d["desfecho"] != "REVISAO", d["id"]) for d in docs]
    assert ordem == sorted(ordem)
    # O detalhe da ancoragem cobre os mesmos campos da taxa de ancoragem dos críticos.
    ad = m["ancoragem_detalhe"]
    assert sum(ad["total"].values()) == ad["campos_criticos_lidos"] > 0
    ancorados = sum(n for k, n in ad["total"].items() if k == "exato" or k.startswith("deduzido"))
    assert ancorados / ad["campos_criticos_lidos"] == pytest.approx(
        g["segundo_leitor"]["taxa_ancoragem_criticos"]
    )
    for grupo in ("por_subtipo", "por_campo"):
        assert sum(sum(c.values()) for c in ad[grupo].values()) == ad["campos_criticos_lidos"]


def test_secao_no_fim_do_relatorio(
    rodada: tuple[dict[str, Any], str], gabarito: tuple[Path, Casos]
) -> None:
    rel, texto = rodada
    casos = gabarito[1]
    assert texto.rindex("\n## ") == texto.index("\n## Por que não aprovou")
    secao = _secao(texto)
    for titulo in (
        "### Motivos de bloqueio por campo crítico",
        "### Detalhe da ancoragem dos críticos lidos",
        "### Documentos não aprovados",
        "### Campos críticos que bloquearam a aprovação",
    ):
        assert titulo in secao
    linhas = secao.splitlines()

    def linha(*partes: str) -> str:
        return next(x for x in linhas if all(p in x for p in partes))

    id_a, campo_a = casos.ausente
    assert campo_a in linha(f"| {id_a} |", "| REVISAO |")
    detalhe_a = linha(f"| {id_a} | {campo_a} |")
    assert "leitura_ausente" in detalhe_a and "NAO_DISPARADA · sem_leitura" in detalhe_a
    id_b, campo_b = casos.sem_rotulo
    detalhe_b = linha(f"| {id_b} | {campo_b} |")
    assert "PARCIAL · sem_rotulo" in detalhe_b
    assert "EXECUTADA · ANCORAGEM_PARCIAL · sem_concordancia" in detalhe_b
    id_c, campo_c = casos.ilegivel
    assert f"CAMPO_CRITICO_ILEGIVEL ({campo_c})" in linha(f"| {id_c} |", "| RECUSADO |")
    # Coluna própria para cada detalhe de ancoragem visto.
    assert "| sem_rotulo |" in linha("| Grupo | Valor | Lidos |")
    # O mesmo relatório, como holdout, avisa que nada se calibra com ele.
    holdout = {**rel, "execucao": {**rel["execucao"], "particao": "holdout"}}
    assert "não servem para calibrar" in _secao(relatorio.markdown(holdout))
    assert "não servem para calibrar" not in secao


def test_relatorio_antigo_sem_a_secao(rodada: tuple[dict[str, Any], str]) -> None:
    rel = rodada[0]
    metricas = {k: v for k, v in rel["metricas"].items() if k != "motivos_bloqueio"}
    assert "Por que não aprovou" not in relatorio.markdown({**rel, "metricas": metricas})


def test_secao_no_rascunho_do_portao(
    rodada: tuple[dict[str, Any], str], gabarito: tuple[Path, Casos]
) -> None:
    rel = rodada[0]
    texto, avisos = portao.gerar(rel, rel)
    assert not [a for a in avisos if "Por que não aprovou" in a]
    casos = texto.index("## Erros escapados e alucinações: casos")
    secao = texto.index("## Por que não aprovou")
    assert casos < secao < texto.index("## Efeito das opções em aberto")
    bloco = _secao(texto)
    assert "### Ajuste · nao-aprovados" in bloco and "### Holdout · nao-aprovados" in bloco
    assert bloco.count("#### Documentos não aprovados") == 2
    assert bloco.count("não servem para calibrar") == 1  # só no holdout
    id_c, campo_c = gabarito[1].ilegivel
    assert f"CAMPO_CRITICO_ILEGIVEL ({campo_c})" in bloco and id_c in bloco


def test_nenhum_valor_aparece(
    rodada: tuple[dict[str, Any], str], gabarito: tuple[Path, Casos]
) -> None:
    """Nem o valor do gabarito nem o lido (VLM ou releitura) aparecem no texto gerado: a
    seção do relatório, a do portão e as chaves novas do JSON."""
    rel, texto = rodada
    pasta = gabarito[0]
    valores: set[str] = set()
    for item in ler_manifesto(pasta / "manifesto.jsonl"):
        valores |= {v.valor for v in item.campos.values() if v.valor}
        gravacao = gravacoes.carregar(pasta / "gravacoes", item.sha256)
        if gravacao is None:
            continue
        if gravacao.leitura_visual is not None:
            valores |= {c.texto_literal for c in gravacao.leitura_visual.campos.values()}
        valores |= {r.texto_literal for r in gravacao.releituras.values()}
    valores.discard("")
    assert valores
    m = rel["metricas"]
    gerados = [
        _secao(texto),
        _secao(portao.gerar(rel)[0]),
        json.dumps({k: m[k] for k in relatorio_nao_aprovados.CHAVES}, ensure_ascii=False),
    ]
    for gerado in gerados:
        digitos_gerado = re.sub(r"\D", "", gerado)
        for valor in valores:
            if len(valor) >= 5:
                assert valor not in gerado
            digitos = re.sub(r"\D", "", valor)
            if len(digitos) >= 8:
                assert digitos not in digitos_gerado
        assert ".png" not in gerado and "sint_" not in gerado


def test_estado_da_releitura() -> None:
    defn = definicao(Subtipo.CNH, "cpf")
    assert defn is not None
    lido = CampoPreparado(defn, StatusLeitura.LEGIVEL, "x", "x")
    ausente = CampoPreparado(defn, StatusLeitura.AUSENTE, None, None)
    assert nao_aprovados._releitura(None, lido) == ("NAO_DISPARADA", None, "sem_disparo", ())
    assert nao_aprovados._releitura(None, ausente) == ("NAO_DISPARADA", None, "sem_leitura", ())
    pulada = ResultadoReleitura(
        "cpf", executada=False, disparo=Disparo.NAO_ANCORADO, motivo_nao_executada="sem_caixa"
    )
    assert nao_aprovados._releitura(pulada, lido) == (
        "NAO_EXECUTADA",
        "NAO_ANCORADO",
        "sem_caixa",
        (),
    )
    votada = ResultadoReleitura(
        "cpf",
        executada=True,
        disparo=Disparo.DIGITO_VERIFICADOR,
        concordancia="2_DE_3",
        leituras_concordantes=("ocr", "releitura"),
    )
    assert nao_aprovados._releitura(votada, lido) == (
        "EXECUTADA",
        "DIGITO_VERIFICADOR",
        "2_DE_3",
        ("ocr", "releitura"),
    )
