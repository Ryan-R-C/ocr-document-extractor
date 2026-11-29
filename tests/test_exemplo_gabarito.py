"""O exemplo de gabarito em docs/exemplos/exemplo-gabarito continua importável e igual ao manifesto."""

from __future__ import annotations

from pathlib import Path

from app.schemas.campos import definicao
from avaliacao import sintetico
from avaliacao.gabarito import escrever_manifesto, ler_manifesto, verificar_arquivos
from avaliacao.importador import importar_csv
from avaliacao.particao import atribuir_particoes

EXEMPLO = Path(__file__).resolve().parents[1] / "docs" / "exemplos" / "exemplo-gabarito"


def test_exemplo_de_gabarito_importa_e_bate_com_o_manifesto(tmp_path: Path) -> None:
    # Mesmos parâmetros do `make gabarito-sintetico`: as imagens são determinísticas, byte a
    # byte, então o sha256 do manifesto do exemplo também é conferido.
    sintetico.gerar(tmp_path)
    itens, problemas = importar_csv(EXEMPLO / "gabarito-exemplo.csv", tmp_path)
    assert problemas == []
    assert len(itens) == 13

    manifesto = tmp_path / "manifesto-exemplo.jsonl"
    escrever_manifesto(manifesto, atribuir_particoes(itens))
    assert verificar_arquivos(tmp_path, ler_manifesto(manifesto)) == []
    assert ler_manifesto(manifesto) == ler_manifesto(EXEMPLO / "manifesto-exemplo.jsonl")

    # Todo campo preenchido pertence ao subtipo da linha.
    for item in itens:
        for nome in item.campos:
            definicao(item.subtipo, nome)
    # O exemplo cobre todos os subtipos, um campo ILEGIVEL e o órgão deduzido do RG antigo.
    assert {i.subtipo.value for i in itens} == {
        "RG_ANTIGO",
        "RG_2018_2022",
        "CIN",
        "CNH",
        "CPF_CARTAO",
        "CPF_COMPROVANTE",
        "CPF_DIGITAL",
        "CTPS_FISICA",
        "CTPS_DIGITAL",
    }
    assert any(v.status == "ILEGIVEL" for i in itens for v in i.campos.values())
    assert any(
        i.subtipo.value == "RG_ANTIGO"
        and i.lado.value == "VERSO"
        and i.campos["orgao_emissor"].valor == f"SSP/{i.uf.value}"
        for i in itens
    )
