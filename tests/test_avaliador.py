"""Avaliador ponta a ponta com os fakes, gabarito, partição, estratificação e campo apagado."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
from datetime import date
from pathlib import Path

import pytest

from app.api.contrato import UF, StatusLeitura, Subtipo
from app.config import Settings
from app.core.pipeline import ResultadoPipeline
from app.providers.fake import gravacoes
from app.providers.fake.gravacoes import CampoGravado, PalavraGravada
from app.providers.interfaces import Caixa
from avaliacao import campo_apagado, estratificacao, executor, metricas, sintetico
from avaliacao.cli import main_avaliar, main_gabarito
from avaliacao.executor import ConfigAvaliacao, ModoNaoImplementado, avaliar
from avaliacao.gabarito import ItemGabarito, escrever_manifesto, ler_manifesto
from avaliacao.importador import importar_csv
from avaliacao.particao import atribuir_particoes


@pytest.fixture(scope="module")
def gabarito(tmp_path_factory) -> Path:
    destino = tmp_path_factory.mktemp("gabarito")
    sintetico.gerar(destino, quantidade=24, semente=3)
    return destino


def _config(gabarito: Path, saida: Path, **extra) -> ConfigAvaliacao:
    dados = {
        "nome": "teste",
        "gabarito": gabarito / "manifesto.jsonl",
        "saida": saida,
        "settings": {
            "leitor_visual_provider": "fake",
            "leitor_texto_provider": "fake",
            "localizador_provider": "fake",
            "fake_gravacoes_dir": str(gabarito / "gravacoes"),
        },
    }
    dados.update(extra)
    return ConfigAvaliacao.model_validate(dados)


def _settings(config: ConfigAvaliacao) -> Settings:
    return Settings(_env_file=None, **config.settings)


def test_avaliador_ponta_a_ponta(gabarito: Path, tmp_path: Path) -> None:
    config = _config(gabarito, tmp_path)
    relatorio, pasta = asyncio.run(avaliar(config, "ajuste", settings=_settings(config)))

    assert (pasta / "relatorio.md").is_file()
    assert json.loads((pasta / "relatorio.json").read_text())["metricas"]
    itens = [i for i in ler_manifesto(gabarito / "manifesto.jsonl") if i.particao == "ajuste"]
    execucao, m = relatorio["execucao"], relatorio["metricas"]
    assert execucao["itens"] == len(itens)
    assert execucao["variantes"] > 0
    assert execucao["stubs_ativos"] == []
    # REGRAS_DATA_PROCESSAMENTO unset: the rules use today in REGRAS_FUSO, recorded as such.
    assert execucao["regras_data_fixada"] is False
    assert date.fromisoformat(execucao["regras_data_processamento"])

    geral = m["geral"]
    assert geral["documentos"] == len(itens)
    # Com as regras da Fase 3 a esteira aprova, e nenhum erro escapa no sintético.
    assert geral["desfechos"].get("APROVADO", 0) > 0
    assert geral["criticos_aprovados"] > 0
    assert geral["erros_escapados"] == 0
    assert m["metas"]["alucinacao_criticos_aprovados"]["atingida"] is True
    # Custo do fake: 3420 tokens de entrada e 600 de saída no gpt-6.1-terra; a releitura
    # (900/40 no gpt-6.1-sol) soma só nos documentos relidos.
    leitura = (3420 * 1 + 600 * 5) / 1e6 * 5.40
    releitura = (900 * 2 + 40 * 10) / 1e6 * 5.40
    relidos = m["escalada"]["documentos_com_releitura"]
    assert relidos >= 1
    assert m["escalada"]["custo_total_brl"] == pytest.approx(relidos * releitura)
    # O resto é um número inteiro de leituras (inclui as recusadas depois da leitura).
    leituras = (geral["custo_brl"]["total"] - relidos * releitura) / leitura
    assert leituras == pytest.approx(round(leituras)) and round(leituras) <= len(itens)
    assert m["metas"]["custo_medio_brl"]["atingida"] is True
    for dimensao in ("subtipo", "uf", "qualidade", "campo"):
        assert m["por"][dimensao]
    assert "total" in geral["latencia_ms"] and "leituras" in geral["latencia_ms"]

    # Alucinações gravadas no gabarito sintético aparecem no relatório.
    origens = [i.origem for i in itens]
    if "sintetico:alucina_ausente" in origens:
        assert geral["alucinacoes"] >= 1
    # The synthetic ground truth records a correct reader for every variant, so each erased
    # field is read and none hallucinates. Blurred, the critical field is ILEGIVEL (422 after
    # the read); filled, it is AUSENTE: review, or 422 LADO_SEM_DADOS when it was the only
    # critical field on the side. No variant is approved.
    ca = m["campo_apagado"]
    assert ca["variantes"] == ca["campos_apagados"] == execucao["variantes"]
    assert set(ca["desfechos"]) == {"REVISAO", "RECUSADO"}
    assert ca["alucinacoes"] == 0
    # Measured, not just zero: every erased field reached the VLM read.
    assert ca["lidas"] == ca["campos_apagados"]
    assert ca["motivos_nao_lidas"] == {}
    assert ca["taxa_alucinacao"] == 0.0
    texto = (pasta / "relatorio.md").read_text(encoding="utf-8")
    assert f"lidas {ca['lidas']} de {ca['campos_apagados']}" in texto
    assert "não medido" not in texto


def test_execucao_registra_os_itens_e_a_data_das_regras(gabarito: Path, tmp_path: Path) -> None:
    """The run records which originals it evaluated (short sha256 ids, sorted) and the rules
    date it used, so portão and comparar can tell two populations apart. Ids only: no file
    name and no field value (invariant 10)."""
    config = _config(gabarito, tmp_path)
    config.settings["regras_data_processamento"] = "2026-03-04"
    relatorio, pasta = asyncio.run(avaliar(config, "ajuste", settings=_settings(config)))

    originais = [
        i
        for i in ler_manifesto(gabarito / "manifesto.jsonl")
        if i.particao == "ajuste" and i.variante_de is None
    ]
    execucao = relatorio["execucao"]
    ids = execucao["ids_itens"]
    # The erased-field variants derive from the originals and are left out.
    assert execucao["variantes"] > 0
    assert len(ids) == len(originais) == execucao["itens"]
    assert ids == sorted(i.sha256[:12] for i in originais)
    assert all(re.fullmatch(r"[0-9a-f]{12}", i) for i in ids)
    assert execucao["regras_data_processamento"] == "2026-03-04"
    assert execucao["regras_data_fixada"] is True
    assert json.loads((pasta / "relatorio.json").read_text())["execucao"]["ids_itens"] == ids

    texto = json.dumps(execucao, ensure_ascii=False)
    for item in originais:
        assert Path(item.arquivo).name not in texto and Path(item.arquivo).stem not in texto
    valores = [v.valor for item in originais for v in item.campos.values() if v.valor]
    assert valores
    digitos_ids = "".join(re.sub(r"\D", "", i) for i in ids)
    for valor in valores:
        if len(valor) >= 5:
            assert valor not in texto
        digitos = re.sub(r"\D", "", valor)
        if len(digitos) >= 8:
            assert digitos not in digitos_ids


def test_campo_apagado_sem_leitura_nao_e_medido(gabarito: Path, tmp_path: Path) -> None:
    """Variants the fakes have no recording for are refused with NENHUM_DOCUMENTO before the
    erased field is read: the test did not measure anything, and the report says so."""
    # A copy, so the shared ground truth keeps its recordings.
    gabarito = Path(shutil.copytree(gabarito, tmp_path / "copia"))
    originais = {i.sha256 for i in ler_manifesto(gabarito / "manifesto.jsonl")}
    for arquivo in (gabarito / "gravacoes").glob("*.json"):
        if arquivo.stem not in originais:
            arquivo.unlink()
    config = _config(gabarito, tmp_path / "saida")
    config.campo_apagado.metodos = ["borrar"]

    relatorio, pasta = asyncio.run(avaliar(config, "ajuste", settings=_settings(config)))

    ca = relatorio["metricas"]["campo_apagado"]
    n = ca["campos_apagados"]
    assert n == ca["variantes"] == relatorio["execucao"]["variantes"] > 0
    assert ca["lidas"] == 0
    assert ca["alucinacoes"] == 0
    assert ca["taxa_alucinacao"] is None  # not 0.0: nothing was read
    assert ca["motivos_nao_lidas"] == {"NENHUM_DOCUMENTO": n}
    texto = (pasta / "relatorio.md").read_text(encoding="utf-8")
    linha = next(x for x in texto.splitlines() if x.startswith("- Alucinações no campo apagado"))
    assert "não medido" in linha and f"lidas 0 de {n}" in linha
    assert f"NENHUM_DOCUMENTO: {n}" in linha
    assert "0.00%" not in linha
    # The measurement-mode table, the figure the Phase 1 baseline reads, says so too.
    assert "| Alucinações no campo apagado | não medido |" in texto
    assert "| Alucinações no campo apagado | 0 |" not in texto


def test_avaliador_detecta_alucinacao_no_campo_apagado(gabarito: Path, tmp_path: Path) -> None:
    gabarito = Path(shutil.copytree(gabarito, tmp_path / "copia"))  # não suja o gabarito comum
    config = _config(gabarito, tmp_path)
    itens = [
        i
        for i in ler_manifesto(gabarito / "manifesto.jsonl")
        if i.particao == "ajuste" and i.origem == "sintetico:exato"
    ][:2]
    assert itens
    # Gera as mesmas variantes que o avaliador vai gerar e grava, para elas, um fake que
    # "lê" o valor original no campo apagado: isso tem de contar como alucinação.
    previa = asyncio.run(
        campo_apagado.gerar_variantes(itens, gabarito, tmp_path / "previa", ["borrar"])
    )
    for variante in previa.itens:
        original = next(i for i in itens if i.arquivo == variante.variante_de)
        gravacao = gravacoes.carregar(gabarito / "gravacoes", original.sha256)
        assert gravacao and gravacao.leitura_texto and variante.campo_apagado
        inventado = CampoGravado(
            status=StatusLeitura.LEGIVEL,
            texto_literal=original.campos[variante.campo_apagado].valor or "",
        )
        # The variant's OCR does not see what was erased (decision 114); the VLM, and its
        # re-read, still "read" the original value.
        da_variante = campo_apagado.gravacao_da_variante(
            gravacao, previa.apagamentos[variante.arquivo], inventado
        )
        assert da_variante.leitura_texto is not None
        assert len(da_variante.leitura_texto.palavras) < len(gravacao.leitura_texto.palavras)
        gravacoes.salvar(gabarito / "gravacoes", variante.sha256, da_variante)
    # Two other variants lose their recording: refused with NENHUM_DOCUMENTO before the
    # read, they stay out of the rate's denominator.
    todas = asyncio.run(
        campo_apagado.gerar_variantes(
            [i for i in ler_manifesto(gabarito / "manifesto.jsonl") if i.particao == "ajuste"],
            gabarito,
            tmp_path / "todas",
            ["borrar"],
        )
    )
    sem_leitura = [v for v in todas.itens if v.variante_de not in {i.arquivo for i in itens}]
    k = 2
    assert len(sem_leitura) >= k
    for variante in sem_leitura[:k]:
        gravacoes.caminho(gabarito / "gravacoes", variante.sha256).unlink()

    config.campo_apagado.metodos = ["borrar"]
    relatorio, pasta = asyncio.run(avaliar(config, "ajuste", settings=_settings(config)))
    ca = relatorio["metricas"]["campo_apagado"]
    # Only the variants recorded above hallucinate; the rate is over the fields read.
    assert ca["alucinacoes"] == len(previa.itens) > 0
    assert ca["lidas"] == ca["campos_apagados"] - k
    assert ca["motivos_nao_lidas"] == {"NENHUM_DOCUMENTO": k}
    assert ca["taxa_alucinacao"] == pytest.approx(ca["alucinacoes"] / ca["lidas"])
    assert ca["taxa_alucinacao"] != pytest.approx(ca["alucinacoes"] / ca["campos_apagados"])
    texto = (pasta / "relatorio.md").read_text(encoding="utf-8")
    linha = next(x for x in texto.splitlines() if x.startswith("- Alucinações no campo apagado"))
    assert f"lidas {ca['lidas']} de {ca['campos_apagados']}" in linha
    assert f"não lidas: NENHUM_DOCUMENTO: {k}" in linha
    # O OCR não ancora o campo apagado: a alucinação do VLM nunca chega a APROVADO.
    assert ca["alucinacoes_em_aprovados"] == 0


def _sem_tempos(valor: object) -> object:
    """The report without measured times, which change from one run to the next."""
    if isinstance(valor, dict):
        return {
            k: _sem_tempos(v)
            for k, v in valor.items()
            if k not in {"latencia_ms", "tempos_ms", "duracao_s"}
        }
    if isinstance(valor, list):
        return [_sem_tempos(v) for v in valor]
    return valor


# Report sections that count the erased-field variants on purpose.
_COM_VARIANTES = {"campo_apagado", "alucinacoes"}


def _dos_originais(m: dict) -> object:
    """The report without what counts the variants on purpose: the erased-field section, the
    list of hallucinations and the totals "including the erased field", and the measurement
    mode's hallucination in approved critical fields, whose denominator counts every critical
    field read. Everything else, the gate's `esteira` figures included, must be the same."""
    geral = {k: v for k, v in m["geral"].items() if k != "alucinacoes_incluindo_campo_apagado"}
    confianca = {
        k: {kk: vv for kk, vv in v.items() if kk != "alucinacao_criticos_aprovados"}
        if k == "medicao"
        else v
        for k, v in m["confianca"].items()
    }
    fora = _COM_VARIANTES | {"geral", "confianca"}
    resto = {k: v for k, v in m.items() if k not in fora}
    return _sem_tempos({"geral": geral, "confianca": confianca, **resto})


