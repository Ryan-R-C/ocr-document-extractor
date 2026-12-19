"""Chaves de API: uma por sistema que chama o serviço.

- `uv run chave-api gerar --sistema NOME`: gera uma chave forte, mostra a chave uma única
  vez e a entrada para `API_CHAVES`, só com o hash. O serviço não guarda a chave: perdida,
  gere outra e troque o hash.
- `uv run chave-api local [--env .env] [--arquivo .chave-api-local]` (o `make setup` roda):
  se o `.env` não tem nenhuma chave, cria a do sistema `local`, grava o hash em `API_CHAVES`
  no `.env` e a chave no arquivo indicado (fora do git, só o dono lê). Já havendo chave, não
  mexe em nada.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from app.api.autenticacao import HEADER, gerar_chave, hash_chave
from app.config import NOME_SISTEMA

VARIAVEL = "API_CHAVES"
SISTEMA_LOCAL = "local"
ARQUIVO_LOCAL = ".chave-api-local"


def _entrada(sistema: str, hash_hex: str) -> str:
    return json.dumps({sistema: hash_hex}, separators=(",", ":"))


def gerar(sistema: str) -> int:
    if not NOME_SISTEMA.match(sistema):
        print(
            "Nome de sistema inválido: de 1 a 64 caracteres entre letras, dígitos, '.', '_' e "
            "'-', começando por letra ou dígito.",
            file=sys.stderr,
        )
        return 2
    chave = gerar_chave()
    hash_hex = hash_chave(chave)
    print(f"Chave de API do sistema {sistema!r} (aparece só agora; guarde no cofre do sistema")
    print(f"que chama o serviço e envie no header {HEADER}):")
    print()
    print(f"  {chave}")
    print()
    print(f"Entrada para {VARIAVEL} (só o hash; junte às entradas que já existem):")
    print()
    print(f'  "{sistema}": "{hash_hex}"')
    print()
    print("Se for o único sistema:")
    print()
    print(f"  {VARIAVEL}={_entrada(sistema, hash_hex)}")
    print()
    print("Trocar a chave de um sistema sem queda (decisão 162): ponha o hash novo junto do")
    print(f'antigo, numa lista ("{sistema}": ["<hash novo>", "<hash antigo>"]), reinicie todas as')
    print("instâncias, troque a chave no sistema que chama o serviço e depois tire o hash antigo")
    print("e reinicie de novo. Chave vazada: tire o hash dela e reinicie todas as instâncias.")
    return 0


def _ler_chaves(linha: str) -> dict[str, object] | None:
    """Entradas de `API_CHAVES=...`; None quando o valor não é um objeto JSON."""
    valor = linha.split("=", 1)[1].strip()
    if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in "'\"":
        valor = valor[1:-1]
    if not valor:
        return {}
    try:
        dados = json.loads(valor)
    except ValueError:
        return None
    return dados if isinstance(dados, dict) else None


def _gravar_privado(caminho: Path, conteudo: str) -> None:
    """Arquivo novo (ou truncado) legível só pelo dono."""
    descritor = os.open(caminho, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descritor, "w", encoding="utf-8") as arquivo:
        arquivo.write(conteudo)
    os.chmod(caminho, 0o600)


def local(env: Path, arquivo: Path) -> int:
    if not env.is_file():
        print(f"{env} não existe: rode `make setup` (copia o .env.example).", file=sys.stderr)
        return 2
    linhas = env.read_text(encoding="utf-8").splitlines(keepends=True)
    indices = [i for i, linha in enumerate(linhas) if linha.startswith(f"{VARIAVEL}=")]
    if len(indices) > 1:
        print(f"{env} tem mais de uma linha {VARIAVEL}=; deixe uma só.", file=sys.stderr)
        return 2
    if indices:
        existentes = _ler_chaves(linhas[indices[0]])
        if existentes is None:
            print(
                f"{VARIAVEL} no {env} não é um objeto JSON; corrija à mão "
                f'(ex.: {VARIAVEL}={{"sistema":"<sha256>"}}).',
                file=sys.stderr,
            )
            return 2
        if existentes:
            print(f"{VARIAVEL} no {env} já tem {len(existentes)} sistema(s); nada a fazer.")
            if arquivo.is_file():
                print(f"Chave local (se for a do sistema {SISTEMA_LOCAL!r}): {arquivo}")
            return 0

    chave = gerar_chave()
    _gravar_privado(arquivo, chave + "\n")
    nova = f"{VARIAVEL}={_entrada(SISTEMA_LOCAL, hash_chave(chave))}\n"
    if indices:
        linhas[indices[0]] = nova
    else:
        if linhas and not linhas[-1].endswith("\n"):
            linhas[-1] += "\n"
        linhas.append(nova)
    env.write_text("".join(linhas), encoding="utf-8")
    print(
        f"Chave de API do sistema {SISTEMA_LOCAL!r} gravada em {arquivo} (só para uso local; "
        "nunca versione)."
    )
    print(f"O hash foi para {VARIAVEL} no {env}. Exemplo:")
    print(f'  curl -H "{HEADER}: $(cat {arquivo})" http://localhost:8000/v1/extracoes/<id>')
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="chave-api", description="Gera chaves de API (uma por sistema que chama)."
    )
    sub = parser.add_subparsers(dest="comando", required=True)
    p_gerar = sub.add_parser("gerar", help="gera a chave de um sistema e a entrada com o hash")
    p_gerar.add_argument("--sistema", required=True, help="nome do sistema que chama a API")
    p_local = sub.add_parser(
        "local", help="cria a chave do sistema 'local' no .env, se ainda não houver chave"
    )
    p_local.add_argument("--env", type=Path, default=Path(".env"))
    p_local.add_argument("--arquivo", type=Path, default=Path(ARQUIVO_LOCAL))
    args = parser.parse_args(argv)
    if args.comando == "gerar":
        return gerar(args.sistema)
    return local(args.env, args.arquivo)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
