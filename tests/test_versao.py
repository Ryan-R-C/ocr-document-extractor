"""`versao_pipeline`: each input that changes the result must change the version.

The version is part of the cache key (`app/servico.py`), so two configurations that can
produce different results for the same image must never share a version.
"""

from __future__ import annotations

from typing import Any

from app.config import Settings
from app.core import ancoragem
from app.core.versao import VERSAO_SERVICO, versao_pipeline
from app.prompts import hash_prompts
from app.regras.motor import VERSAO_REGRAS
from app.schemas.campos import VERSAO_SCHEMAS


def _settings(**valores: Any) -> Settings:
    return Settings(_env_file=None, **valores)


def test_versao_descreve_a_configuracao() -> None:
    s = _settings()
    partes = versao_pipeline(s).split("+")
    assert partes[0] == VERSAO_SERVICO
    assert f"{s.leitor_visual_provider}:{s.leitor_visual_modelo}" in partes
    assert f"escalada:{s.leitor_visual_modelo_escalada}" in partes
    assert f"ocr:{s.leitor_texto_provider}" in partes
    assert f"prompt:{hash_prompts()}" in partes
    assert f"schemas:{VERSAO_SCHEMAS}" in partes
    assert f"regras:{VERSAO_REGRAS}" in partes
    assert f"ancoragem:{ancoragem.VERSAO_ANCORAGEM}/{s.ancoragem_rotulo_visto}" in partes


def test_versao_usa_o_que_de_fato_rodou() -> None:
    s = _settings()
    versao = versao_pipeline(
        s, provider_visual="outro", modelo_visual="modelo-x", provider_texto="ocr-y"
    )
    assert "outro:modelo-x" in versao.split("+")
    assert "ocr:ocr-y" in versao.split("+")
    assert f"{s.leitor_visual_provider}:{s.leitor_visual_modelo}" not in versao.split("+")


def test_modelo_de_classificacao_so_conta_no_desenho_em_duas_etapas() -> None:
    unico = versao_pipeline(_settings(leitor_visual_desenho="unico"))
    duas = versao_pipeline(
        _settings(leitor_visual_desenho="duas_etapas", leitor_visual_modelo_classificacao="m-c")
    )
    assert "desenho:unico" in unico.split("+")
    assert "desenho:duas_etapas/m-c" in duas.split("+")


def test_esforco_omitido_aparece_como_padrao() -> None:
    s = _settings(
        leitor_visual_esforco_raciocinio=None, leitor_visual_esforco_raciocinio_escalada="high"
    )
    assert "raciocinio:padrao/high" in versao_pipeline(s).split("+")


def test_cada_parametro_de_leitura_muda_a_versao() -> None:
    base = versao_pipeline(_settings())
    variacoes: dict[str, Any] = {
        "leitor_visual_modelo": "outro-modelo",
        "leitor_visual_modelo_escalada": "outra-escalada",
        "leitor_visual_desenho": "duas_etapas",
        "leitor_visual_esforco_raciocinio": "high",
        "leitor_visual_esforco_raciocinio_escalada": "max",
        "leitor_texto_provider": "fake",
        "ancoragem_rotulo_visto": "so_definicao",
        # The image detail sent to the visual reader changes what the model sees.
        "leitor_visual_detalhe": "low",
    }
    for campo, valor in variacoes.items():
        assert versao_pipeline(_settings(**{campo: valor})) != base, campo
