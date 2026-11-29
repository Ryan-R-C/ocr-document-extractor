"""Por que cada documento não foi aprovado e onde a ancoragem falha, sem novas chamadas.

O relatório dizia só quantos documentos foram para revisão; descobrir o motivo exigia rodar
a esteira de novo, com custo de API. Aqui o motivo sai do rastro que a esteira já guardou.

- `registrar` (chamada pelo executor, um documento por vez): para cada documento que não
  saiu APROVADO, guarda
  - REVISAO: cada campo crítico com bloqueio em `Decisao.bloqueios`, com o status de leitura
    que entrou na decisão, a ancoragem (status e `detalhe` antes da releitura, e a efetiva),
    a validação (status, motivos e ids das regras que não deram VALIDO) e a releitura:
    - EXECUTADA: o disparo e a concordância (`3_DE_3`, `2_DE_3`, `2_DE_2` ou
      `sem_concordancia`), com as leituras que concordaram;
    - NAO_EXECUTADA: pedida, mas pulada (`sem_caixa`, `erro_provider:…`);
    - NAO_DISPARADA: o plano não pediu, porque o campo não foi lido (`sem_leitura`) ou
      porque nada a dispara (`sem_disparo`: lido, ancorado e sem dígito verificador
      inválido; o bloqueio vem das regras);
  - 422 e erros: os motivos (código e campo).
- `calcular`: os documentos acima e dois agregados, para calibrar a decisão e a ancoragem:
  - por campo crítico, quantos documentos em revisão ele bloqueou e quantas vezes cada
    motivo de bloqueio apareceu;
  - nos campos críticos impressos lidos pelo VLM (os mesmos da taxa de ancoragem dos
    críticos), quantos de cada `detalhe` de ancoragem antes da releitura (exato,
    sem_rotulo, fora_da_regiao, deduzido:…, nao_encontrado…), no geral, por subtipo (a
    região de ancoragem é configurada por subtipo) e por campo.

As variantes do campo apagado ficam fora, como nas métricas gerais. O registro é separado de
`metricas.registrar` porque o recálculo das opções (`redecisao.py`) reaproveita o rastro da
rodada e herdaria os bloqueios dela. A seção do Markdown fica em `relatorio_nao_aprovados.py`.

Invariante 10: só ids (sha256 curto), nomes de campo, status e códigos. Nunca o valor lido
nem o do gabarito.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from app.api.contrato import StatusLeitura, StatusValidacao
from app.core.ancoragem import StatusAncoragem
from app.core.decisao import CampoPreparado
from app.core.pipeline import Rastro, ResultadoPipeline
from app.core.releitura import ResultadoReleitura
from avaliacao import metricas
from avaliacao.gabarito import ItemGabarito

EXECUTADA = "EXECUTADA"
NAO_EXECUTADA = "NAO_EXECUTADA"
NAO_DISPARADA = "NAO_DISPARADA"
SEM_LEITURA = "sem_leitura"
SEM_DISPARO = "sem_disparo"
SEM_CONCORDANCIA = "sem_concordancia"

_ORDEM_DESFECHO = {"REVISAO": 0, "RECUSADO": 1, "ERRO_PROVIDER": 2, "ERRO_REQUISICAO": 3}


@dataclass(frozen=True)
class CampoBloqueado:
    campo: str
    bloqueios: tuple[str, ...]  # razões de `Decisao.bloqueios`
    leitura: str | None  # status de leitura que entrou na decisão (depois da releitura)
    ancoragem: str | None  # antes da releitura
    ancoragem_detalhe: str | None
    ancoragem_efetiva: str | None  # ANCORADO quando o OCR confirmou o valor da releitura
    validacao: str | None
    motivos_validacao: tuple[str, ...]
    regras: tuple[str, ...]  # ids das regras do campo que não deram VALIDO
    releitura: str  # EXECUTADA | NAO_EXECUTADA | NAO_DISPARADA
    releitura_disparo: str | None
    releitura_resultado: str | None
    releitura_concordantes: tuple[str, ...] = ()


@dataclass(frozen=True)
class DocumentoNaoAprovado:
    id: str  # sha256 curto do arquivo, o mesmo dos piores casos
    subtipo: str
    subtipo_previsto: str | None
    uf: str
    lado: str
    qualidade: str
    variante: bool
    desfecho: str  # REVISAO | RECUSADO | ERRO_PROVIDER | ERRO_REQUISICAO
    motivos: tuple[tuple[str, str | None], ...]  # (código, campo) do 422 ou do erro
    campos: tuple[CampoBloqueado, ...] = ()


def _releitura(
    rel: ResultadoReleitura | None, prep: CampoPreparado | None
) -> tuple[str, str | None, str | None, tuple[str, ...]]:
    """(estado, disparo, resultado, leituras concordantes) da releitura de um campo."""
    if rel is None:
        # Sem releitura no rastro, o campo é o mesmo que o plano viu (aplicar_releituras só
        # muda os relidos): não lido, ou lido sem nada que dispare a releitura.
        lido = (
            prep is not None
            and prep.valor is not None
            and prep.status_leitura in (StatusLeitura.LEGIVEL, StatusLeitura.PARCIAL)
        )
        return NAO_DISPARADA, None, SEM_DISPARO if lido else SEM_LEITURA, ()
    disparo = rel.disparo.value if rel.disparo else None
    if not rel.executada:
        return NAO_EXECUTADA, disparo, rel.motivo_nao_executada, ()
    return EXECUTADA, disparo, rel.concordancia or SEM_CONCORDANCIA, rel.leituras_concordantes


def _campo(nome: str, razoes: Sequence[str], rastro: Rastro) -> CampoBloqueado:
    prep = rastro.preparados.get(nome)
    anc = rastro.ancoragens.get(nome)
    rel = rastro.releituras.get(nome)
    efetiva = anc.status.value if anc else None
    if rel is not None and rel.ocr_concorda:
        efetiva = StatusAncoragem.ANCORADO.value
    status_validacao: StatusValidacao | None = None
    motivos: tuple[str, ...] = ()
    regras: tuple[str, ...] = ()
    if (validacao := rastro.validacao) is not None:
        status_validacao = validacao.por_campo.get(nome)
        motivos = tuple(m.value for m in validacao.motivos.get(nome, []))
        regras = tuple(
            dict.fromkeys(
                r.id
                for r in validacao.regras_aplicadas
                if r.campo == nome and r.resultado is not StatusValidacao.VALIDO
            )
        )
    estado, disparo, resultado, concordantes = _releitura(rel, prep)
    return CampoBloqueado(
        campo=nome,
        bloqueios=tuple(razoes),
        leitura=prep.status_leitura.value if prep else None,
        ancoragem=anc.status.value if anc else None,
        ancoragem_detalhe=(anc.detalhe or None) if anc else None,
        ancoragem_efetiva=efetiva,
        validacao=status_validacao.value if status_validacao else None,
        motivos_validacao=motivos,
        regras=regras,
        releitura=estado,
        releitura_disparo=disparo,
        releitura_resultado=resultado,
        releitura_concordantes=tuple(concordantes),
    )


def registrar(
    registros: metricas.Registros, item: ItemGabarito, resultado: ResultadoPipeline
) -> None:
    desfecho, _ = metricas._desfecho(resultado)
    if desfecho == "APROVADO":
        return
    rastro = resultado.rastro
    classificacao = rastro.leitura_visual or rastro.classificacao
    decisao = rastro.decisao if resultado.resposta is not None else None
    campos = (
        tuple(_campo(nome, razoes, rastro) for nome, razoes in decisao.bloqueios.items() if razoes)
        if decisao is not None
        else ()
    )
    registros.nao_aprovados.append(
        DocumentoNaoAprovado(
            id=item.sha256[:12],
            subtipo=item.subtipo.value,
            subtipo_previsto=classificacao.subtipo.value if classificacao else None,
            uf=item.uf.value,
            lado=item.lado.value,
            qualidade=item.qualidade,
            variante=item.variante_de is not None,
            desfecho=desfecho,
            motivos=tuple((m.codigo.value, m.campo) for m in resultado.falha.motivos)
            if resultado.falha is not None
            else (),
            campos=campos,
        )
    )


# --- Cálculo ------------------------------------------------------------------------------------


def _json_campo(c: CampoBloqueado) -> dict[str, Any]:
    return {
        "campo": c.campo,
        "bloqueios": list(c.bloqueios),
        "leitura": c.leitura,
        "ancoragem": c.ancoragem,
        "ancoragem_detalhe": c.ancoragem_detalhe,
        "ancoragem_efetiva": c.ancoragem_efetiva,
        "validacao": c.validacao,
        "motivos_validacao": list(c.motivos_validacao),
        "regras": list(c.regras),
        "releitura": c.releitura,
        "releitura_disparo": c.releitura_disparo,
        "releitura_resultado": c.releitura_resultado,
        "releitura_concordantes": list(c.releitura_concordantes),
    }


def _json_documento(d: DocumentoNaoAprovado) -> dict[str, Any]:
    return {
        "id": d.id,
        "subtipo": d.subtipo,
        "subtipo_previsto": d.subtipo_previsto,
        "uf": d.uf,
        "lado": d.lado,
        "qualidade": d.qualidade,
        "desfecho": d.desfecho,
        "motivos": [{"codigo": codigo, "campo": campo} for codigo, campo in d.motivos],
        "campos": [_json_campo(c) for c in d.campos],
    }


def _motivos_bloqueio(docs: Sequence[DocumentoNaoAprovado]) -> dict[str, Any]:
    """Por campo crítico: documentos em revisão que ele bloqueou e contagem de cada motivo."""
    revisao = [d for d in docs if d.desfecho == "REVISAO"]
    documentos: Counter[str] = Counter()
    por_campo: defaultdict[str, Counter[str]] = defaultdict(Counter)
    total: Counter[str] = Counter()
    for d in revisao:
        for c in d.campos:
            documentos[c.campo] += 1
            por_campo[c.campo].update(c.bloqueios)
            total.update(c.bloqueios)
    return {
        "documentos_em_revisao": len(revisao),
        "por_campo": {
            campo: {"documentos": n, "motivos": dict(sorted(por_campo[campo].items()))}
            for campo, n in sorted(documentos.items())
        },
        "total": dict(sorted(total.items())),
    }


def _contar(itens: Iterable[metricas.RegistroCampo]) -> dict[str, int]:
    return dict(sorted(Counter(c.ancoragem_detalhe or "sem_detalhe" for c in itens).items()))


def _ancoragem_detalhe(campos: Sequence[metricas.RegistroCampo]) -> dict[str, Any]:
    """`detalhe` da ancoragem, antes da releitura, nos críticos impressos lidos pelo VLM."""
    lidos = [c for c in campos if c.critico and c.lido_vlm and not c.manuscrito and c.ancoragem]
    por_subtipo: defaultdict[str, list[metricas.RegistroCampo]] = defaultdict(list)
    por_campo: defaultdict[str, list[metricas.RegistroCampo]] = defaultdict(list)
    for c in lidos:
        por_subtipo[c.subtipo].append(c)
        por_campo[c.campo].append(c)
    return {
        "campos_criticos_lidos": len(lidos),
        "total": _contar(lidos),
        "por_subtipo": {s: _contar(cs) for s, cs in sorted(por_subtipo.items())},
        "por_campo": {n: _contar(cs) for n, cs in sorted(por_campo.items())},
    }


def calcular(
    docs: Sequence[DocumentoNaoAprovado], campos: Sequence[metricas.RegistroCampo]
) -> dict[str, Any]:
    """Chaves `nao_aprovados`, `motivos_bloqueio` e `ancoragem_detalhe` de
    `metricas.calcular`. `campos` são os registros de campo sem as variantes."""
    originais = sorted(
        (d for d in docs if not d.variante),
        key=lambda d: (_ORDEM_DESFECHO.get(d.desfecho, len(_ORDEM_DESFECHO)), d.id),
    )
    return {
        "nao_aprovados": [_json_documento(d) for d in originais],
        "motivos_bloqueio": _motivos_bloqueio(originais),
        "ancoragem_detalhe": _ancoragem_detalhe(campos),
    }
