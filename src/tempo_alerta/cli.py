"""Interface de linha de comando: `python -m tempo_alerta <etapa>`."""

from __future__ import annotations

import argparse
import os
from datetime import datetime, timezone
from pathlib import Path

import pyarrow.parquet as pq

from tempo_alerta import (
    analytics,
    antecedencia,
    avaliacao,
    bronze,
    brutos,
    calendario,
    cenario,
    censo,
    clima,
    mapa_regioes,
    ml_dados,
    previsao,
    regioes,
    serving,
    silver,
    silver_clima,
    silver_geo,
    silver_obs,
    silver_rede,
)


def data_dir() -> Path:
    """Diretório de dados; sobrescrevível pela variável `TEMPO_ALERTA_DATA`."""
    padrao = Path(__file__).resolve().parents[2] / "data"
    return Path(os.environ.get("TEMPO_ALERTA_DATA", padrao))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tempo-alerta")
    etapas = parser.add_subparsers(dest="etapa", required=True)

    br = etapas.add_parser("brutos-baixar", help="baixa os arquivos da ANEEL e do IBGE para raw")
    br.add_argument("--fonte", choices=brutos.FONTES, help="restringe a uma das fontes")
    br.add_argument("--anos", type=int, nargs="*", help="anos dos arquivos de interrupções")
    br.add_argument(
        "--historico", action="store_true", help="inclui os geodatabases de anos anteriores"
    )
    br.add_argument("--simular", action="store_true", help="só lista o que falta baixar")

    b = etapas.add_parser("bronze", help="raw -> bronze (interrupções da ANEEL)")
    b.add_argument("--anos", type=int, nargs="*", help="restringe aos anos informados")

    sv = etapas.add_parser("silver", help="bronze -> silver (eventos de uma distribuidora)")
    sv.add_argument("--agente", default="ELETROPAULO", help="SigAgente da distribuidora")

    etapas.add_parser(
        "silver-geo", help="CNEFE e geodatabase -> conjuntos, endereços, hexágonos e conjunto_hex"
    )

    etapas.add_parser("silver-censo", help="agregados do Censo -> população por hexágono")

    ca = etapas.add_parser("silver-calendario", help="calendário diário com feriados de São Paulo")
    ca.add_argument("--de", type=int, default=2020, help="ano inicial")
    ca.add_argument("--ate", type=int, help="ano final (padrão: ano seguinte ao atual)")

    cp = etapas.add_parser("clima-pontos", help="liga cada conjunto a um ponto da grade de clima")
    cp.add_argument(
        "--municipio", help="código IBGE do município predominante, para restringir os conjuntos"
    )

    cb = etapas.add_parser("clima-baixar", help="baixa o histórico do Open-Meteo para os pontos")
    cb.add_argument("--limite", type=int, help="número máximo de requisições nesta execução")
    cb.add_argument("--simular", action="store_true", help="só lista o que falta e o custo")

    sc = etapas.add_parser("silver-clima", help="raw do Open-Meteo -> silver/clima")
    modelos = [clima.MODELO, *clima.MODELOS_ALTERNATIVOS]
    for sub in (cb, sc):
        sub.add_argument("--modelo", choices=modelos, default=clima.MODELO, help="modelo de previsão")

    etapas.add_parser("silver-observacoes", help="INMET e METAR -> silver/obs_inmet e obs_metar")

    etapas.add_parser("gold-analytics", help="silver -> gold/analytics e catálogo DuckDB")

    etapas.add_parser("gold-ml", help="catálogo e clima -> features e rótulos por conjunto e hora")

    av = etapas.add_parser("avaliar", help="treina e avalia em janelas deslizantes anuais")
    av.add_argument("--alvo", default="ocorrencias_vv", help="coluna de gold/ml/rotulos")

    ar = etapas.add_parser("avaliar-regioes", help="prevê e avalia faltas por dia e região")
    ar.add_argument("--nivel", choices=regioes.NIVEIS, default="zonas", help="divisão do território")
    ar.add_argument(
        "--atraso", type=int, default=2, help="dias entre a última falta conhecida e o dia previsto"
    )

    etapas.add_parser("avaliar-antecedencia", help="mede o modelo por região de 1 a 3 dias à frente")
    etapas.add_parser("gold-serving", help="previsões por região prontas para o site e a API")
    etapas.add_parser("cenario-modelo", help="salva o modelo usado pelo cenário hipotético")
    pv = etapas.add_parser("prever", help="previsão por região de hoje e dos próximos dias")
    pv.add_argument(
        "--intervalo",
        type=float,
        help="repete a previsão a cada tantas horas, até o processo ser encerrado",
    )
    ap = etapas.add_parser("api", help="serve a API e o site")
    ap.add_argument("--host", default="127.0.0.1", help="endereço de escuta")
    ap.add_argument("--porta", type=int, default=8000, help="porta de escuta")
    etapas.add_parser("mapa-regioes", help="página com o mapa das previsões por região")

    rd = etapas.add_parser("silver-rede", help="geodatabases -> características da rede por conjunto")
    rd.add_argument("--anos", type=int, nargs="*", help="restringe às versões dos anos informados")

    args = parser.parse_args(argv)
    base = data_dir()
    if args.etapa == "brutos-baixar":
        resumo = brutos.baixar(
            base / "raw",
            [args.fonte] if args.fonte else brutos.FONTES,
            args.anos,
            args.historico,
            args.simular,
        )
        print(" ".join(f"{k}={v}" for k, v in resumo.items()))
    elif args.etapa == "bronze":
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
    elif args.etapa == "silver-censo":
        resumo = censo.build_censo(base / "raw", base / "silver")
        print(" ".join(f"{k}={v}" for k, v in resumo.items()))
    elif args.etapa == "silver-calendario":
        ate = args.ate or datetime.now(timezone.utc).year + 1
        resumo = calendario.build_calendario(base / "silver", args.de, ate)
        print(" ".join(f"{k}={v}" for k, v in resumo.items()))
    elif args.etapa == "clima-pontos":
        resumo = clima.gravar_pontos(
            base / "silver" / "conjuntos" / "part-0.parquet", base / "silver", args.municipio
        )
        print(" ".join(f"{k}={v}" for k, v in resumo.items()))
    elif args.etapa == "clima-baixar":
        pontos = pq.read_table(base / "silver" / "clima_pontos" / "part-0.parquet")
        openmeteo = base / "raw" / "openmeteo"
        tarefas = clima.planejar(
            clima.pontos_distintos(pontos),
            openmeteo / args.modelo,
            clima.ultimo_dia_disponivel(),
            modelo=args.modelo,
        )
        if args.simular:
            chamadas = sum(clima.custo_estimado(t) for t in tarefas)
            print(f"requisicoes={len(tarefas)} chamadas_estimadas={round(chamadas)}")
        else:
            resumo = clima.baixar(tarefas, openmeteo / "_uso.txt", limite=args.limite)
            print(" ".join(f"{k}={v}" for k, v in resumo.items()))
    elif args.etapa == "silver-clima":
        raw = base / "raw" / "openmeteo" / args.modelo
        resumo = silver_clima.build_clima(raw, base / "silver", args.modelo)
        print(" ".join(f"{k}={v}" for k, v in resumo.items()))
    elif args.etapa == "silver-observacoes":
        resumo = silver_obs.build_observacoes(base / "raw", base / "silver")
        print(" ".join(f"{k}={v}" for k, v in resumo.items()))
    elif args.etapa == "silver-rede":
        silver_rede.build_rede(base / "raw", base / "silver", args.anos)
    elif args.etapa == "gold-analytics":
        resumo = analytics.build_analytics(base / "silver", base / "gold")
        print(" ".join(f"{k}={v}" for k, v in resumo.items()))
    elif args.etapa == "gold-ml":
        resumo = ml_dados.build_ml(base / "silver", base / "gold")
        print(" ".join(f"{k}={v}" for k, v in resumo.items()))
    elif args.etapa == "avaliar":
        avaliacao.avaliar(base / "gold" / "ml", args.alvo)
    elif args.etapa == "avaliar-regioes":
        for linha in regioes.avaliar_regioes(
            base / "gold", base / "silver", base / "raw", args.nivel, args.atraso
        ):
            print(" ".join(f"{k}={v:.4f}" if isinstance(v, float) else f"{k}={v}" for k, v in linha.items()))
    elif args.etapa == "avaliar-antecedencia":
        for linha in antecedencia.avaliar(base / "gold", base / "silver", base / "raw"):
            print(" ".join(f"{k}={v:.4f}" if isinstance(v, float) else f"{k}={v}" for k, v in linha.items()))
    elif args.etapa == "gold-serving":
        resumo = serving.gerar(base)
        resumo["clima"] = serving.gerar_clima(base)
        resumo["historico"] = serving.gerar_historico(base)
        print(" ".join(f"{k}={v}" for k, v in resumo.items()))
    elif args.etapa == "cenario-modelo":
        for nivel, maior in cenario.salvar_modelo(
            base / "gold", base / "silver", base / "raw"
        ).items():
            print(f"{nivel}: maior_diferenca_para_as_previsoes={maior:.6f}")
    elif args.etapa == "prever":

        def executar() -> None:
            r = previsao.prever(base)
            datas = [d["data"] for d in next(iter(r["divisoes"].values()))]
            print(
                f"emitida_em={r['emitida_em']} faltas_ate={r['faltas_ate']} "
                f"de={datas[0]} ate={datas[-1]}",
                flush=True,
            )

        if args.intervalo:
            previsao.repetir(executar, args.intervalo)
        else:
            executar()
    elif args.etapa == "api":
        import uvicorn

        from tempo_alerta import api

        site = Path(__file__).resolve().parents[2] / "web" / "dist"
        uvicorn.run(api.criar_app(base, site), host=args.host, port=args.porta)
    elif args.etapa == "mapa-regioes":
        saida = base / "prototipos" / "regioes.html"
        resumo = mapa_regioes.gerar_mapa(base, saida)
        print(" ".join(f"{k}={v}" for k, v in resumo.items()), f"saida={saida}")
    return 0
