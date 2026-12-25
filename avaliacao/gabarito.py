"""Manifesto do gabarito (JSONL, uma linha por imagem).

Exemplo de linha:
    {"arquivo": "rg/0001_verso.jpg", "sha256": "…", "tipo_documento": "IDENTITY_DOCUMENT",
     "subtipo": "RG_ANTIGO", "uf": "SP", "lado": "VERSO", "qualidade": "foto",
     "particao": "ajuste",
     "campos": {"cpf": {"valor": "12345678909", "caixa": [10, 20, 200, 30]},
                "data_expedicao": {"status": "ILEGIVEL"}}}

- `arquivo` é relativo ao diretório do manifesto.
- `valor` é o valor conferido; é comparado com `valor_normalizado` depois de passar pelo
  mesmo normalizador do campo (então `123.456.789-09` e `12345678909` são equivalentes).
- `status` AUSENTE ou ILEGIVEL: qualquer valor devolvido nesse campo é alucinação.
- `caixa` (x, y, largura, altura, em pixels da imagem com orientação EXIF aplicada) é
  opcional; serve ao teste do campo apagado.
- `particao` é atribuída uma única vez (`gabarito particionar`) e nunca muda.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from app.api.contrato import UF, Lado, Subtipo, TipoDocumento
from app.schemas.campos import (
    CAMPOS_POR_SUBTIPO,
    SUBTIPOS_POR_TIPO,
    campos_do_subtipo,
    definicao,
    nomes_criticos,
)

Qualidade = Literal["foto", "xerox", "print"]
Particao = Literal["ajuste", "holdout"]
QUALIDADES: tuple[Qualidade, ...] = ("foto", "xerox", "print")


# A ValidationError of these models never quotes the values it got (invariant 10):
# hide_input_in_errors drops the input, and no validator message names a value or a key of
# `campos`. Pydantic reads the setting from the model validated, so both models need it:
# the CSV importer and the review import validate ValorGabarito on its own.
class ValorGabarito(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    valor: str | None = None
    status: Literal["LEGIVEL", "AUSENTE", "ILEGIVEL"] = "LEGIVEL"
    caixa: tuple[int, int, int, int] | None = None

    @model_validator(mode="after")
    def _coerente(self) -> Self:
        if self.status == "LEGIVEL" and not (self.valor and self.valor.strip()):
            raise ValueError("campo LEGIVEL precisa de valor conferido")
        if self.status != "LEGIVEL" and self.valor is not None:
            raise ValueError(f"campo {self.status} não pode ter valor")
        return self

    @property
    def tem_valor(self) -> bool:
        return self.status == "LEGIVEL"


class ItemGabarito(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    arquivo: str
    sha256: str
    tipo_documento: TipoDocumento
    subtipo: Subtipo
    uf: UF
    lado: Lado
    qualidade: Qualidade
    particao: Particao | None = None
    campos: dict[str, ValorGabarito]
    origem: str | None = None
    # Preenchidos só nas variantes geradas pelo teste do campo apagado.
    variante_de: str | None = None
    campo_apagado: str | None = None

    @model_validator(mode="after")
    def _coerente(self) -> Self:
        if self.subtipo not in SUBTIPOS_POR_TIPO[self.tipo_documento]:
            raise ValueError(f"subtipo {self.subtipo} não pertence a {self.tipo_documento}")
        desconhecidos = [n for n in self.campos if definicao(self.subtipo, n) is None]
        if desconhecidos:
            # Counted, not listed: a key of `campos` is data too.
            raise ValueError(f"{len(desconhecidos)} campos fora do subtipo {self.subtipo}")
        return self

    @property
    def estrato(self) -> tuple[str, str, str]:
        return (self.subtipo.value, self.uf.value, self.qualidade)

    def campos_criticos(self) -> list[str]:
        return [d.nome for d in campos_do_subtipo(self.subtipo) if d.critico]


def sha256_arquivo(caminho: Path) -> str:
    h = hashlib.sha256()
    with caminho.open("rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


class ManifestoInvalido(ValueError):
    """A manifest line that does not validate. The message names the file, the line and,
    for each problem, the field path and the pydantic error type; never the input value
    nor pydantic's message text, which can quote it (invariant 10)."""

    def __init__(self, arquivo: str, linha: int, problemas: Sequence[str]) -> None:
        self.arquivo = arquivo
        self.linha = linha
        self.problemas = tuple(problemas)
        super().__init__(f"{arquivo}:{linha}: {'; '.join(self.problemas)}")


