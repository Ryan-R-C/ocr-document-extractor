"""Invariant 10 across every evaluator output: no ground-truth value and no value returned
by the providers appears in what `avaliar`, `comparar`, `gabarito estratificar` and
`portao` write or print.

The scoped sweeps elsewhere cover one output each (the portão draft in test_portao, the new
keys in test_nao_aprovados, the "sint_" prefix in test_avaliador), and they join every
digit of a text, so they match across separate numbers. This one runs the CLIs end to end on
a small synthetic ground truth with the fake providers and sweeps all of their outputs:
every key and string leaf of the JSON files (and the integers, by equality), the full text
of the Markdown files, and stdout and stderr. A finding names the output, the key path or
line and where the value came from, never the value.
"""

from __future__ import annotations

import contextlib
import io
import json
import logging
import random
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, tzinfo
from pathlib import Path
from typing import Any

import pytest

from app.api.contrato import Subtipo
from app.providers.fake import gravacoes
from app.providers.fake.gravacoes import Gravacao
from app.schemas.campos import definicao, nomes_criticos
from app.schemas.normalizacao import TipoValor, normalizar
from avaliacao import executor, portao, sintetico
from avaliacao.cli import main_avaliar, main_comparar, main_gabarito
from avaliacao.gabarito import ler_manifesto

# Eight items cover the behaviours below with this seed and keep the module at a few seconds.
_QUANTIDADE, _SEMENTE = 8, 6
# So that the collected values include a value the VLM invented, a re-read and an OCR word
# that differs from the ground truth.
_COMPORTAMENTOS = {"alucina_ausente", "duvidoso", "ocr_confusao"}

# Fixed clock for the run folders, `execucao.inicio` and the portão date. On the day the
# real date equals a synthetic date (validity dates go up to 2035), the timestamp would match
# that date's ISO form; 2040 is after every synthetic date.
_AGORA = datetime(2040, 1, 2, 3, 4, 5, tzinfo=UTC)

# Exclusions, each one shown on purpose in the outputs or too short to identify anyone:
# - UF codes, CNH categories and issuing bodies are closed public lists, not personal data;
#   the UF is a stratification dimension of every report. Fields of these types are left out.
# - Status and enum values (LEGIVEL, AUSENTE, ILEGIVEL…), subtypes, sides, qualities and field
#   names are never collected: only the values of the fields are. The label the VLM saw
#   (`rotulo_visto`) is printed card text, not a value, and is not collected either.
# - OCR words with no digit that are not part of a collected value are the card's printed
#   labels and headers ("NOME", "CPF", "REPÚBLICA…"), the same on every document.
_TIPOS_PUBLICOS = {TipoValor.UF, TipoValor.CATEGORIA_CNH, TipoValor.ORGAO_EMISSOR}
# - Digit strings shorter than this (the CTPS series has 4 digits, its stamp 5) collide with
#   counts, years and token totals.
_MIN_DIGITOS = 6
# - Text shorter than this collides with short report words; synthetic name words have 4 to 9
#   letters.
_MIN_LETRAS = 4

# A value made only of digits and the punctuation of CPF, RG and dates.
_SO_DIGITOS = re.compile(r"[\d./\-]+")
# Digit runs joined only by that punctuation: never by spaces, commas, colons or pipes, so two
# numbers of a table or a sentence never join into one.
_TOKEN_DIGITOS = re.compile(r"\d+(?:[./\-]\d+)*")
# One point between two digit runs is a float (latency, rate, cost): its digit run is not a
# document value. No synthetic value has this shape, formatted or not.
_DECIMAL = re.compile(r"\d+\.\d+")
# The log renderer starts each line with the real clock's timestamp, which the fixed clock
# above does not reach.
_CARIMBO_LOG = re.compile(r"^\d{4}-\d{2}-\d{2}T[\d:.]+Z? ", re.MULTILINE)
_CHAVE_MASCARADA = "<chave com valor>"

_RODADAS = ("ajuste", "holdout", "baseline")
SAIDAS = (
    *(f"avaliar {r}/{s}" for r in _RODADAS for s in ("relatorio.json", "relatorio.md")),
    *(f"avaliar {r}/{s}" for r in _RODADAS for s in ("stdout", "stderr")),
    "comparar/comparacao.md",
    "comparar/stdout",
    "comparar/stderr",
    "estratificar/estratificacao.json",
    "estratificar/estratificacao.md",
    "estratificar/stdout",
    "estratificar/stderr",
    "portao/portao.md",
    "portao/stdout",
    "portao/stderr",
)


