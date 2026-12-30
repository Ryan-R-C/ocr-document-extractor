"""Gabarito sintético: imagens geradas, valores inventados e respostas gravadas para os fakes.

Serve para testar o avaliador ponta a ponta e demonstrar o fluxo sem documento real.
Nenhum dado aqui é real: CPFs gerados (dígitos verificadores corretos), nomes montados com
sílabas sem sentido e cartões sem layout de documento oficial (só os textos impressos de onde
os campos deduzidos saem, como "ESTADO DE <nome>" e "IIRGD.SSP.<UF>").

Layouts, num ciclo de 12 posições (`_CICLO`):
- cartão genérico, rótulo sobre o valor: RG 2018–2022, CIN, CNH, CPF cartão, CTPS digital;
- RG antigo, verso: sem campo de órgão expedidor nem de UF; o órgão aparece só na linha
  institucional junto à assinatura ("Delegado ... IIRGD.SSP.<UF>"). A naturalidade é
  "CIDADE - UF", às vezes de outra UF, e nunca é a fonte da UF de emissão (decisão 135);
- RG antigo, frente: só o cabeçalho "ESTADO DE <nome>" e "SECRETARIA DA SEGURANÇA PÚBLICA";
- CTPS física, identificação: número e série escritos acima da linha pontilhada com os
  rótulos "Número" e "Série"; a série num carimbo "dígitos-UF", sem campo de UF. Nos blocos
  pares de 12 itens, modelo novo com o CPF impresso (número = 7 primeiros dígitos do CPF,
  série = 4 seguintes) e o carimbo fora do lugar; nos ímpares, modelo antigo;
- CTPS física, página de contrato: nenhum campo crítico (422 LADO_SEM_DADOS);
- comprovante e CPF digital: linhas "Nº do CPF:", "Nome:" e "Data de Nascimento:".
Um verso do RG antigo por ciclo é de SP (número com o dígito verificador de SP) e o outro
não; a frente e o RG 2018–2022 caem em SP metade das vezes.

No gabarito, órgão e UF identificados valem "SSP/<UF>" e "<UF>" (decisão 129), e a série da
CTPS física só os dígitos (decisão 131). Na leitura gravada, o VLM transcreve o que está
impresso ("IIRGD.SSP.SP", "04217-SP", "ESTADO DE SÃO PAULO"), com `rotulo_visto` vazio nos
campos deduzidos (decisão 140); o código normaliza e a ancoragem confirma pelo texto de
origem (decisão 135).

Casos fixos, com leitura exata: a frente do RG antigo e a página de contrato. Pela posição
em cada bloco de 24 itens: documento cortado (CNH completa; o cartão sai pela borda de cima
e pela da esquerda, com todos os campos visíveis; decisão 141), campo crítico borrado de
verdade na imagem (ILEGIVEL no gabarito, fora do OCR gravado) e VLM que tira a UF de emissão
da naturalidade de outra UF.

Comportamentos sorteados nos demais, para exercitar as métricas: leitura exata, campo
crítico ilegível, caractere duvidoso, dígito trocado, alucinação em campo ausente e confusão
do OCR (letra no lugar de dígito). O OCR gravado traz exatamente o texto desenhado; nos casos
de dígito trocado e de caractere duvidoso, a releitura gravada (modelo de escalada) traz o
valor impresso.

Determinismo: a mesma semente gera os mesmos bytes, em qualquer ordem de execução. O ruído
de foto e de xerox vem de um gerador do NumPy semeado por (semente, índice); o
`Image.effect_noise` do Pillow usava o `rand()` da libc, estado global do processo que
nenhuma semente do Python controla.
"""

from __future__ import annotations

import asyncio
import functools
import hashlib
import io
import random
import tempfile
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.api.contrato import UF, Lado, StatusLeitura, Subtipo
from app.providers.fake import gravacoes
from app.providers.fake.gravacoes import (
    CampoGravado,
    Gravacao,
    LeituraTextoGravada,
    LeituraVisualGravada,
    PalavraGravada,
    ReleituraGravada,
)
from app.providers.interfaces import Caixa, QualidadeCaptura
from app.regras import digitos
from app.regras.base import idade, somar_anos
from app.regras.conjuntos.cin import prazo_cin
from app.regras.conjuntos.cnh import LEI_14071_VIGENCIA, teto_antes_de_2021, teto_desde_2021
from app.schemas.campos import SUBTIPOS_POR_TIPO, DefinicaoCampo, Verificador, campos_do_subtipo
from app.schemas.normalizacao import TipoValor
from avaliacao import campo_apagado
from avaliacao.gabarito import ItemGabarito, Qualidade, ValorGabarito, escrever_manifesto
from avaliacao.particao import atribuir_particoes

_SILABAS = ["LA", "RE", "MI", "TO", "VA", "NU", "PE", "SO", "QUI", "DA", "BE", "LO", "ZI", "FA"]
_ORGAOS = ["SSP", "SESP", "PC", "IGP", "DETRAN"]
_UFS = [u for u in UF if u is not UF.NAO_IDENTIFICADO]
_UFS_SORTEIO = _UFS[:8]  # poucas UFs, para o relatório mostrar células vazias
# RG: metade em SP (dígito verificador e "IIRGD.SSP.SP"); o resto sem o DF, que não tem o
# cabeçalho "ESTADO DE <nome>" na frente.
_UFS_RG = [u for u in _UFS_SORTEIO if u is not UF.DF]
_ESTADOS: dict[UF, str] = {
    UF.AC: "ESTADO DO ACRE",
    UF.AL: "ESTADO DE ALAGOAS",
    UF.AP: "ESTADO DO AMAPÁ",
    UF.AM: "ESTADO DO AMAZONAS",
    UF.BA: "ESTADO DA BAHIA",
    UF.CE: "ESTADO DO CEARÁ",
    UF.ES: "ESTADO DO ESPÍRITO SANTO",
    UF.SP: "ESTADO DE SÃO PAULO",
}
_QUALIDADE_CAPTURA: dict[str, QualidadeCaptura] = {
    "foto": QualidadeCaptura.FOTO,
    "xerox": QualidadeCaptura.COPIA_REPROGRAFICA,
    "print": QualidadeCaptura.PRINT_DE_TELA,
}
_QUALIDADES_SORTEIO: list[Qualidade] = ["foto", "foto", "xerox", "print"]
LARGURA, ALTURA = 1100, 720