def _nomes_conhecidos(modelos: Iterable[type[BaseModel]]) -> frozenset[str]:
    nomes = {nome for modelo in modelos for nome in modelo.model_fields}
    campos = {d.nome for definicoes in CAMPOS_POR_SUBTIPO.values() for d in definicoes}
    return frozenset(nomes | campos)


def problemas_de_validacao(erro: ValidationError, *modelos: type[BaseModel]) -> list[str]:
    """`<path>: <type>` for each error of a validation of `modelos` (the model validated and
    the models nested in it). A path segment that is neither one of their field names nor a
    field name of a subtype (a key of `campos`, an unknown key) comes from the input itself
    and shows as `?`. Never the input value nor pydantic's message text (invariant 10)."""
    conhecidos = _nomes_conhecidos(modelos)
    problemas: list[str] = []
    for detalhe in erro.errors(include_url=False, include_context=False, include_input=False):
        partes = [str(p) if isinstance(p, int) or p in conhecidos else "?" for p in detalhe["loc"]]
        local = ".".join(partes)
        problemas.append(f"{local}: {detalhe['type']}" if local else detalhe["type"])
    return list(dict.fromkeys(problemas))


def ler_manifesto(caminho: Path) -> list[ItemGabarito]:
    itens: list[ItemGabarito] = []
    # Bytes, decoded by pydantic: a line that is not UTF-8 is one more invalid line
    # (json_invalid), with its number, instead of a UnicodeDecodeError from the buffer.
    with caminho.open("rb") as arquivo:
        for numero, linha in enumerate(arquivo, start=1):
            # Decoded only to test for blank: bytes.strip() keeps Unicode spaces (NBSP).
            if not linha.decode("utf-8", "replace").strip():
                continue
            try:
                itens.append(ItemGabarito.model_validate_json(linha))
                continue
            except ValidationError as erro:
                problemas = problemas_de_validacao(erro, ItemGabarito, ValorGabarito)
            # Raised outside the `except` block, so the ValidationError (which quotes the
            # values) is not even the hidden __context__ of this error.
            raise ManifestoInvalido(caminho.name, numero, problemas)
    return itens


def escrever_manifesto(caminho: Path, itens: Iterable[ItemGabarito]) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_suffix(caminho.suffix + ".tmp")
    with temporario.open("w", encoding="utf-8") as arquivo:
        for item in itens:
            dados = item.model_dump(mode="json", exclude_none=True)
            arquivo.write(json.dumps(dados, ensure_ascii=False, sort_keys=True) + "\n")
    temporario.replace(caminho)


def verificar_arquivos(diretorio: Path, itens: Iterable[ItemGabarito]) -> list[str]:
    """Confere existência, hash e duplicidade de cada arquivo. Devolve a lista de problemas."""
    problemas: list[str] = []
    vistos: dict[str, str] = {}
    for item in itens:
        if item.sha256 in vistos:
            problemas.append(f"{item.arquivo}: mesma imagem que {vistos[item.sha256]}")
        vistos.setdefault(item.sha256, item.arquivo)
        caminho = diretorio / item.arquivo
        if not caminho.is_file():
            problemas.append(f"{item.arquivo}: arquivo não encontrado")
        elif sha256_arquivo(caminho) != item.sha256:
            problemas.append(f"{item.arquivo}: sha256 diferente do manifesto")
    return problemas


def verificar_conteudo(itens: Iterable[ItemGabarito]) -> list[str]:
    """Checks what each item holds. Returns the problems, one per field:

    - a critical field of the subtype missing from `campos`: the evaluator only scores the
      fields in `campos`, so a wrong value approved there would go uncounted and the field
      would leave the denominator. `AUSENTE` and `ILEGIVEL` are answers, not blanks;
    - a value the field normaliser rejects (a date reformatted by a spreadsheet, a CPF
      without its leading zero): it is compared as raw text and, apart from an ISO date,
      can never equal a normalised output, so an approved document would count it as an
      escaped error.

    A check and not a model validator, so older manifests and the review flow still load.
    Messages name the file and the field, never the value (invariant 10).
    """
    problemas: list[str] = []
    for item in itens:
        for nome in nomes_criticos(item.subtipo):
            if nome not in item.campos:
                problemas.append(
                    f"{item.arquivo}: campo crítico {nome} vazio "
                    "(preencha o valor, AUSENTE ou ILEGIVEL)"
                )
        for nome, esperado in item.campos.items():
            defn = definicao(item.subtipo, nome)
            assert defn is not None  # guaranteed by ItemGabarito validation
            if esperado.tem_valor and defn.normalizar(esperado.valor) is None:
                problemas.append(
                    f"{item.arquivo}: campo {nome} com valor que o normalizador "
                    f"{defn.tipo_valor.value} recusa"
                )
    return problemas