# No repr: a traceback must not dump the collected values.
@dataclass(repr=False)
class Sensiveis:
    """Collected values, by the form they are searched in, with where each came from."""

    digitos: dict[str, set[str]] = field(default_factory=dict)
    literais: dict[str, set[str]] = field(default_factory=dict)
    _padrao: re.Pattern[str] | None = None

    def adicionar(self, valor: str, origem: str, tipo: TipoValor | None) -> None:
        if tipo in _TIPOS_PUBLICOS:
            return
        formas = {valor.strip()}
        if tipo is not None:
            # The normalised form is what the pipeline returns (an ISO date, a bare CPF).
            formas.add(normalizar(tipo, valor) or "")
        for forma in formas - {""}:
            if _SO_DIGITOS.fullmatch(forma):
                # One digit form covers the CPF with and without its mask punctuation.
                digitos = re.sub(r"\D", "", forma)
                if len(digitos) >= _MIN_DIGITOS:
                    self.digitos.setdefault(digitos, set()).add(origem)
            elif len(forma) >= _MIN_LETRAS:
                self.literais.setdefault(forma, set()).add(origem)
            if tipo is TipoValor.TEXTO:
                # A single name word is personal data too.
                for palavra in forma.split():
                    if len(palavra) >= _MIN_LETRAS and palavra.isalpha():
                        self.literais.setdefault(palavra, set()).add(origem)
        self._padrao = None

    def _literais(self) -> re.Pattern[str]:
        if self._padrao is None:
            alternativas = [_padrao_literal(f) for f in sorted(self.literais, key=len)[::-1]]
            self._padrao = re.compile("|".join(alternativas) or r"(?!)")
        return self._padrao

    def achados(self, texto: str) -> list[str]:
        """Origins of the collected values found in `texto`, never the values."""
        origens = [self.literais[m.group()] for m in self._literais().finditer(texto)]
        for token in _TOKEN_DIGITOS.findall(texto):
            if _DECIMAL.fullmatch(token):
                continue
            origem = self.digitos.get(re.sub(r"\D", "", token))
            if origem:
                origens.append(origem)
        return [",".join(sorted(o)) for o in origens]

    def no_inteiro(self, numero: int) -> list[str]:
        """A JSON integer equal to a digit value (leading zeros dropped), never a float."""
        return [
            ",".join(sorted(o))
            for d, o in self.digitos.items()
            if d.lstrip("0") == str(numero) and numero > 0
        ]


def _padrao_literal(forma: str) -> str:
    # Whole words only: a name word inside a longer word is another word.
    esquerda = r"(?<![^\W_])" if forma[0].isalnum() else ""
    direita = r"(?![^\W_])" if forma[-1].isalnum() else ""
    return esquerda + re.escape(forma) + direita


def varrer(conteudo: Any, sensiveis: Sensiveis) -> list[str]:
    """Findings of a text (by line number) or of a JSON document (by key path)."""
    if isinstance(conteudo, str):
        return [
            f"linha {n}: {o}"
            for n, linha in enumerate(conteudo.splitlines(), 1)
            for o in sensiveis.achados(linha)
        ]
    return _varrer_json(conteudo, sensiveis, "$")


def _varrer_json(dado: Any, sensiveis: Sensiveis, caminho: str) -> list[str]:
    achados: list[str] = []
    if isinstance(dado, dict):
        for chave, valor in dado.items():
            na_chave = sensiveis.achados(str(chave))
            # A key that carries a value is masked in the path, or the finding would print it.
            sub = f"{caminho}.{_CHAVE_MASCARADA if na_chave else chave}"
            achados += [f"{sub} (chave): {o}" for o in na_chave]
            achados += _varrer_json(valor, sensiveis, sub)
    elif isinstance(dado, list):
        for i, valor in enumerate(dado):
            achados += _varrer_json(valor, sensiveis, f"{caminho}[{i}]")
    elif isinstance(dado, str):
        achados += [f"{caminho}: {o}" for o in sensiveis.achados(dado)]
    elif isinstance(dado, int) and not isinstance(dado, bool):
        achados += [f"{caminho}: {o}" for o in sensiveis.no_inteiro(dado)]
    return achados


