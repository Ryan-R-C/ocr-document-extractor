"""Linha de comando do avaliador e do gabarito.

avaliar --config <arquivo.toml> --particao <ajuste|holdout> [--modo padrao|batch|flex]
        [--estimar] [--base relatorio.json] [--taxa-releitura N] [--orcamento-brl R$]
        [--gabarito manifesto.jsonl]

gabarito sintetico    --saida DIR [--quantidade N] [--semente S]
gabarito modelo       --saida DIR   (modelos em branco, um CSV por subtipo)
gabarito importar-csv --csv ARQ|DIR [--csv …] --imagens DIR --saida MANIFESTO [--remover-ausentes]
gabarito particionar  --manifesto ARQ [--fracao 0.2]
gabarito validar      --manifesto ARQ
gabarito estratificar --manifesto ARQ --saida DIR [--minimo 5]
gabarito apagar-campos --manifesto ARQ --saida DIR [--metodo borrar --metodo apagar]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from app.logs import configurar_logs
from app.providers.interfaces import ModoChamada


def main_avaliar(argv: list[str] | None = None) -> int:
    from app.config import Settings
    from app.providers.custo import PrecoDesconhecido
    from avaliacao import estimativa
    from avaliacao.executor import ConfigAvaliacao, ModoNaoImplementado, avaliar
    from avaliacao.gabarito import ManifestoInvalido

    parser = argparse.ArgumentParser(prog="avaliar", description="Roda a esteira sobre o gabarito.")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--particao", choices=["ajuste", "holdout"], required=True)
    parser.add_argument("--modo", choices=[m.value for m in ModoChamada], default=None)
    parser.add_argument("--saida", type=Path, default=None)
    parser.add_argument(
        "--estimar",
        action="store_true",
        help="só imprime chamadas, tokens e custo estimados; não chama nenhum provider",
    )
    parser.add_argument(
        "--base", type=Path, default=None, help="relatorio.json de uma rodada com tokens medidos"
    )
    parser.add_argument(
        "--taxa-releitura", type=float, default=None, help="releituras por documento (padrão 0,6)"
    )
    parser.add_argument(
        "--orcamento-brl",
        type=float,
        default=None,
        help="teto da rodada em R$ (sobrescreve a config)",
    )
    parser.add_argument(
        "--gabarito", type=Path, default=None, help="manifesto no lugar do da config"
    )
    args = parser.parse_args(argv)

    configurar_logs("WARNING", json=False)
    config = ConfigAvaliacao.carregar(args.config)
    if args.modo:
        config.modo = ModoChamada(args.modo)
    if args.saida:
        config.saida = args.saida
    if args.gabarito:
        config.gabarito = args.gabarito.resolve()
    if args.base:
        config.estimativa.base = args.base.resolve()
    if args.taxa_releitura is not None:
        if args.taxa_releitura < 0:
            parser.error("--taxa-releitura não pode ser negativa")
        config.estimativa.taxa_releitura = args.taxa_releitura
    if args.orcamento_brl is not None:
        if args.orcamento_brl <= 0:
            parser.error("--orcamento-brl precisa ser positivo")
        config.orcamento_brl = args.orcamento_brl
    if args.estimar:
        try:
            previsto = estimativa.estimar(
                config, args.particao, Settings(**config.settings), config.orcamento_brl
            )
        except (PrecoDesconhecido, ValueError, OSError) as erro:
            print(f"erro: {erro}", file=sys.stderr)
            return 2
        print(previsto.texto())
        return 3 if previsto.cabe_no_orcamento is False else 0
    try:
        relatorio, pasta = asyncio.run(avaliar(config, args.particao))
    except (ModoNaoImplementado, ManifestoInvalido) as erro:
        print(f"erro: {erro}", file=sys.stderr)
        return 2
    except estimativa.OrcamentoInsuficiente as erro:
        print(f"erro: {erro}", file=sys.stderr)
        return 3
    metas = relatorio["metricas"]["metas"]
    print(f"relatório: {pasta / 'relatorio.md'}")
    for nome, meta in metas.items():
        print(f"  {nome}: {meta['valor']} (meta atingida: {meta['atingida']})")
    orcamento = relatorio["execucao"].get("orcamento")
    if orcamento:
        print(
            f"orçamento: R$ {orcamento['custo_medido_brl']:.2f} medido de "
            f"R$ {orcamento['limite_brl']:.2f} (estimativa alta "
            f"R$ {orcamento['estimativa_alta_brl']:.2f})"
        )
        if orcamento["interrompida"]:
            print(
                "erro: rodada interrompida por orçamento; "
                f"{orcamento['documentos_processados']} de {orcamento['documentos_previstos']} "
                "documentos processados",
                file=sys.stderr,
            )
            return 3
    return 0


def main_gabarito(argv: list[str] | None = None) -> int:
    from avaliacao.gabarito import ManifestoInvalido
    from avaliacao.particao import FRACAO_HOLDOUT

    parser = argparse.ArgumentParser(prog="gabarito", description="Ferramentas do gabarito.")
    sub = parser.add_subparsers(dest="comando", required=True)

    p = sub.add_parser("sintetico", help="gera gabarito sintético com gravações para os fakes")
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--quantidade", type=int, default=48)
    p.add_argument("--semente", type=int, default=7)

    p = sub.add_parser("modelo", help="modelos em branco do gabarito, um CSV por subtipo")
    p.add_argument("--saida", type=Path, required=True)

    p = sub.add_parser("importar-csv", help="converte CSV em manifesto (não altera os originais)")
    p.add_argument(
        "--csv",
        type=Path,
        action="append",
        required=True,
        help="CSV ou pasta com CSVs; repita para vários (um por subtipo, por exemplo)",
    )
    p.add_argument("--imagens", type=Path, required=True)
    p.add_argument(
        "--saida",
        type=Path,
        required=True,
        help="manifesto; se já existir, mantém os itens dele e as partições atribuídas",
    )
    p.add_argument(
        "--remover-ausentes",
        action="store_true",
        help="tira do manifesto os itens de um CSV lido agora (pelo nome do arquivo) que não "
        "têm mais linha nele; nada sai se houver problemas",
    )

    p = sub.add_parser("particionar", help="atribui ajuste/holdout aos itens sem partição")
    p.add_argument("--manifesto", type=Path, required=True)
    p.add_argument("--fracao", type=float, default=FRACAO_HOLDOUT)

    p = sub.add_parser("validar", help="confere arquivos, hashes e conteúdo do manifesto")
    p.add_argument("--manifesto", type=Path, required=True)

    p = sub.add_parser("estratificar", help="relatório subtipo × UF × qualidade")
    p.add_argument("--manifesto", type=Path, required=True)
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--minimo", type=int, default=5)

    p = sub.add_parser("apagar-campos", help="gera variantes com campo crítico apagado")
    p.add_argument("--manifesto", type=Path, required=True)
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--metodo", action="append", choices=["borrar", "apagar"])
    p.add_argument(
        "--ocr",
        action="store_true",
        help="sem caixa no gabarito, localiza o valor com o leitor de texto configurado",
    )

    args = parser.parse_args(argv)
    try:
        return _executar_gabarito(args)
    except ManifestoInvalido as erro:
        # Bad input, nothing done; the message carries no value (invariant 10).
        print(f"erro: {erro}", file=sys.stderr)
        return 2


def _executar_gabarito(args: argparse.Namespace) -> int:
    from avaliacao import campo_apagado, estratificacao, sintetico
    from avaliacao.gabarito import (
        ManifestoInvalido,
        Particao,
        escrever_manifesto,
        ler_manifesto,
        verificar_arquivos,
        verificar_conteudo,
    )
    from avaliacao.importador import (
        CsvInvalido,
        csv_de_origem,
        importar_csv,
        mesclar_com_anterior,
    )
    from avaliacao.particao import atribuir_particoes

    if args.comando == "sintetico":
        itens = sintetico.gerar(args.saida, args.quantidade, args.semente)
        print(f"{len(itens)} itens em {args.saida / 'manifesto.jsonl'}")
    elif args.comando == "modelo":
        from avaliacao.modelo_gabarito import gerar as gerar_modelo

        for caminho in gerar_modelo(args.saida):
            print(caminho)
    elif args.comando == "importar-csv":
        arquivos_csv = sorted(
            {
                c
                for entrada in args.csv
                for c in (sorted(entrada.glob("*.csv")) if entrada.is_dir() else [entrada])
            }
        )
        if any(args.saida.resolve() == c.resolve() for c in arquivos_csv):
            print("erro: a saída não pode sobrescrever o CSV original", file=sys.stderr)
            return 2
        itens, problemas = [], []
        vistos: dict[str, str] = {}
        recusados: set[Path] = set()
        for caminho_csv in arquivos_csv:
            try:
                novos, problemas_csv = importar_csv(caminho_csv, args.imagens)
            except CsvInvalido as erro:
                # A file that cannot be read is one more problem, as a bad row is: the other
                # CSVs still import, and its old items stay as they are.
                problemas.append(str(erro))
                recusados.add(caminho_csv)
                continue
            problemas += [f"{caminho_csv.name}: {p}" for p in problemas_csv]
            for item in novos:
                if item.arquivo in vistos:
                    problemas.append(
                        f"{caminho_csv.name}: {item.arquivo} já está em {vistos[item.arquivo]}"
                    )
                    continue
                vistos[item.arquivo] = caminho_csv.name
                itens.append(item)
        # A refused file was not read: its items are never "without a row" nor removed. A CSV is
        # known only by its name, so a name another file of this run was read under still is.
        lidos = {c.name for c in arquivos_csv if c not in recusados}
        removidos: list[str] = []
        sem_linha: list[str] = []
        mudaram: list[tuple[str, Particao | None]] = []
        if args.saida.exists():
            # Re-import: every previous item and its partition survive (invariant 12), unless
            # --remover-ausentes asks to drop the rows gone from the CSVs read.
            try:
                anteriores = ler_manifesto(args.saida)
            except ManifestoInvalido as erro:
                print(f"erro: manifesto em --saida ilegível; nada gravado: {erro}", file=sys.stderr)
                return 2
            # A row that failed to import is not a removed row: with problems, drop nothing.
            itens, problemas_mescla, removidos, sem_linha, mudaram = mesclar_com_anterior(
                itens,
                anteriores,
                lidos,
                houve_problemas=bool(problemas),
                remover_ausentes=args.remover_ausentes,
            )
            problemas += problemas_mescla
        escrever_manifesto(args.saida, itens)
        origens = [csv_de_origem(i) for i in itens]
        # Items kept with no row name a CSV read now, but were not imported now.
        importados = sum(1 for o in origens if o in lidos) - len(sem_linha)
        de_outros_csvs = sum(1 for o in origens if o is not None and o not in lidos)
        outra_origem = sum(1 for o in origens if o is None)
        print(f"{importados} itens importados; {len(problemas)} problemas")
        for problema in problemas:
            print(f"  {problema}")
        for arquivo, particao_anterior in mudaram:
            mantida = "; partição mantida" if particao_anterior else ""
            print(f"imagem mudou: {arquivo}{mantida}")
        if de_outros_csvs:
            print(f"{de_outros_csvs} itens de CSVs não lidos agora mantidos como estavam")
        if outra_origem:
            print(f"{outra_origem} itens de outra origem mantidos (revisão conferida, por exemplo)")
        if sem_linha and args.remover_ausentes:
            print(
                f"remoções não aplicadas por causa dos problemas: {len(sem_linha)} itens sem "
                "linha nos CSVs lidos ficaram como estavam; corrija e importe de novo"
            )
        elif sem_linha:
            # A CSV is known only by its file name: the list can hold other deliveries' items.
            dica = (
                "corrija os problemas antes de usar --remover-ausentes"
                if problemas
                else "a lista inclui os de outras entregas com CSV de mesmo nome, e "
                "--remover-ausentes tira todos"
            )
            print(f"{len(sem_linha)} itens sem linha nos CSVs lidos mantidos; {dica}:")
            for arquivo in sem_linha:
                print(f"  {arquivo}")
        if removidos:
            print(f"{len(removidos)} itens dos CSVs lidos saíram do manifesto (linha removida):")
            for arquivo in removidos:
                print(f"  {arquivo}")
        return 1 if problemas else 0
    elif args.comando == "particionar":
        itens = atribuir_particoes(ler_manifesto(args.manifesto), args.fracao)
        escrever_manifesto(args.manifesto, itens)
        holdout = sum(1 for i in itens if i.particao == "holdout")
        print(f"{len(itens)} itens · holdout {holdout} · ajuste {len(itens) - holdout}")
    elif args.comando == "validar":
        itens = ler_manifesto(args.manifesto)
        problemas = verificar_arquivos(args.manifesto.parent, itens) + verificar_conteudo(itens)
        for problema in problemas:
            print(problema)
        print("ok" if not problemas else f"{len(problemas)} problemas")
        return 1 if problemas else 0
    elif args.comando == "estratificar":
        relatorio = estratificacao.gerar(ler_manifesto(args.manifesto), args.minimo)
        args.saida.mkdir(parents=True, exist_ok=True)
        (args.saida / "estratificacao.json").write_text(
            json.dumps(relatorio, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (args.saida / "estratificacao.md").write_text(
            estratificacao.markdown(relatorio), encoding="utf-8"
        )
        r = relatorio["resumo"]
        print(
            f"{r['itens']} itens · células vazias {r['celulas_vazias']} · "
            f"com poucos {r['celulas_com_poucos']} · relatório em {args.saida}"
        )
    elif args.comando == "apagar-campos":
        itens = ler_manifesto(args.manifesto)
        localizador = None
        if args.ocr:
            from app.config import obter_settings
            from app.providers.fabrica import criar_dependencias

            leitor = criar_dependencias(obter_settings()).leitor_texto
            localizador = campo_apagado.LocalizadorValorPorOCR(leitor)
        resultado = asyncio.run(
            campo_apagado.gerar_variantes(
                itens,
                args.manifesto.parent,
                args.saida,
                args.metodo or ["borrar", "apagar"],
                localizador,
            )
        )
        escrever_manifesto(args.saida / "manifesto.jsonl", resultado.itens)
        print(
            f"{len(resultado.itens)} variantes · sem caixa {resultado.pulados_sem_caixa} · "
            f"PDF {resultado.pulados_formato}"
        )
    return 0


def main_comparar(argv: list[str] | None = None) -> int:
    from avaliacao.comparacao import carregar, comparar

    parser = argparse.ArgumentParser(prog="comparar", description="Compara rodadas do avaliador.")
    parser.add_argument("relatorios", type=Path, nargs="+", help="relatorio.json de cada rodada")
    parser.add_argument("--saida", type=Path, default=None, help="grava a comparação em Markdown")
    args = parser.parse_args(argv)
    texto = comparar(carregar(args.relatorios))
    if args.saida:
        args.saida.parent.mkdir(parents=True, exist_ok=True)
        args.saida.write_text(texto, encoding="utf-8")
    print(texto)
    return 0


if __name__ == "__main__":
    raise SystemExit(main_avaliar())