def test_avaliador_le_o_campo_apagado_das_variantes_do_sintetico(
    gabarito: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vistos: list[metricas.Registros] = []
    registrar = metricas.registrar

    def espiar(
        registros: metricas.Registros, item: ItemGabarito, resultado: ResultadoPipeline
    ) -> None:
        registrar(registros, item, resultado)
        if not vistos:
            vistos.append(registros)

    monkeypatch.setattr(metricas, "registrar", espiar)
    config = _config(gabarito, tmp_path / "com")
    relatorio, _ = asyncio.run(avaliar(config, "ajuste", settings=_settings(config)))
    monkeypatch.undo()
    [registros] = vistos

    variantes = [d for d in registros.documentos if d.variante]
    assert len(variantes) == relatorio["execucao"]["variantes"] > 0
    # Every variant reaches the read: none is refused for want of a document.
    assert [d.id for d in variantes if "NENHUM_DOCUMENTO" in d.motivos] == []
    # Every erased field is read by the VLM, as a correct reader reads it.
    apagados = [c for c in registros.campos if c.campo_apagado]
    assert len(apagados) == len(variantes)
    assert {c.esperado_status for c in apagados} == {"ILEGIVEL", "AUSENTE"}
    assert [c.id for c in apagados if c.status_vlm != c.esperado_status] == []
    ca = relatorio["metricas"]["campo_apagado"]
    assert ca["campos_apagados"] == len(apagados)
    assert ca["lidas"] == len(apagados) and ca["motivos_nao_lidas"] == {}
    assert ca["alucinacoes"] == 0 and ca["medicao_alucinacoes"] == 0
    assert ca["taxa_alucinacao"] == 0.0

    # The originals are measured exactly as in a run without the erased-field test.
    sem = _config(gabarito, tmp_path / "sem")
    sem.campo_apagado.ativo = False
    sem_variantes, _ = asyncio.run(avaliar(sem, "ajuste", settings=_settings(sem)))
    assert sem_variantes["execucao"]["variantes"] == 0
    assert _dos_originais(relatorio["metricas"]) == _dos_originais(sem_variantes["metricas"])


def test_gravacao_da_variante_tira_do_ocr_o_que_foi_apagado() -> None:
    def palavra(i: int, texto: str, caixa: tuple[int, int, int, int]) -> PalavraGravada:
        return PalavraGravada(id=i, texto=texto, caixa=caixa)

    original = gravacoes.Gravacao(
        leitura_visual=gravacoes.LeituraVisualGravada(
            subtipo=Subtipo.CPF_CARTAO,
            campos={
                "cpf": CampoGravado(
                    status=StatusLeitura.LEGIVEL, rotulo_visto="CPF", texto_literal="X1"
                ),
                "nome": CampoGravado(status=StatusLeitura.LEGIVEL, texto_literal="X2"),
            },
            tokens_entrada=10,
        ),
        leitura_texto=gravacoes.LeituraTextoGravada(
            palavras=[
                palavra(0, "CPF", (0, 0, 10, 10)),
                palavra(1, "dentro", (100, 100, 20, 10)),  # centre (110, 105)
                palavra(2, "borda", (90, 95, 20, 10)),  # centre (100, 100): on the corner
                palavra(3, "fora", (195, 100, 20, 10)),  # centre (205, 105): just outside
                palavra(4, "X2", (0, 300, 20, 10)),
            ],
            latencia_ms=5.0,
        ),
        caixas={"cpf": (100, 100, 100, 20)},
        releituras={
            "cpf": gravacoes.ReleituraGravada(
                status=StatusLeitura.LEGIVEL,
                texto_literal="X1",
                modelo="escalada",
                tokens_entrada=7,
            )
        },
    )
    assert original.leitura_visual is not None and original.leitura_texto is not None
    caixa = Caixa(100, 100, 100, 20)

    borrada = campo_apagado.gravacao_da_variante(
        original, campo_apagado.Apagamento("cpf", "borrar", caixa)
    )
    assert borrada.leitura_texto is not None and borrada.leitura_visual is not None
    assert [(p.id, p.texto) for p in borrada.leitura_texto.palavras] == [
        (0, "CPF"),
        (1, "fora"),
        (2, "X2"),
    ]
    assert borrada.leitura_texto.latencia_ms == 5.0
    ilegivel = CampoGravado(status=StatusLeitura.ILEGIVEL, rotulo_visto="CPF")
    assert borrada.leitura_visual.campos["cpf"] == ilegivel
    assert borrada.leitura_visual.campos["nome"] == original.leitura_visual.campos["nome"]
    assert borrada.leitura_visual.tokens_entrada == 10
    # The targeted re-read crops the same erased image: same read, same cost.
    assert borrada.releituras["cpf"] == gravacoes.ReleituraGravada(
        status=StatusLeitura.ILEGIVEL, rotulo_visto="CPF", modelo="escalada", tokens_entrada=7
    )
    assert borrada.caixas == original.caixas

    apagada = campo_apagado.gravacao_da_variante(
        original, campo_apagado.Apagamento("cpf", "apagar", caixa)
    )
    assert apagada.leitura_visual is not None
    assert apagada.leitura_visual.campos["cpf"] == CampoGravado(
        status=StatusLeitura.AUSENTE, rotulo_visto="CPF"
    )
    # Without a recorded re-read the erased field still gets one, with no cost.
    sem_releitura = original.model_copy(update={"releituras": {}})
    nome = campo_apagado.gravacao_da_variante(
        sem_releitura, campo_apagado.Apagamento("nome", "apagar", Caixa(0, 300, 20, 10))
    )
    assert nome.releituras == {"nome": gravacoes.ReleituraGravada(status=StatusLeitura.AUSENTE)}
    # The original recording is left as it was.
    assert original.leitura_visual.campos["cpf"].status is StatusLeitura.LEGIVEL
    assert len(original.leitura_texto.palavras) == 5


def test_variantes_sao_deterministicas_e_nao_tocam_originais(
    gabarito: Path, tmp_path: Path
) -> None:
    itens = ler_manifesto(gabarito / "manifesto.jsonl")[:4]
    antes = {i.arquivo: (gabarito / i.arquivo).read_bytes() for i in itens}
    a = asyncio.run(campo_apagado.gerar_variantes(itens, gabarito, tmp_path / "a"))
    b = asyncio.run(campo_apagado.gerar_variantes(itens, gabarito, tmp_path / "b"))
    assert [v.sha256 for v in a.itens] == [v.sha256 for v in b.itens]
    assert {i.arquivo: (gabarito / i.arquivo).read_bytes() for i in itens} == antes
    for variante in a.itens:
        assert variante.campo_apagado is not None
        assert variante.campos[variante.campo_apagado].status in {"ILEGIVEL", "AUSENTE"}
        assert variante.sha256 != next(i.sha256 for i in itens if i.arquivo == variante.variante_de)


def test_localizador_por_ocr_acha_o_valor_sem_caixa(gabarito: Path, tmp_path: Path) -> None:
    from app.providers.fake import FakeLeitorTexto

    itens = [
        i for i in ler_manifesto(gabarito / "manifesto.jsonl") if i.origem == "sintetico:exato"
    ][:2]
    sem_caixa = [
        i.model_copy(
            update={
                "campos": {k: v.model_copy(update={"caixa": None}) for k, v in i.campos.items()}
            }
        )
        for i in itens
    ]
    settings = Settings(_env_file=None, fake_gravacoes_dir=str(gabarito / "gravacoes"))
    localizador = campo_apagado.LocalizadorValorPorOCR(FakeLeitorTexto(settings))
    sem = asyncio.run(campo_apagado.gerar_variantes(sem_caixa, gabarito, tmp_path / "s"))
    com = asyncio.run(
        campo_apagado.gerar_variantes(sem_caixa, gabarito, tmp_path / "c", localizador=localizador)
    )
    assert sem.itens == [] and sem.pulados_sem_caixa >= len(itens)
    assert len(com.itens) == 2 * len(itens)


def test_batch_exige_provider_com_batch(gabarito: Path, tmp_path: Path) -> None:
    config = _config(gabarito, tmp_path, modo="batch")
    with pytest.raises(ModoNaoImplementado, match="Batch não disponível"):
        asyncio.run(avaliar(config, "ajuste", settings=_settings(config)))


def test_flex_cobra_metade(gabarito: Path, tmp_path: Path) -> None:
    padrao = _config(gabarito, tmp_path / "p")
    padrao.campo_apagado.ativo = False
    flex = _config(gabarito, tmp_path / "f", modo="flex")
    flex.campo_apagado.ativo = False
    r_padrao, _ = asyncio.run(avaliar(padrao, "ajuste", settings=_settings(padrao)))
    r_flex, _ = asyncio.run(avaliar(flex, "ajuste", settings=_settings(flex)))
    assert r_flex["metricas"]["geral"]["custo_brl"]["media"] == pytest.approx(
        r_padrao["metricas"]["geral"]["custo_brl"]["media"] / 2
    )
    assert r_flex["execucao"]["modo"] == "flex"


def test_modo_medicao_e_secoes_da_fase_1(gabarito: Path, tmp_path: Path) -> None:
    config = _config(gabarito, tmp_path)
    relatorio, pasta = asyncio.run(avaliar(config, "ajuste", settings=_settings(config)))
    m = relatorio["metricas"]
    itens = [i for i in ler_manifesto(gabarito / "manifesto.jsonl") if i.particao == "ajuste"]
    medicao = m["geral"]["medicao"]
    # A medição aprova todo LEGIVEL; a esteira, só o que passa nas três condições.
    assert 0 < m["geral"]["criticos_aprovados"] < medicao["criticos_aprovados"]
    # A medição usa a leitura do VLM principal: o dígito trocado escapa nela, mesmo que a
    # releitura o corrija depois.
    if any(i.origem == "sintetico:digito_trocado" for i in itens):
        assert medicao["erros_escapados"] >= 1
    assert m["geral"]["uf_correta"] == 1.0 and m["geral"]["lado_correto"] == 1.0
    assert set(m["captura"]) == {"COPIA_REPROGRAFICA", "PRINT_DE_TELA"}
    assert m["tokens"]["leitura_visual"]["entrada_media"] == 3420
    assert m["custo_plano"]["plano_brl"] == 0.04
    for caso in m["piores_casos"]:
        assert len(caso["id"]) == 12 and "arquivo" not in caso
    texto = (pasta / "relatorio.md").read_text(encoding="utf-8")
    for secao in (
        "Modo medição",
        "Classificação",
        "Sinalizações de captura",
        "Tokens por etapa",
        "Custo comparado ao plano",
        "Piores casos",
        "Por que não aprovou",
    ):
        assert secao in texto
    # Ids no lugar de nomes de arquivo.
    assert "sint_" not in texto


def test_desenhos_comparados(gabarito: Path, tmp_path: Path) -> None:
    from avaliacao.cli import main_comparar

    relatorios = []
    for desenho in ("unico", "duas_etapas"):
        config = _config(gabarito, tmp_path / desenho)
        config.nome = desenho
        config.settings["leitor_visual_desenho"] = desenho
        config.campo_apagado.ativo = False
        relatorio, pasta = asyncio.run(avaliar(config, "ajuste", settings=_settings(config)))
        relatorios.append(pasta / "relatorio.json")
        assert relatorio["metricas"]["geral"]["subtipo_correto"] == 1.0
    saida = tmp_path / "comparacao.md"
    assert main_comparar([*map(str, relatorios), "--saida", str(saida)]) == 0
    texto = saida.read_text(encoding="utf-8")
    assert "| Desenho | unico | duas_etapas" in texto
    assert "classificacao" in texto  # tokens da 1ª chamada do desenho em duas etapas


def test_cli_avaliar(gabarito: Path, tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text(
        f"""
nome = "cli"
gabarito = "{(gabarito / "manifesto.jsonl").as_posix()}"
saida = "{(tmp_path / "saida").as_posix()}"
[settings]
leitor_visual_provider = "fake"
leitor_texto_provider = "fake"
localizador_provider = "fake"
fake_gravacoes_dir = "{(gabarito / "gravacoes").as_posix()}"
[campo_apagado]
ativo = false
""",
        encoding="utf-8",
    )
    assert main_avaliar(["--config", str(config), "--particao", "holdout"]) == 0
    [relatorio] = list((tmp_path / "saida").glob("cli-holdout-*/relatorio.md"))
    assert "Holdout." in relatorio.read_text(encoding="utf-8")
    assert (
        main_avaliar(["--config", str(config), "--particao", "ajuste", "--modo", "batch"]) == 2
    )  # fake não tem Batch


def test_manifesto_sem_particao_e_recusado(gabarito: Path, tmp_path: Path) -> None:
    itens = [
        i.model_copy(update={"particao": None}) for i in ler_manifesto(gabarito / "manifesto.jsonl")
    ]
    manifesto = gabarito / "sem_particao.jsonl"
    escrever_manifesto(manifesto, itens)
    config = _config(gabarito, tmp_path)
    config.gabarito = manifesto
    with pytest.raises(ValueError, match="sem partição"):
        asyncio.run(avaliar(config, "ajuste", settings=_settings(config)))


@pytest.mark.parametrize("modo", ["padrao", "batch"])
@pytest.mark.parametrize(
    ("defeito", "mensagem"),
    [
        ("linha_invalida", r"\.jsonl:\d+: "),
        ("sem_particao", "sem partição"),
        ("sha256", "sha256 diferente do manifesto"),
    ],
)
def test_manifesto_conferido_antes_de_montar_a_esteira(
    gabarito: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    modo: str,
    defeito: str,
    mensagem: str,
) -> None:
    """A bad manifest stops the run before anything is built: no Batch state folder, no
    OCR warm-up, no run folder."""

    def proibido(*_: object, **__: object) -> None:
        raise AssertionError("esteira montada antes de conferir o manifesto")

    monkeypatch.setattr(executor, "criar_esteira", proibido)
    monkeypatch.setattr(executor, "criar_dependencias_batch", proibido)
    itens = ler_manifesto(gabarito / "manifesto.jsonl")
    manifesto = gabarito / f"defeito-{defeito}-{modo}.jsonl"
    if defeito == "sem_particao":
        itens = [i.model_copy(update={"particao": None}) for i in itens]
    if defeito == "sha256":
        primeiro = next(n for n, i in enumerate(itens) if i.particao == "ajuste")
        itens[primeiro] = itens[primeiro].model_copy(update={"sha256": "0" * 64})
    escrever_manifesto(manifesto, itens)
    if defeito == "linha_invalida":
        with manifesto.open("a", encoding="utf-8") as arquivo:
            arquivo.write('{"arquivo": "x.png"}\n')
    config = _config(gabarito, tmp_path / "saida", modo=modo)
    config.gabarito = manifesto
    with pytest.raises(ValueError, match=mensagem):
        asyncio.run(avaliar(config, "ajuste", settings=_settings(config)))
    assert not (tmp_path / "saida").exists()


# --- Partição -----------------------------------------------------------------------------


def test_particao_deterministica_estratificada_e_estavel(gabarito: Path) -> None:
    itens = [
        i.model_copy(update={"particao": None}) for i in ler_manifesto(gabarito / "manifesto.jsonl")
    ]
    a = atribuir_particoes(itens)
    b = atribuir_particoes(list(reversed(itens)))
    por_arquivo = {i.arquivo: i.particao for i in b}
    assert all(por_arquivo[i.arquivo] == i.particao for i in a)
    holdout = sum(1 for i in a if i.particao == "holdout")
    assert holdout == int(len(itens) * 0.2 + 0.5)

    # Casos novos não movem os antigos.
    novos = [
        i.model_copy(update={"arquivo": f"novo_{n}.png", "sha256": f"{n:064x}", "particao": None})
        for n, i in enumerate(itens[:10])
    ]
    c = atribuir_particoes(a + novos)
    assert [i.particao for i in c[: len(a)]] == [i.particao for i in a]
    assert all(i.particao in {"ajuste", "holdout"} for i in c)


def test_particao_em_estrato_grande_segue_a_fracao() -> None:
    base = ler_manifesto_fake(50)
    resultado = atribuir_particoes(base)
    assert sum(1 for i in resultado if i.particao == "holdout") == 10


def ler_manifesto_fake(n: int) -> list[ItemGabarito]:
    return [
        ItemGabarito.model_validate(
            {
                "arquivo": f"x{k}.png",
                "sha256": f"{k:064x}",
                "tipo_documento": "CPF",
                "subtipo": "CPF_CARTAO",
                "uf": "SP",
                "lado": "FRENTE",
                "qualidade": "foto",
                "campos": {"cpf": {"status": "ILEGIVEL"}},
            }
        )
        for k in range(n)
    ]


# --- Estratificação, gabarito e importador ------------------------------------------------


def test_relatorio_de_estratificacao(gabarito: Path) -> None:
    itens = ler_manifesto(gabarito / "manifesto.jsonl")
    relatorio = estratificacao.gerar(itens, minimo=5)
    resumo = relatorio["resumo"]
    assert resumo["itens"] == len(itens)
    assert resumo["celulas_vazias"] > 0  # o sintético usa poucas UFs de propósito
    assert resumo["celulas_com_poucos"] > 0
    assert sum(c["total"] for c in relatorio["celulas"]) == len(itens)
    # O sintético tem todos os subtipos; sem os da CTPS física, o relatório aponta a falta.
    assert resumo["subtipos_sem_exemplo"] == []
    sem_ctps_fisica = [i for i in itens if i.subtipo is not Subtipo.CTPS_FISICA]
    faltando = estratificacao.gerar(sem_ctps_fisica, minimo=5)["resumo"]["subtipos_sem_exemplo"]
    assert faltando == ["CTPS_FISICA"]
    texto = estratificacao.markdown(relatorio)
    assert "## CPF_CARTAO" in texto and "| TO |" in texto
    # UF não identificada (documento federal) é contada numa linha própria, não some.
    cpf = next(i for i in itens if i.subtipo is Subtipo.CPF_CARTAO)
    sem_uf = [cpf.model_copy(update={"uf": UF.NAO_IDENTIFICADO}), *itens]
    rel = estratificacao.gerar(sem_uf, minimo=5)
    assert sum(c["total"] for c in rel["celulas"]) == len(sem_uf)
    assert "| NAO_IDENTIFICADO |" in estratificacao.markdown(rel)


def test_manifesto_rejeita_inconsistencias() -> None:
    base = {
        "arquivo": "a.png",
        "sha256": "0" * 64,
        "tipo_documento": "CPF",
        "subtipo": "CPF_CARTAO",
        "uf": "SP",
        "lado": "FRENTE",
        "qualidade": "foto",
        "campos": {},
    }
    with pytest.raises(ValueError, match="não pertence"):
        ItemGabarito.model_validate({**base, "subtipo": "CNH"})
    with pytest.raises(ValueError, match="fora do subtipo"):
        ItemGabarito.model_validate({**base, "campos": {"numero_rg": {"valor": "1"}}})
    with pytest.raises(ValueError, match="precisa de valor"):
        ItemGabarito.model_validate({**base, "campos": {"cpf": {"status": "LEGIVEL"}}})
    with pytest.raises(ValueError, match="não pode ter valor"):
        ItemGabarito.model_validate(
            {**base, "campos": {"cpf": {"status": "AUSENTE", "valor": "1"}}}
        )


def test_importador_csv_nao_altera_originais(tmp_path: Path) -> None:
    from tests.conftest import cpf_sintetico, imagem_png

    imagens = tmp_path / "imgs"
    imagens.mkdir()
    (imagens / "a.png").write_bytes(imagem_png(1))
    (imagens / "b.png").write_bytes(imagem_png(2))
    cpf = cpf_sintetico(5)
    csv = tmp_path / "gabarito.csv"
    conteudo_csv = (
        "arquivo;tipo_documento;subtipo;uf;lado;qualidade;campo:cpf;caixa:cpf;campo:nome\n"
        f"a.png;CPF;CPF_CARTAO;sp;frente;FOTO;{cpf};1,2,3,4;AUSENTE\n"
        "b.png;CPF;CNH;SP;FRENTE;foto;ILEGIVEL;;\n"
        "c.png;CPF;CPF_CARTAO;SP;FRENTE;foto;;;\n"
    )
    csv.write_text(conteudo_csv, encoding="utf-8")
    itens, problemas = importar_csv(csv, imagens)
    assert len(itens) == 1
    assert itens[0].campos["cpf"].valor == cpf and itens[0].campos["cpf"].caixa == (1, 2, 3, 4)
    assert itens[0].campos["nome"].status == "AUSENTE"
    assert len(problemas) == 2
    assert cpf not in " ".join(problemas)
    assert csv.read_text(encoding="utf-8") == conteudo_csv

    saida = tmp_path / "manifesto.jsonl"
    assert (
        main_gabarito(
            ["importar-csv", "--csv", str(csv), "--imagens", str(imagens), "--saida", str(saida)]
        )
        == 1
    )
    assert (
        main_gabarito(
            ["importar-csv", "--csv", str(csv), "--imagens", str(imagens), "--saida", str(csv)]
        )
        == 2
    )
    assert main_gabarito(["particionar", "--manifesto", str(saida)]) == 0
    assert all(i.particao for i in ler_manifesto(saida))


def test_cli_gabarito(tmp_path: Path) -> None:
    destino = tmp_path / "sint"
    assert main_gabarito(["sintetico", "--saida", str(destino), "--quantidade", "6"]) == 0
    manifesto = destino / "manifesto.jsonl"
    assert main_gabarito(["validar", "--manifesto", str(manifesto)]) == 0
    assert (
        main_gabarito(
            ["estratificar", "--manifesto", str(manifesto), "--saida", str(tmp_path / "e")]
        )
        == 0
    )
    assert (tmp_path / "e" / "estratificacao.md").is_file()
    assert (
        main_gabarito(
            ["apagar-campos", "--manifesto", str(manifesto), "--saida", str(tmp_path / "v")]
        )
        == 0
    )
    assert ler_manifesto(tmp_path / "v" / "manifesto.jsonl")
    # Arquivo adulterado é detectado.
    primeiro = ler_manifesto(manifesto)[0]
    (destino / primeiro.arquivo).write_bytes(b"adulterado")
    assert main_gabarito(["validar", "--manifesto", str(manifesto)]) == 1


def test_percentil() -> None:
    assert metricas.percentil([], 95) is None
    assert metricas.percentil([1, 2, 3, 4], 50) == 2
    assert metricas.percentil(list(range(1, 101)), 95) == 95


def test_metricas_do_segundo_leitor(gabarito: Path, tmp_path: Path) -> None:
    config = _config(gabarito, tmp_path, campo_apagado={"ativo": False})
    config.settings["localizador_provider"] = "ocr"
    relatorio, pasta = asyncio.run(avaliar(config, "ajuste", settings=_settings(config)))
    m = relatorio["metricas"]
    sl = m["geral"]["segundo_leitor"]
    itens = [i for i in ler_manifesto(gabarito / "manifesto.jsonl") if i.particao == "ajuste"]
    origens = {i.origem for i in itens}
    # O OCR sintético tem rótulos e valores: quase tudo ancora.
    assert sl["taxa_ancoragem"] is not None and sl["taxa_ancoragem"] > 0.8
    assert sl["ancorados_errados"] == 0  # o OCR nunca confirma o dígito trocado
    if "sintetico:digito_trocado" in origens or "sintetico:duvidoso" in origens:
        assert sl["releituras"] >= 1 and sl["corrigidos_pela_releitura"] >= 1
        assert sl["concordancias"].get("2_DE_3", 0) >= 1
        assert sl["taxa_ancoragem_efetiva"] >= sl["taxa_ancoragem"]
    # Com o segundo leitor (sem as regras), nenhum erro escapa no sintético.
    assert sl["criticos_aprovados"] > 0 and sl["erros_escapados"] == 0
    assert m["geral"]["medicao"]["erros_escapados"] >= sl["erros_escapados"]
    assert m["por"]["campo"]["cpf"]["segundo_leitor"]["campos_lidos_impressos"] > 0
    assert m["escalada"]["fracao_do_custo_total"] is not None
    texto = (pasta / "relatorio.md").read_text(encoding="utf-8")
    assert "Segundo leitor" in texto and "Ancoragem por campo" in texto
    assert "sint_" not in texto


def test_campo_apagado_com_caixas_do_ocr(gabarito: Path, tmp_path: Path) -> None:
    """Sem caixa no gabarito, o valor é localizado nas palavras do OCR."""
    from app.providers.fake import FakeLeitorTexto

    itens = [
        i.model_copy(
            update={
                "campos": {n: v.model_copy(update={"caixa": None}) for n, v in i.campos.items()}
            }
        )
        for i in ler_manifesto(gabarito / "manifesto.jsonl")[:6]
    ]
    leitor = FakeLeitorTexto(Settings(_env_file=None), gabarito / "gravacoes")
    sem = asyncio.run(campo_apagado.gerar_variantes(itens, gabarito, tmp_path / "sem", ["apagar"]))
    com = asyncio.run(
        campo_apagado.gerar_variantes(
            itens,
            gabarito,
            tmp_path / "com",
            ["apagar"],
            campo_apagado.LocalizadorValorPorOCR(leitor),
        )
    )
    assert not sem.itens and sem.pulados_sem_caixa > 0
    assert com.itens and com.pulados_sem_caixa < sem.pulados_sem_caixa


def test_custo_e_tokens_contam_a_chamada_cobrada_de_documento_que_falhou() -> None:
    """A document that failed after a billed, unusable response keeps that cost, and the
    call counts in its stage, marked as without a usable response."""
    from datetime import UTC, datetime

    from app.api.contrato import Lado, MotivoErro, TipoDocumento
    from app.core.erros import FalhaProviderIndisponivel
    from app.core.pipeline import Rastro, ResultadoPipeline
    from app.providers.interfaces import MetricasChamada

    item = ItemGabarito(
        arquivo="sintetico.png",
        sha256="0" * 64,
        tipo_documento=TipoDocumento.CPF,
        subtipo=Subtipo.CPF_CARTAO,
        uf=UF.SP,
        lado=Lado.FRENTE,
        qualidade="foto",
        campos={},
    )
    rastro = Rastro("id", TipoDocumento.CPF, None, datetime.now(UTC), "versao")
    cobrada = MetricasChamada(
        "openai", "gpt-6.1-terra", "leitura_visual", 3420, 900, 0.008, 0.043, sucesso=False
    )
    rastro.chamadas.append(cobrada)
    falha = FalhaProviderIndisponivel.de(MotivoErro.PROVIDER_INDISPONIVEL)
    registros = metricas.Registros()
    metricas.registrar(registros, item, ResultadoPipeline(rastro=rastro, falha=falha))

    (doc,) = registros.documentos
    assert doc.desfecho == "ERRO_PROVIDER" and doc.custo_brl == pytest.approx(0.043)
    etapa = metricas._tokens(registros.documentos)["leitura_visual"]
    assert etapa["chamadas"] == 1 and etapa["sem_resposta_utilizavel"] == 1
    assert etapa["saida_media"] == 900