def _tipo(subtipo: Subtipo | None, nome: str) -> TipoValor:
    defn = definicao(subtipo, nome) if subtipo is not None else None
    # A field the subtype does not define is treated as free text, the strictest sweep.
    return defn.tipo_valor if defn is not None else TipoValor.TEXTO


def coletar(gabarito: Path) -> Sensiveis:
    """Every value of the manifest and every value the fake VLM, OCR and re-read recordings
    return, for the items and for their erased-field variants."""
    sensiveis = Sensiveis()
    for item in ler_manifesto(gabarito / "manifesto.jsonl"):
        for nome, campo in item.campos.items():
            if campo.valor:
                sensiveis.adicionar(campo.valor, f"gabarito.{nome}", _tipo(item.subtipo, nome))
        # Reports carry ids only: a file name in the real ground truth can carry a name.
        sensiveis.adicionar(Path(item.arquivo).stem, "gabarito.arquivo", None)
    for arquivo in sorted((gabarito / "gravacoes").glob("*.json")):
        gravacao = Gravacao.model_validate_json(arquivo.read_text(encoding="utf-8"))
        visual = gravacao.leitura_visual
        subtipo = visual.subtipo if visual is not None else None
        for nome, lido in (visual.campos if visual is not None else {}).items():
            sensiveis.adicionar(lido.texto_literal, f"leitura_visual.{nome}", _tipo(subtipo, nome))
        for nome, relido in gravacao.releituras.items():
            sensiveis.adicionar(relido.texto_literal, f"releitura.{nome}", _tipo(subtipo, nome))
        for palavra in gravacao.leitura_texto.palavras if gravacao.leitura_texto else []:
            if any(c.isdigit() for c in palavra.texto):
                sensiveis.adicionar(palavra.texto, "ocr", None)
    return sensiveis


class _Relogio(datetime):
    @classmethod
    def now(cls, tz: tzinfo | None = None) -> _Relogio:
        return cls.fromtimestamp(_AGORA.timestamp(), tz)


class _Calendario(date):
    @classmethod
    def today(cls) -> _Calendario:
        return cls(_AGORA.year, _AGORA.month, _AGORA.day)


def _cli(principal: Callable[[list[str]], int], argv: list[str]) -> tuple[str, str]:
    saida, erro = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(saida), contextlib.redirect_stderr(erro):
        codigo = principal(argv)
    assert codigo == 0, erro.getvalue()
    return saida.getvalue(), erro.getvalue()


def _config(raiz: Path, gabarito: Path, nome: str, leitor_texto: str) -> Path:
    caminho = raiz / f"{nome}.toml"
    caminho.write_text(
        f"""
nome = "{nome}"
gabarito = "{(gabarito / "manifesto.jsonl").as_posix()}"
saida = "{(raiz / "saidas").as_posix()}"
[settings]
leitor_visual_provider = "fake"
leitor_texto_provider = "{leitor_texto}"
localizador_provider = "fake"
fake_gravacoes_dir = "{(gabarito / "gravacoes").as_posix()}"
""",
        encoding="utf-8",
    )
    return caminho