@dataclass(frozen=True)
class _Posicao:
    subtipo: Subtipo
    layout: str  # cartao | rg_frente | rg_verso | ctps_identificacao | ctps_contrato | linhas
    lado: Lado
    # RG: sempre SP (True), nunca SP (False) ou metade das vezes (None).
    sp: bool | None = None


_CICLO: tuple[_Posicao, ...] = (
    _Posicao(Subtipo.RG_ANTIGO, "rg_frente", Lado.FRENTE),
    _Posicao(Subtipo.RG_2018_2022, "cartao", Lado.VERSO),
    _Posicao(Subtipo.CIN, "cartao", Lado.VERSO),
    _Posicao(Subtipo.CNH, "cartao", Lado.VERSO),
    _Posicao(Subtipo.CPF_CARTAO, "cartao", Lado.VERSO),
    _Posicao(Subtipo.CTPS_DIGITAL, "cartao", Lado.PAGINA),
    _Posicao(Subtipo.RG_ANTIGO, "rg_verso", Lado.VERSO, sp=True),
    _Posicao(Subtipo.CTPS_FISICA, "ctps_identificacao", Lado.PAGINA),
    _Posicao(Subtipo.CPF_COMPROVANTE, "linhas", Lado.PAGINA),
    _Posicao(Subtipo.RG_ANTIGO, "rg_verso", Lado.VERSO, sp=False),
    _Posicao(Subtipo.CPF_DIGITAL, "linhas", Lado.FRENTE),
    _Posicao(Subtipo.CTPS_FISICA, "ctps_contrato", Lado.PAGINA),
)
# Casos fixos pela posição no bloco de 24 itens: existem em todo gabarito com 24 ou mais.
_BLOCO = 24
_CORTADO = 15  # CNH
_BORRADO = 18  # RG antigo, verso
_UF_DA_NATURALIDADE = 21  # RG antigo, verso
assert _CICLO[_CORTADO % len(_CICLO)].subtipo is Subtipo.CNH
assert _CICLO[_BORRADO % len(_CICLO)].layout == "rg_verso"
assert _CICLO[_UF_DA_NATURALIDADE % len(_CICLO)].layout == "rg_verso"
# Documento cortado: o cartão sai pela esquerda e por cima (o resto da foto é a mesa).
_DESLOCAMENTO_CORTADO = (-30, -25)

_FUNDO = (250, 248, 240)
_MESA = (58, 52, 46)
_TINTA = (15, 15, 15)
_ROTULO = (90, 90, 90)
_CANETA = (25, 45, 140)
_CARIMBO = (70, 60, 165)
_TITULO = (40, 40, 90)

# Rótulos das linhas do comprovante e do CPF digital.
_ROTULOS_LINHAS = {
    "cpf": "Nº do CPF:",
    "nome": "Nome:",
    "data_nascimento": "Data de Nascimento:",
}
_CABECALHOS_LINHAS = {
    Subtipo.CPF_COMPROVANTE: "COMPROVANTE DE INSCRIÇÃO",
    Subtipo.CPF_DIGITAL: "DOCUMENTO DIGITAL",
}
_CONTRATO = (
    "contrato_empregador",
    "contrato_cnpj",
    "contrato_cargo",
    "contrato_admissao",
    "contrato_saida",
    "contrato_salario",
)


def gerar_cpf(rng: random.Random) -> str:
    while True:
        base = [rng.randint(0, 9) for _ in range(9)]
        if len(set(base)) > 1:
            break
    for tamanho in (9, 10):
        soma = sum(d * p for d, p in zip(base, range(tamanho + 1, 1, -1), strict=True))
        resto = soma % 11
        base.append(0 if resto < 2 else 11 - resto)
    d = "".join(map(str, base))
    return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"


def _palavra(rng: random.Random) -> str:
    return "".join(rng.choice(_SILABAS) for _ in range(rng.randint(2, 3)))


def _data(rng: random.Random, inicio: date, fim: date) -> str:
    dia = inicio + timedelta(days=rng.randint(0, (fim - inicio).days))
    return dia.strftime("%d/%m/%Y")


def _numero(rng: random.Random, tamanho: int) -> str:
    return "".join(str(rng.randint(0, 9)) for _ in range(tamanho))


_TAMANHOS_DV = {
    Verificador.CNH: 11,
    Verificador.PIS: 11,
    Verificador.TITULO_ELEITOR: 12,
    Verificador.CNS: 15,
}


def _com_dv(rng: random.Random, verificador: Verificador) -> str:
    """Número com dígito verificador válido, sorteado com o `rng` (determinístico)."""
    while True:
        if verificador is Verificador.CNPJ:
            candidato = _numero(rng, 14)
        else:
            candidato = _numero(rng, _TAMANHOS_DV[verificador])
        if digitos.verificar(verificador, candidato):
            return candidato


def _rg(rng: random.Random, uf: UF) -> str:
    if uf is UF.SP:
        base = "".join(str(rng.randint(1, 9)) for _ in range(8))
        d = base + digitos.dv_rg_sp(base)
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}-{d[8]}"
    d = _numero(rng, 8)
    return f"{d[:2]}.{d[2:5]}.{d[5:]}-{rng.randint(0, 9)}"


