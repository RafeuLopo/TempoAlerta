"""Interface de linha de comando: `python -m tempo_alerta <etapa>`."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from tempo_alerta import bronze, silver, silver_geo


def data_dir() -> Path:
    """Diretório de dados; sobrescrevível pela variável `TEMPO_ALERTA_DATA`."""
    padrao = Path(__file__).resolve().parents[2] / "data"
    return Path(os.environ.get("TEMPO_ALERTA_DATA", padrao))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tempo-alerta")
    etapas = parser.add_subparsers(dest="etapa", required=True)

    b = etapas.add_parser("bronze", help="raw -> bronze (interrupções da ANEEL)")
    b.add_argument("--anos", type=int, nargs="*", help="restringe aos anos informados")

    sv = etapas.add_parser("silver", help="bronze -> silver (eventos de uma distribuidora)")
    sv.add_argument("--agente", default="ELETROPAULO", help="SigAgente da distribuidora")

    etapas.add_parser(
        "silver-geo", help="CNEFE e geodatabase -> conjuntos, endereços, hexágonos e conjunto_hex"
    )

    args = parser.parse_args(argv)
    base = data_dir()
    if args.etapa == "bronze":
        resultados = bronze.run(
            base / "raw" / "aneel" / "interrupcoes",
            base / "bronze" / "interrupcoes",
            args.anos,
        )
        for r in resultados:
            print(
                f"{r['ano']}: entrada={r['linhas_entrada']} saida={r['linhas_saida']} "
                f"duplicadas={r['duplicadas_removidas']} inicio_nulo={r['inicio_nulo']}"
            )
    elif args.etapa == "silver":
        resumo = silver.build_eventos(base / "bronze" / "interrupcoes", base / "silver", args.agente)
        print(" ".join(f"{k}={v}" for k, v in resumo.items()))
    elif args.etapa == "silver-geo":
        resumo = silver_geo.build_geo(base / "raw", base / "silver")
        print(" ".join(f"{k}={v}" for k, v in resumo.items()))
    return 0