def _executar(raiz: Path, gabarito: Path) -> dict[str, Any]:
    saidas: dict[str, Any] = {}
    configs = {"varredura": _config(raiz, gabarito, "varredura", "fake")}
    # The baseline is a Phase 1 run, with no second reader.
    configs["baseline"] = _config(raiz, gabarito, "baseline", "nenhum")
    relatorios: dict[str, Path] = {}
    for rodada, nome, particao in (
        ("ajuste", "varredura", "ajuste"),
        ("holdout", "varredura", "holdout"),
        ("baseline", "baseline", "ajuste"),
    ):
        argv = ["--config", str(configs[nome]), "--particao", particao]
        saida, erro = _cli(main_avaliar, argv)
        saidas[f"avaliar {rodada}/stdout"] = saida
        saidas[f"avaliar {rodada}/stderr"] = _CARIMBO_LOG.sub("", erro)
        pasta = raiz / "saidas" / f"{nome}-{particao}-{_AGORA.strftime('%Y%m%dT%H%M%SZ')}"
        relatorios[rodada] = pasta / "relatorio.json"
        saidas[f"avaliar {rodada}/relatorio.json"] = json.loads(
            relatorios[rodada].read_text(encoding="utf-8")
        )
        saidas[f"avaliar {rodada}/relatorio.md"] = (pasta / "relatorio.md").read_text("utf-8")

    comparacao = raiz / "comparacao.md"
    argv = [str(relatorios["ajuste"]), str(relatorios["baseline"]), "--saida", str(comparacao)]
    saidas["comparar/stdout"], saidas["comparar/stderr"] = _cli(main_comparar, argv)
    saidas["comparar/comparacao.md"] = comparacao.read_text(encoding="utf-8")

    pasta = raiz / "estratificacao"
    argv = ["estratificar", "--manifesto", str(gabarito / "manifesto.jsonl"), "--saida", str(pasta)]
    saidas["estratificar/stdout"], saidas["estratificar/stderr"] = _cli(main_gabarito, argv)
    saidas["estratificar/estratificacao.json"] = json.loads(
        (pasta / "estratificacao.json").read_text(encoding="utf-8")
    )
    saidas["estratificar/estratificacao.md"] = (pasta / "estratificacao.md").read_text("utf-8")

    rascunho = raiz / "portao.md"
    argv = ["--ajuste", str(relatorios["ajuste"]), "--holdout", str(relatorios["holdout"])]
    argv += ["--baseline", str(relatorios["baseline"]), "--saida", str(rascunho)]
    saidas["portao/stdout"], saidas["portao/stderr"] = _cli(portao.main, argv)
    saidas["portao/portao.md"] = rascunho.read_text(encoding="utf-8")
    return saidas


def _escapar_um_cpf(gabarito: Path) -> None:
    """The synthetic ground truth has no escaped error. Make one: in an exact ajuste item, the
    VLM and the OCR agree on another valid CPF, so the field is approved with the wrong value
    and the escaped-error case lists of the report and of the portão draft are swept too."""
    item = next(
        i
        for i in ler_manifesto(gabarito / "manifesto.jsonl")
        if i.particao == "ajuste"
        and i.origem == "sintetico:exato"
        and i.campos.get("cpf") is not None
        and i.campos["cpf"].valor
        and "cpf" in nomes_criticos(i.subtipo)
    )
    gravacao = gravacoes.carregar(gabarito / "gravacoes", item.sha256)
    assert gravacao is not None and gravacao.leitura_visual and gravacao.leitura_texto
    certo, errado = item.campos["cpf"].valor, sintetico.gerar_cpf(random.Random(_SEMENTE))
    assert errado != certo
    gravacao.leitura_visual.campos["cpf"].texto_literal = errado
    for palavra in gravacao.leitura_texto.palavras:
        if palavra.texto == certo:
            palavra.texto = errado
    gravacoes.salvar(gabarito / "gravacoes", item.sha256, gravacao)


@pytest.fixture(scope="module")
def gabarito(tmp_path_factory: pytest.TempPathFactory) -> Path:
    destino = tmp_path_factory.mktemp("varredura") / "gabarito"
    sintetico.gerar(destino, quantidade=_QUANTIDADE, semente=_SEMENTE)
    _escapar_um_cpf(destino)
    return destino


@pytest.fixture(scope="module")
def sensiveis(gabarito: Path) -> Sensiveis:
    return coletar(gabarito)


@pytest.fixture(scope="module")
def saidas(gabarito: Path) -> dict[str, Any]:
    raiz = gabarito.parent
    registro = logging.getLogger()
    # `avaliar` points the root log handler at the redirected stderr; put it back afterwards.
    handlers, nivel = registro.handlers[:], registro.level
    try:
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(executor, "datetime", _Relogio)
            mp.setattr(portao, "date", _Calendario)
            return _executar(raiz, gabarito)
    finally:
        registro.handlers, registro.level = handlers, nivel