def _valor(rng: random.Random, definicao: DefinicaoCampo, uf: UF) -> str:
    nome = definicao.nome
    tipo = definicao.tipo_valor
    if tipo is TipoValor.CPF:
        return gerar_cpf(rng)
    if nome == "numero_rg":
        return _rg(rng, uf)
    if nome == "numero_ctps":
        return _numero(rng, 7)
    if nome == "serie_ctps":
        return _numero(rng, 4)
    if nome == "contrato_cbo":
        return _numero(rng, 6)
    if nome == "contrato_salario":
        return f"R$ {rng.randint(1, 9)}.{rng.randint(0, 999):03d},00"
    if nome == "naturalidade":
        return f"{_palavra(rng)} - {uf}"
    if definicao.verificador in _TAMANHOS_DV or definicao.verificador is Verificador.CNPJ:
        assert definicao.verificador is not None
        return _com_dv(rng, definicao.verificador)
    if tipo in (TipoValor.DATA, TipoValor.VALIDADE):
        if nome == "data_nascimento":
            return _data(rng, date(1950, 1, 1), date(2005, 12, 31))
        if nome == "validade":
            return _data(rng, date(2027, 1, 1), date(2035, 12, 31))
        return _data(rng, date(2006, 1, 1), date(2026, 6, 30))
    if tipo is TipoValor.UF:
        return uf.value
    if tipo is TipoValor.CATEGORIA_CNH:
        return rng.choice(["A", "B", "AB", "C", "D", "AE"])
    if tipo is TipoValor.CNPJ:
        return _numero(rng, 14)
    if tipo is TipoValor.DIGITOS:
        return _numero(rng, 11)
    if tipo is TipoValor.ALFANUMERICO:
        d = _numero(rng, 8)
        return f"{d[:2]}.{d[2:5]}.{d[5:]}-{rng.randint(0, 9)}"
    if nome == "orgao_emissor":
        # Quase sempre SSP/UF (coerente); às vezes um órgão fora da tabela (vai para revisão).
        return f"SSP/{uf.value}" if rng.random() < 0.8 else rng.choice(_ORGAOS)
    if nome.startswith("nome") or nome.startswith("filiacao") or nome == "contrato_empregador":
        return " ".join(_palavra(rng) for _ in range(3))
    return " ".join(_palavra(rng) for _ in range(2))


def _br(dia: date) -> str:
    return dia.strftime("%d/%m/%Y")


def _de_br(texto: str) -> date:
    dia, mes, ano = (int(p) for p in texto.split("/"))
    return date(ano, mes, dia)


def _coerentes(rng: random.Random, subtipo: Subtipo, valores: dict[str, str]) -> None:
    """Datas coerentes entre si, como num documento real, para as regras da Fase 3."""
    if {"contrato_admissao", "contrato_saida"} <= valores.keys():
        a, b = sorted((_de_br(valores["contrato_admissao"]), _de_br(valores["contrato_saida"])))
        valores["contrato_admissao"], valores["contrato_saida"] = _br(a), _br(b)
    if "data_nascimento" not in valores:
        return
    nascimento = _de_br(valores["data_nascimento"])
    if "primeira_habilitacao" in valores:
        primeira = somar_anos(nascimento, rng.randint(18, 30))
        valores["primeira_habilitacao"] = _br(primeira)
        if "data_emissao" in valores and _de_br(valores["data_emissao"]) < primeira:
            valores["data_emissao"] = _br(primeira + timedelta(days=rng.randint(0, 3000)))
    if subtipo is Subtipo.CIN and {"data_expedicao", "validade"} <= valores.keys():
        expedicao = _de_br(valores["data_expedicao"])
        prazo = prazo_cin(idade(nascimento, expedicao))
        valores["validade"] = (
            "INDETERMINADA" if prazo is None else _br(somar_anos(expedicao, prazo))
        )
    if subtipo is Subtipo.CNH and {"data_emissao", "validade"} <= valores.keys():
        emissao = _de_br(valores["data_emissao"])
        anos = idade(nascimento, emissao)
        teto = teto_desde_2021(anos) if emissao >= LEI_14071_VIGENCIA else teto_antes_de_2021(anos)
        valores["validade"] = _br(somar_anos(emissao, teto))


# --- Valores por layout ---------------------------------------------------------------------