def test_coleta_cobre_o_gabarito_e_cada_leitor(gabarito: Path, sensiveis: Sensiveis) -> None:
    itens = ler_manifesto(gabarito / "manifesto.jsonl")
    assert {(i.origem or "").removeprefix("sintetico:") for i in itens} >= _COMPORTAMENTOS
    assert {i.particao for i in itens} == {"ajuste", "holdout"}
    origens = {o for d in (sensiveis.digitos, sensiveis.literais) for g in d.values() for o in g}
    for prefixo in ("gabarito.", "leitura_visual.", "releitura.", "ocr"):
        assert any(o.startswith(prefixo) for o in origens), prefixo
    # Values only a reader returned: the invented one and the OCR word with a letter for a
    # digit, besides the ground truth.
    so_leitores = [
        grupo
        for d in (sensiveis.digitos, sensiveis.literais)
        for grupo in d.values()
        if not any(o.startswith("gabarito.") for o in grupo)
    ]
    assert any("ocr" in grupo for grupo in so_leitores)
    assert any(any(o.startswith("leitura_visual.") for o in g) for g in so_leitores)
    # Every CPF and every date of the ground truth is swept, in each of its forms.
    for item in itens:
        for nome, campo in item.campos.items():
            tipo = _tipo(item.subtipo, nome)
            if campo.valor and tipo in (TipoValor.CPF, TipoValor.DATA):
                assert re.sub(r"\D", "", campo.valor) in sensiveis.digitos
                normalizado = normalizar(tipo, campo.valor) or ""
                assert re.sub(r"\D", "", normalizado) in sensiveis.digitos


def test_todas_as_saidas_sao_varridas(saidas: dict[str, Any]) -> None:
    assert set(saidas) == set(SAIDAS)
    for nome, conteudo in saidas.items():
        if not nome.endswith("stderr"):
            assert conteudo, nome
    # The escaped error made above reaches the case lists that the sweep reads.
    [caso] = saidas["avaliar ajuste/relatorio.json"]["metricas"]["diagnostico"]["casos"]
    assert caso["campo"] == "cpf" and caso["id"] in saidas["portao/portao.md"]


@pytest.mark.parametrize("nome", SAIDAS)
def test_saida_sem_valor_do_gabarito_nem_lido(
    saidas: dict[str, Any], sensiveis: Sensiveis, nome: str
) -> None:
    achados = varrer(saidas[nome], sensiveis)
    assert not achados, f"{nome}: {achados}"


def test_digitos_casam_so_dentro_do_token() -> None:
    cpf = sintetico.gerar_cpf(random.Random(11))
    digitos = re.sub(r"\D", "", cpf)
    sensiveis = Sensiveis()
    sensiveis.adicionar(cpf, "gabarito.cpf", TipoValor.CPF)

    # With and without the mask punctuation, inside a sentence or a key.
    assert sensiveis.achados(f"CPF {cpf}.") == ["gabarito.cpf"]
    assert sensiveis.achados(f"id_{digitos}") == ["gabarito.cpf"]
    # Two separate numbers never join, and a float's digit run is not a value.
    assert sensiveis.achados(f"| {digitos[:3]} | {digitos[3:]} |") == []
    assert sensiveis.achados(f"{digitos[:5]}, {digitos[5:]}") == []
    assert sensiveis.achados(f"latência 0.{digitos} ms") == []
    assert sensiveis.achados(f"{digitos}.5") == []


def test_texto_casa_palavra_inteira() -> None:
    sensiveis = Sensiveis()
    # Syllables put together as the synthetic generator does: no real name.
    sensiveis.adicionar("ZILAVO PERENU QUIDABE", "gabarito.nome", TipoValor.TEXTO)
    sensiveis.adicionar("SP", "gabarito.uf_emissao", TipoValor.UF)

    assert sensiveis.achados("nome: ZILAVO PERENU QUIDABE") == ["gabarito.nome"]
    assert sensiveis.achados("| PERENU |") == ["gabarito.nome"]
    assert sensiveis.achados("PERENUZI e ZILAVOS") == []  # longer words are other words
    assert sensiveis.achados("UF SP") == []  # public list, shown on purpose


def test_json_mascara_a_chave_e_compara_inteiros() -> None:
    cpf = sintetico.gerar_cpf(random.Random(12))
    digitos = re.sub(r"\D", "", cpf)
    sensiveis = Sensiveis()
    sensiveis.adicionar(cpf, "gabarito.cpf", TipoValor.CPF)
    documento = {
        "casos": [{"id": "abc123def456", "valor": cpf}],
        digitos: {"n": int(digitos), "taxa": float(f"0.{digitos}")},
    }

    achados = varrer(documento, sensiveis)

    assert achados == [
        "$.casos[0].valor: gabarito.cpf",
        f"$.{_CHAVE_MASCARADA} (chave): gabarito.cpf",
        f"$.{_CHAVE_MASCARADA}.n: gabarito.cpf",
    ]
    assert not any(digitos in a or cpf in a for a in achados)