def _modelo_novo(indice: int) -> bool:
    """CTPS física dos blocos pares de 12 itens: modelo novo, com o CPF impresso e o carimbo
    da série fora do lugar; nos ímpares, modelo antigo, com o carimbo no lugar."""
    return (indice // len(_CICLO)) % 2 == 0


@dataclass(frozen=True)
class _Campo:
    """Campo presente na imagem: o valor do gabarito, o texto impresso (o que o VLM
    transcreve) e o rótulo que o VLM vê ("" quando o campo é deduzido de outro texto)."""

    gabarito: str
    impresso: str
    rotulo: str


def _rotulo(definicao: DefinicaoCampo) -> str:
    return definicao.rotulos[0] if definicao.rotulos else definicao.nome.upper()


def _sortear(
    rng: random.Random,
    definicoes: list[DefinicaoCampo],
    uf: UF,
    subtipo: Subtipo,
    nomes: set[str] | None = None,
    completo: bool = False,
) -> dict[str, str]:
    """Valores dos campos `nomes` (todos, se None): críticos sempre, informativos com 60%
    (ou todos, com `completo`)."""
    valores: dict[str, str] = {}
    for defn in definicoes:
        if nomes is not None and defn.nome not in nomes:
            continue
        if defn.critico or completo or rng.random() < 0.6:
            valores[defn.nome] = _valor(rng, defn, uf)
    _coerentes(rng, subtipo, valores)
    return valores


def _rotulados(definicoes: list[DefinicaoCampo], valores: dict[str, str]) -> dict[str, _Campo]:
    por_nome = {d.nome: d for d in definicoes}
    return {n: _Campo(v, v, _rotulo(por_nome[n])) for n, v in valores.items()}


def _campos(
    rng: random.Random,
    posicao: _Posicao,
    definicoes: list[DefinicaoCampo],
    uf: UF,
    indice: int,
    comportamento: str,
) -> dict[str, _Campo]:
    subtipo, layout = posicao.subtipo, posicao.layout
    uf_naturalidade_outra = comportamento == "uf_da_naturalidade"
    if layout == "rg_frente":
        # Decisão 129: órgão e UF identificados no cabeçalho valem "SSP/<UF>" e "<UF>".
        return {
            "orgao_emissor": _Campo(f"SSP/{uf}", "SECRETARIA DA SEGURANÇA PÚBLICA", ""),
            "uf_emissao": _Campo(uf.value, _ESTADOS[uf], ""),
        }
    if layout == "rg_verso":
        deduzidos = {"orgao_emissor", "uf_emissao"}
        nomes = {d.nome for d in definicoes} - deduzidos
        valores = _sortear(rng, definicoes, uf, subtipo, nomes)
        # Naturalidade "CIDADE - UF", metade das vezes de outra UF: ela nunca é a fonte da
        # UF de emissão (decisão 135).
        if "naturalidade" in valores or uf_naturalidade_outra:
            outra = uf_naturalidade_outra or rng.random() < 0.5
            uf_nat = rng.choice([u for u in _UFS_SORTEIO if u is not uf]) if outra else uf
            valores["naturalidade"] = f"{_palavra(rng)} - {uf_nat}"
        campos = _rotulados(definicoes, valores)
        campos["orgao_emissor"] = _Campo(f"SSP/{uf}", f"IIRGD.SSP.{uf}", "")
        campos["uf_emissao"] = _Campo(uf.value, uf.value, "")
        return campos
    if layout == "ctps_identificacao":
        cpf = gerar_cpf(rng) if _modelo_novo(indice) else None
        if cpf is not None:
            d = "".join(c for c in cpf if c.isdigit())
            numero, serie = d[:7], d[7:11]
        else:
            numero, serie = _numero(rng, 7), _numero(rng, rng.choice([4, 5]))
        informativos = {"nome", "data_nascimento", "data_emissao"}
        campos = _rotulados(definicoes, _sortear(rng, definicoes, uf, subtipo, informativos))
        campos["numero_ctps"] = _Campo(numero, numero, "Número")
        # Decisão 131: no gabarito a série é só o número; o sufixo do carimbo é a UF.
        campos["serie_ctps"] = _Campo(serie, f"{serie}-{uf}", "")
        campos["uf_ctps"] = _Campo(uf.value, uf.value, "")
        if cpf is not None:
            campos["cpf"] = _Campo(cpf, cpf, "CPF")
        return campos
    if layout == "ctps_contrato":
        por_nome = {d.nome: d for d in definicoes}
        valores = {
            n: _valor(rng, por_nome[n], uf)
            for n in _CONTRATO
            if n != "contrato_saida" or rng.random() < 0.5
        }
        _coerentes(rng, subtipo, valores)
        return _rotulados(definicoes, valores)
    # Documento cortado como o do primeiro lote real: tudo impresso e visível.
    valores = _sortear(rng, definicoes, uf, subtipo, completo=comportamento == "cortado")
    if layout == "linhas":
        return {n: _Campo(v, v, _ROTULOS_LINHAS[n]) for n, v in valores.items()}
    return _rotulados(definicoes, valores)


# --- Desenho ---------------------------------------------------------------------------------


@functools.cache
def _fonte(tamanho: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    # Fonte embutida no Pillow, com layout BASIC fixo: não depende do sistema.
    return ImageFont.load_default(size=tamanho)


def _desenhavel(texto: str) -> str:
    """O texto como a fonte embutida o desenha: ela não tem letras acentuadas nem º. O OCR
    gravado registra o texto desenhado (o VLM gravado transcreve com acento)."""
    decomposto = unicodedata.normalize("NFKD", texto.replace("º", "°"))
    return "".join(c for c in decomposto if not unicodedata.combining(c))


class _Tela:
    """Imagem em construção. Cada texto desenhado vira palavras do OCR gravado; as
    coordenadas recebidas são do cartão, deslocado em `origem` (documento cortado)."""

    def __init__(self, origem: tuple[int, int] = (0, 0)) -> None:
        self.dx, self.dy = origem
        cortado = origem != (0, 0)
        self.imagem = Image.new("RGB", (LARGURA, ALTURA), _MESA if cortado else _FUNDO)
        self.desenho = ImageDraw.Draw(self.imagem)
        if cortado:
            self.desenho.rectangle(
                (self.dx, self.dy, self.dx + LARGURA - 1, self.dy + ALTURA - 1), fill=_FUNDO
            )
        self.palavras: list[PalavraGravada] = []
        self.caixas: dict[str, tuple[int, int, int, int]] = {}

    def escrever(
        self,
        x: float,
        y: int,
        texto: str,
        tamanho: int,
        cor: tuple[int, int, int],
        campo: str | None = None,
        confianca: float = 0.97,
        ocr: bool = True,
    ) -> float:
        """Escreve palavra a palavra; devolve o x (do cartão) logo depois do texto e de um
        espaço. Com `campo`, a caixa do texto (na imagem) vai para `caixas`."""
        fonte = _fonte(tamanho)
        cursor = float(x + self.dx)
        uniao: list[int] | None = None
        for parte in _desenhavel(texto).split(" "):
            if not parte:
                continue
            esq, topo, dir_, base = (
                int(v) for v in self.desenho.textbbox((cursor, y + self.dy), parte, font=fonte)
            )
            self.desenho.text((cursor, y + self.dy), parte, fill=cor, font=fonte)
            if ocr:
                self.palavras.append(
                    PalavraGravada(
                        id=len(self.palavras),
                        texto=parte,
                        caixa=(esq, topo, max(1, dir_ - esq), max(1, base - topo)),
                        confianca=confianca,
                    )
                )
            uniao = (
                [esq, topo, dir_, base]
                if uniao is None
                else [
                    min(uniao[0], esq),
                    min(uniao[1], topo),
                    max(uniao[2], dir_),
                    max(uniao[3], base),
                ]
            )
            cursor = dir_ + self.desenho.textlength(" ", font=fonte)
        if campo is not None and uniao is not None:
            self.caixas[campo] = (uniao[0], uniao[1], uniao[2] - uniao[0], uniao[3] - uniao[1])
        return cursor - self.dx

    def rotulo(self, x: float, y: int, texto: str, tamanho: int = 16) -> float:
        return self.escrever(x, y, texto, tamanho, _ROTULO, confianca=0.95)

    def retangulo(
        self,
        caixa: tuple[int, int, int, int],
        contorno: tuple[int, int, int] = (120, 120, 120),
        preenchimento: tuple[int, int, int] | None = None,
        largura: int = 2,
    ) -> None:
        x0, y0, x1, y1 = caixa
        self.desenho.rectangle(
            (x0 + self.dx, y0 + self.dy, x1 + self.dx, y1 + self.dy),
            outline=contorno,
            fill=preenchimento,
            width=largura,
        )

    def linha(self, x0: int, y: int, x1: int, pontilhada: bool = False) -> None:
        if pontilhada:
            for x in range(x0, x1, 9):
                self.desenho.ellipse(
                    (x + self.dx, y + self.dy - 1, x + self.dx + 2, y + self.dy + 1),
                    fill=_ROTULO,
                )
            return
        self.desenho.line(
            (x0 + self.dx, y + self.dy, x1 + self.dx, y + self.dy), fill=_ROTULO, width=1
        )

    def rabisco(self, rng: random.Random, x: int, y: int) -> None:
        """Assinatura: traços sem texto (o OCR não lê nada aqui)."""
        pontos = [(x + 14 * i, y + rng.randint(-14, 14)) for i in range(14)]
        self.desenho.line(
            [(px + self.dx, py + self.dy) for px, py in pontos], fill=_CANETA, width=2
        )


def _grade(
    tela: _Tela,
    itens: list[tuple[str, str, str | None]],
    topo: int = 110,
    cor: tuple[int, int, int] = _TINTA,
) -> None:
    """Cartão genérico: rótulo pequeno e o valor logo abaixo, em colunas de 8 linhas.
    `itens`: (campo, rótulo, texto impresso ou None quando o campo está vazio)."""
    for posicao, (nome, rotulo, texto) in enumerate(itens):
        coluna, linha = divmod(posicao, 8)
        x, y = 40 + coluna * 540, topo + linha * 75
        tela.rotulo(x, y, rotulo)
        if texto is not None:
            tela.escrever(x, y + 22, texto, 28, cor, campo=nome)


def _itens(
    definicoes: list[DefinicaoCampo], campos: dict[str, _Campo]
) -> list[tuple[str, str, str | None]]:
    return [
        (d.nome, _rotulo(d), campos[d.nome].impresso if d.nome in campos else None)
        for d in definicoes
    ]


def _rg_verso(
    tela: _Tela, rng: random.Random, definicoes: list[DefinicaoCampo], campos: dict[str, _Campo]
) -> None:
    # Sem campo de órgão nem de UF: o órgão só aparece na linha junto à assinatura.
    _grade(tela, _itens([d for d in definicoes if d.deducao is None], campos))
    tela.rabisco(rng, 600, 470)
    tela.linha(580, 520, 1040)
    fim = tela.rotulo(580, 528, "Delegado de Polícia Diretor")
    tela.escrever(fim, 528, campos["orgao_emissor"].impresso, 16, _ROTULO, campo="orgao_emissor")
    tela.caixas["uf_emissao"] = tela.caixas["orgao_emissor"]


def _rg_frente(tela: _Tela, campos: dict[str, _Campo]) -> None:
    tela.rotulo(40, 100, "REPÚBLICA FEDERATIVA DO BRASIL", 18)
    tela.escrever(40, 128, campos["uf_emissao"].impresso, 24, _TINTA, campo="uf_emissao")
    tela.escrever(40, 164, campos["orgao_emissor"].impresso, 20, _TINTA, campo="orgao_emissor")
    tela.rotulo(40, 194, "CARTEIRA DE IDENTIDADE", 20)
    tela.retangulo((40, 250, 240, 500), preenchimento=(214, 210, 200))  # foto
    tela.retangulo((300, 340, 460, 500))  # polegar
    tela.rotulo(300, 508, "POLEGAR DIREITO", 14)
    tela.linha(40, 600, 520)
    tela.rotulo(40, 608, "ASSINATURA DO TITULAR", 14)
    tela.rotulo(580, 660, "VÁLIDA EM TODO O TERRITÓRIO NACIONAL")


def _ctps_identificacao(tela: _Tela, campos: dict[str, _Campo], carimbo_fora: bool) -> None:
    """Número e série escritos acima da linha pontilhada, rótulos embaixo; a série é um
    carimbo "dígitos-UF", em cima do rótulo ou fora do lugar (aí só a dedução pelo carimbo
    confirma a série)."""
    tela.rotulo(40, 100, "IDENTIFICAÇÃO", 18)
    tela.escrever(60, 186, campos["numero_ctps"].impresso, 28, _TINTA, campo="numero_ctps")
    x, y = (640, 320) if carimbo_fora else (300, 186)
    tela.escrever(x, y, campos["serie_ctps"].impresso, 26, _CARIMBO, campo="serie_ctps")
    cx, cy, cw, ch = tela.caixas["serie_ctps"]
    tela.retangulo(
        (cx - tela.dx - 8, cy - tela.dy - 6, cx - tela.dx + cw + 8, cy - tela.dy + ch + 6),
        contorno=_CARIMBO,
    )
    tela.caixas["uf_ctps"] = tela.caixas["serie_ctps"]
    tela.linha(40, 226, 520, pontilhada=True)
    tela.rotulo(60, 234, "Número")
    tela.rotulo(300, 234, "Série")
    for nome, rotulo, y in (("cpf", "CPF", 300), ("data_emissao", "DATA DE EMISSÃO", 400)):
        if nome in campos:
            tela.rotulo(60, y, rotulo)
            tela.escrever(60, y + 22, campos[nome].impresso, 28, _TINTA, campo=nome)
    tela.rotulo(580, 100, "QUALIFICAÇÃO CIVIL", 18)
    for nome, rotulo, y in (("nome", "NOME", 140), ("data_nascimento", "DATA DE NASCIMENTO", 215)):
        tela.rotulo(580, y, rotulo)
        if nome in campos:
            tela.escrever(580, y + 22, campos[nome].impresso, 28, _TINTA, campo=nome)


def _ctps_contrato(
    tela: _Tela, definicoes: list[DefinicaoCampo], campos: dict[str, _Campo]
) -> None:
    tela.rotulo(40, 100, "CONTRATO DE TRABALHO", 18)
    contrato = [d for d in definicoes if d.nome in _CONTRATO]
    _grade(tela, _itens(contrato, campos), topo=140, cor=_CANETA)


def _linhas(tela: _Tela, subtipo: Subtipo, campos: dict[str, _Campo]) -> None:
    tela.rotulo(40, 110, _CABECALHOS_LINHAS[subtipo], 20)
    y = 180
    for nome in _ROTULOS_LINHAS:
        if nome in campos:
            fim = tela.escrever(40, y, campos[nome].rotulo, 24, _ROTULO, confianca=0.95)
            tela.escrever(fim, y, campos[nome].impresso, 24, _TINTA, campo=nome)
            y += 60


def _desenhar(
    rng: random.Random,
    posicao: _Posicao,
    definicoes: list[DefinicaoCampo],
    campos: dict[str, _Campo],
    indice: int,
    cortado: bool,
) -> _Tela:
    tela = _Tela(_DESLOCAMENTO_CORTADO if cortado else (0, 0))
    tela.escrever(
        40,
        50,
        f"CARTAO SINTETICO DE TESTE · {posicao.subtipo.value} · AMOSTRA {indice:04d}",
        26,
        _TITULO,
        ocr=False,
    )
    if posicao.layout == "rg_verso":
        _rg_verso(tela, rng, definicoes, campos)
    elif posicao.layout == "rg_frente":
        _rg_frente(tela, campos)
    elif posicao.layout == "ctps_identificacao":
        _ctps_identificacao(tela, campos, carimbo_fora=_modelo_novo(indice))
    elif posicao.layout == "ctps_contrato":
        _ctps_contrato(tela, definicoes, campos)
    elif posicao.layout == "linhas":
        _linhas(tela, posicao.subtipo, campos)
    else:
        _grade(tela, _itens(definicoes, campos))
    return tela


def _borrar(tela: _Tela, campo: str) -> None:
    """Borra o valor na imagem até ninguém ler, e ele some do OCR gravado. A caixa fica só
    no localizador gravado (onde o campo está); no gabarito, o campo é ILEGIVEL sem caixa."""
    x, y, w, h = tela.caixas[campo]
    margem = 8
    area = (x - margem, y - margem, x + w + margem, y + h + margem)
    borrado = tela.imagem.crop(area).filter(ImageFilter.GaussianBlur(max(10, h)))
    tela.imagem.paste(borrado, area[:2])
    tela.palavras = campo_apagado.palavras_visiveis(tela.palavras, Caixa(x, y, w, h))


def _ruido(tamanho: tuple[int, int], sigma: float, semente: tuple[int, int]) -> Image.Image:
    """Ruído gaussiano em torno de 128 (como o `Image.effect_noise`), com gerador próprio."""
    largura, altura = tamanho
    gerador = np.random.default_rng(list(semente))
    valores = gerador.normal(128.0, sigma, size=(altura, largura))
    return Image.fromarray(np.clip(np.rint(valores), 0, 255).astype(np.uint8))


def _capturar(imagem: Image.Image, qualidade: str, semente: tuple[int, int]) -> Image.Image:
    if qualidade == "foto":
        # Grão e leve desfoque de câmera, para não parecer um arquivo digital limpo.
        ruido = _ruido(imagem.size, 18, semente).convert("RGB")
        return Image.blend(imagem, ruido, 0.06).filter(ImageFilter.GaussianBlur(0.6))
    if qualidade == "xerox":
        cinza = imagem.convert("L").filter(ImageFilter.GaussianBlur(0.8))
        return Image.blend(cinza, _ruido(cinza.size, 25, semente), 0.12).convert("RGB")
    desenho = ImageDraw.Draw(imagem)
    desenho.rectangle((0, 0, LARGURA, 34), fill=(30, 30, 30))
    desenho.text((12, 6), "12:34   tela capturada", fill=(230, 230, 230), font=_fonte(16))
    return imagem


# --- Leituras gravadas -----------------------------------------------------------------------


def _comportamento(rng: random.Random) -> str:
    sorteio = rng.random()
    if sorteio < 0.56:
        return "exato"
    if sorteio < 0.62:
        return "ocr_confusao"
    if sorteio < 0.74:
        return "critico_ilegivel"
    if sorteio < 0.84:
        return "duvidoso"
    if sorteio < 0.92:
        return "digito_trocado"
    return "alucina_ausente"


def _trocar_digito(valor: str) -> str:
    for i in range(len(valor) - 1, -1, -1):
        if valor[i].isdigit():
            return valor[:i] + str((int(valor[i]) + 1) % 10) + valor[i + 1 :]
    return valor + "X"


def _alvo(
    rng: random.Random,
    comportamento: str,
    definicoes: list[DefinicaoCampo],
    campos: dict[str, _Campo],
) -> str | None:
    """Campo crítico em que o comportamento acontece (None: não há onde)."""
    criticos = [d for d in definicoes if d.critico and d.nome in campos]
    if comportamento == "ilegivel_borrado":
        # Campo deduzido não serve: borrar um ponto não apaga o texto de onde ele se deduz.
        criticos = [d for d in criticos if d.deducao is None]
    elif comportamento == "digito_trocado":
        criticos = [d for d in criticos if any(c.isdigit() for c in campos[d.nome].impresso)]
    elif comportamento == "ocr_confusao":
        criticos = [d for d in criticos if "0" in campos[d.nome].impresso]
    return rng.choice(criticos).nome if criticos else None


def _leituras(
    rng: random.Random,
    comportamento: str,
    alvo: str | None,
    definicoes: list[DefinicaoCampo],
    campos: dict[str, _Campo],
) -> tuple[dict[str, CampoGravado], dict[str, ReleituraGravada]]:
    lidos: dict[str, CampoGravado] = {}
    for defn in definicoes:
        campo = campos.get(defn.nome)
        lidos[defn.nome] = (
            CampoGravado(status=StatusLeitura.AUSENTE)
            if campo is None
            else CampoGravado(
                status=StatusLeitura.LEGIVEL,
                rotulo_visto=campo.rotulo,
                texto_literal=campo.impresso,
            )
        )
    releituras: dict[str, ReleituraGravada] = {}
    if alvo is None:
        return lidos, releituras
    impresso = campos[alvo].impresso
    if comportamento in ("critico_ilegivel", "ilegivel_borrado"):
        lidos[alvo] = CampoGravado(status=StatusLeitura.ILEGIVEL, rotulo_visto=campos[alvo].rotulo)
    elif comportamento == "duvidoso":
        lidos[alvo] = lidos[alvo].model_copy(
            update={"status": StatusLeitura.PARCIAL, "texto_literal": impresso[:-1] + "?"}
        )
    elif comportamento == "digito_trocado":
        lidos[alvo] = lidos[alvo].model_copy(update={"texto_literal": _trocar_digito(impresso)})
    elif comportamento == "uf_da_naturalidade":
        # O VLM tira a UF de emissão da naturalidade ("CIDADE - RJ"): o OCR vê "RJ", mas a
        # naturalidade não confirma a UF de emissão (decisão 135). Sem releitura gravada.
        lidos[alvo] = lidos[alvo].model_copy(
            update={"texto_literal": campos["naturalidade"].impresso.rsplit(" ", 1)[-1]}
        )
    if comportamento in ("digito_trocado", "duvidoso"):
        releituras[alvo] = ReleituraGravada(
            status=StatusLeitura.LEGIVEL,
            rotulo_visto=campos[alvo].rotulo,
            texto_literal=impresso,
            modelo="gpt-6.1-sol",
            tokens_entrada=900,
            tokens_saida=40,
            latencia_ms=round(700 + rng.random() * 600, 1),
        )
    return lidos, releituras


def _alucinar(
    rng: random.Random,
    definicoes: list[DefinicaoCampo],
    campos: dict[str, _Campo],
    lidos: dict[str, CampoGravado],
    uf: UF,
) -> None:
    """O VLM devolve valor num campo que não existe na imagem."""
    ausentes = [d for d in definicoes if d.nome not in campos]
    if ausentes:
        inventado = rng.choice(ausentes)
        lidos[inventado.nome] = CampoGravado(
            status=StatusLeitura.LEGIVEL, rotulo_visto="", texto_literal=_valor(rng, inventado, uf)
        )


def _confundir_ocr(palavras: list[PalavraGravada], impresso: str) -> list[PalavraGravada]:
    """O OCR lê O no lugar de 0 no valor: a ancoragem tolera em campo numérico."""
    alvo = set(_desenhavel(impresso).split(" "))
    return [
        p.model_copy(update={"texto": p.texto.replace("0", "O")}) if p.texto in alvo else p
        for p in palavras
    ]


# --- Gabarito --------------------------------------------------------------------------------


def _no_gabarito(
    nome: str,
    campos: dict[str, _Campo],
    ilegiveis: set[str],
    caixas: dict[str, tuple[int, int, int, int]],
) -> ValorGabarito:
    if nome in ilegiveis:
        return ValorGabarito(status="ILEGIVEL")
    if nome not in campos:
        return ValorGabarito(status="AUSENTE")
    return ValorGabarito(valor=campos[nome].gabarito, caixa=caixas.get(nome))


def _uf(rng: random.Random, posicao: _Posicao) -> UF:
    if posicao.subtipo not in (Subtipo.RG_ANTIGO, Subtipo.RG_2018_2022):
        return rng.choice(_UFS_SORTEIO)
    sp = rng.random() < 0.5 if posicao.sp is None else posicao.sp
    return UF.SP if sp else rng.choice(_UFS_RG)


def _comportamento_do_item(rng: random.Random, posicao: _Posicao, indice: int) -> str:
    resto = indice % _BLOCO
    if posicao.layout == "rg_frente":
        return "frente"
    if posicao.layout == "ctps_contrato":
        return "contrato"
    if resto == _CORTADO:
        return "cortado"
    if resto == _BORRADO:
        return "ilegivel_borrado"
    if resto == _UF_DA_NATURALIDADE:
        return "uf_da_naturalidade"
    return _comportamento(rng)


def gerar(
    saida: Path, quantidade: int = 48, semente: int = 7, fracao_holdout: float = 0.2
) -> list[ItemGabarito]:
    """Gera `saida/imagens/*.png`, `saida/manifesto.jsonl` e `saida/gravacoes/*.json`.
    The recordings also cover the erased-field variants of a default `avaliar` run.

    Determinístico: a mesma semente gera os mesmos bytes, em qualquer processo."""
    rng = random.Random(semente)  # noqa: S311 - dados sintéticos, não criptografia
    dir_imagens = saida / "imagens"
    dir_gravacoes = saida / "gravacoes"
    dir_imagens.mkdir(parents=True, exist_ok=True)
    itens: list[ItemGabarito] = []
    gravadas: dict[str, Gravacao] = {}  # by `arquivo`

    for indice in range(quantidade):
        posicao = _CICLO[indice % len(_CICLO)]
        subtipo = posicao.subtipo
        tipo = next(t for t, subs in SUBTIPOS_POR_TIPO.items() if subtipo in subs)
        uf = _uf(rng, posicao)
        qualidade: Qualidade = rng.choice(_QUALIDADES_SORTEIO)
        definicoes = list(campos_do_subtipo(subtipo))[:16]
        comportamento = _comportamento_do_item(rng, posicao, indice)
        if comportamento == "cortado":
            qualidade = "foto"  # a foto do cartão em cima da mesa

        campos = _campos(rng, posicao, definicoes, uf, indice, comportamento)
        alvo = (
            "uf_emissao"
            if comportamento == "uf_da_naturalidade"
            else _alvo(rng, comportamento, definicoes, campos)
        )
        sem_ausente = all(d.nome in campos for d in definicoes)
        if (alvo is None and comportamento in ("digito_trocado", "ocr_confusao")) or (
            comportamento == "alucina_ausente" and sem_ausente
        ):
            comportamento = "exato"  # não há onde: a origem diz o que a leitura gravada faz

        tela = _desenhar(rng, posicao, definicoes, campos, indice, comportamento == "cortado")
        ilegiveis: set[str] = set()
        if comportamento == "ilegivel_borrado" and alvo is not None:
            _borrar(tela, alvo)
            ilegiveis.add(alvo)
        imagem = _capturar(tela.imagem, qualidade, (semente, indice))
        buffer = io.BytesIO()
        imagem.save(buffer, format="PNG")
        conteudo = buffer.getvalue()
        sha = hashlib.sha256(conteudo).hexdigest()
        arquivo = f"imagens/sint_{indice:04d}_{subtipo.value.lower()}.png"
        (saida / arquivo).write_bytes(conteudo)

        campos_gabarito = {
            d.nome: _no_gabarito(d.nome, campos, ilegiveis, tela.caixas) for d in definicoes
        }

        lidos, releituras = _leituras(rng, comportamento, alvo, definicoes, campos)
        palavras = tela.palavras
        if comportamento == "alucina_ausente":
            _alucinar(rng, definicoes, campos, lidos, uf)
        elif comportamento == "ocr_confusao" and alvo is not None:
            palavras = _confundir_ocr(palavras, campos[alvo].impresso)

        gravacao = Gravacao(
            leitura_visual=LeituraVisualGravada(
                tipo_documento_detectado=tipo,
                subtipo=subtipo,
                uf=uf,
                lado=posicao.lado,
                qualidade_captura=_QUALIDADE_CAPTURA[qualidade],
                campos=lidos,
                tokens_entrada=3420,
                tokens_saida=600,
                # Desenho em duas etapas: classificação com a mesma imagem e prompt curto.
                classificacao_tokens_entrada=2300,
                classificacao_tokens_saida=60,
                classificacao_latencia_ms=round(500 + rng.random() * 400, 1),
                latencia_ms=round(900 + rng.random() * 1400, 1),
            ),
            leitura_texto=LeituraTextoGravada(
                palavras=palavras, latencia_ms=round(300 + rng.random() * 500, 1)
            ),
            caixas=tela.caixas,
            releituras=releituras,
        )
        gravacoes.salvar(dir_gravacoes, sha, gravacao)
        gravadas[arquivo] = gravacao
        itens.append(
            ItemGabarito(
                arquivo=arquivo,
                sha256=sha,
                tipo_documento=tipo,
                subtipo=subtipo,
                uf=uf,
                lado=posicao.lado,
                qualidade=qualidade,
                campos=campos_gabarito,
                origem=f"sintetico:{comportamento}",
            )
        )

    itens = atribuir_particoes(itens, fracao_holdout)
    escrever_manifesto(saida / "manifesto.jsonl", itens)
    _gravar_variantes(saida, itens, gravadas)
    return itens


def _gravar_variantes(
    saida: Path, itens: list[ItemGabarito], gravadas: dict[str, Gravacao]
) -> None:
    """Records a correct reader for every erased-field variant that `avaliar` can generate,
    so the fakes read the variant instead of refusing it with NENHUM_DOCUMENTO. Same
    generation as `avaliar`, so the sha256 match; the variant images themselves are thrown
    away (`avaliar` makes them again). Every critical field is recorded: the fields are taken
    in hash order, so any `campos_por_item` (and any subset of methods) picks a subset of
    these variants."""
    with tempfile.TemporaryDirectory() as temporario:
        variantes = asyncio.run(
            campo_apagado.gerar_variantes(
                itens,
                saida,
                Path(temporario),
                campo_apagado.METODOS,
                None,
                None,
            )
        )
    for variante in variantes.itens:
        assert variante.variante_de is not None
        gravacao = campo_apagado.gravacao_da_variante(
            gravadas[variante.variante_de], variantes.apagamentos[variante.arquivo]
        )
        gravacoes.salvar(saida / "gravacoes", variante.sha256, gravacao)
