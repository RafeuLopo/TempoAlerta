"""Camada gold/serving: as previsões por região em tabelas prontas para o site e a API.

Junta as saídas de `avaliar-regioes` de todas as divisões em `gold/serving`:

- `previsoes.parquet`: divisão, região, data, faltas previstas e observadas, média do ano
  anterior, chance de dia ruim e aviso (`alerta`, `atencao`, `sem_aviso`, ou nulo sem chance);
- `regioes.parquet`: polígono de cada região, em GeoJSON;
- `metricas.parquet`: métricas do modelo por divisão e ano;
- `clima.parquet`: rajada máxima e chuva de cada dia, na média dos conjuntos (ECMWF);
- `clima_regioes.parquet`: o mesmo por divisão e região, com os conjuntos ponderados pelos
  endereços que têm na região;
- `historico.parquet`: ocorrências, registros, duração, consumidores afetados, consumidores-hora
  e registros com mais de `MINUTOS_FALTA_LONGA` por divisão, região, dia de início e grupo de
  causa, a partir de `ANO_INICIAL_HISTORICO`;
- `consumidores.parquet`: consumidores ativos de cada região, pela parcela de endereços de cada
  conjunto, no último ano com registros do conjunto.

As datas são as dos anos avaliados em `avaliar-regioes`, com as faltas conhecidas até dois dias
antes de cada uma. A previsão dos próximos dias é gravada à parte, por `previsao`.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

from tempo_alerta import geometrias as geo
from tempo_alerta import regioes

# Os conjuntos de anos anteriores usam códigos que não existem no geodatabase atual.
ANO_INICIAL_HISTORICO = 2020
DIVISOES_COM_HISTORICO = regioes.NIVEIS_SOMADOS
MINUTOS_FALTA_LONGA = 24 * 60
# Somas de cada linha do histórico, na ordem das colunas da consulta.
CAMPOS_HISTORICO = ("Ocorrencias", "Registros", "DuracaoMin", "ConsumidoresAfetados",
                    "ConsumidoresHora", "Longas")


def avisos(chance: np.ndarray) -> np.ndarray:
    """Aviso de cada chance; `None` onde não há chance."""
    saida = np.full(chance.shape, "sem_aviso", dtype=object)
    saida[chance >= regioes.CHANCE_ATENCAO] = "atencao"
    saida[chance >= regioes.CHANCE_ALERTA] = "alerta"
    saida[np.isnan(chance)] = None
    return saida


def gerar(dados: Path, geometrias: Callable | None = None) -> dict[str, int]:
    """Grava as tabelas em `gold/serving` e devolve o número de linhas de cada uma."""
    if geometrias is None:
        geometrias = geo.carregar_geometrias(dados)
    previsoes, poligonos, metricas = [], [], []
    for nivel in regioes.NIVEIS:
        pasta = dados / "gold" / "ml" / "avaliacao" / "regioes" / nivel
        t = pq.read_table(pasta / "previsoes.parquet")
        chance = t["Chance"].to_numpy(zero_copy_only=False)
        previsoes.append(
            pa.table(
                {
                    "Divisao": pa.array([nivel] * t.num_rows),
                    "Regiao": t["Regiao"],
                    "Data": t["Data"],
                    "Previsto": t["Previsto"],
                    "Observado": t["Observado"],
                    "Normal": t["Normal"],
                    "Chance": pa.array(chance, from_pandas=True),
                    "Aviso": pa.array(avisos(chance), pa.string()),
                }
            )
        )
        nomes = list(dict.fromkeys(t["Regiao"].to_pylist()))
        for nome, poligono in geometrias(nivel, nomes).items():
            geojson = shapely.to_geojson(shapely.set_precision(poligono, 1e-4))
            poligonos.append({"Divisao": nivel, "Regiao": nome, "GeoJson": json.dumps(json.loads(geojson))})
        metricas += pq.read_table(pasta / "metricas.parquet").to_pylist()

    saida = dados / "gold" / "serving"
    saida.mkdir(parents=True, exist_ok=True)
    tabelas = {
        "previsoes": pa.concat_tables(previsoes),
        "regioes": pa.Table.from_pylist(poligonos),
        "metricas": pa.Table.from_pylist(metricas),
    }
    for nome, tabela in tabelas.items():
        pq.write_table(tabela, saida / f"{nome}.parquet", compression="zstd")
    return {nome: tabela.num_rows for nome, tabela in tabelas.items()}


def _clima_por_conjunto(dados: Path) -> tuple[list[str], np.ndarray, dict[str, np.ndarray]]:
    """Códigos, dias e a rajada máxima e a chuva de cada conjunto e dia."""
    features, codigos, dias, _ = regioes.carregar_base(dados / "gold" / "ml")
    forma = (len(codigos), len(dias), 24)
    horas = {
        c: np.nan_to_num(features[c].to_numpy(zero_copy_only=False))
        .reshape(len(codigos), -1)[:, : len(dias) * 24]
        .reshape(forma)
        for c in ("rajada", "chuva")
    }
    return codigos, dias, {"Rajada": horas["rajada"].max(axis=2), "Chuva": horas["chuva"].sum(axis=2)}


def gerar_clima(dados: Path) -> int:
    """Grava `clima.parquet` e `clima_regioes.parquet` e devolve o número de dias."""
    codigos, dias, clima = _clima_por_conjunto(dados)
    serving = dados / "gold" / "serving"
    area = {"Data": pa.array(dias), **{k: v.mean(axis=0) for k, v in clima.items()}}
    pq.write_table(pa.table(area), serving / "clima.parquet", compression="zstd")

    enderecos = regioes.ler_enderecos(dados / "silver", dados / "raw")
    poligonos = pq.read_table(serving / "regioes.parquet", columns=["Divisao", "Regiao"]).to_pylist()
    partes = []
    for nivel in DIVISOES_COM_HISTORICO:
        nomes, _, peso = regioes.pesos(enderecos, nivel, codigos, fracao_minima=0)
        servidas = {r["Regiao"] for r in poligonos if r["Divisao"] == nivel}
        quais = [i for i, nome in enumerate(nomes) if nome in servidas]
        n = len(quais)
        partes.append(
            pa.table(
                {
                    "Divisao": pa.array([nivel] * (n * len(dias))),
                    "Regiao": np.repeat(np.array(nomes)[quais], len(dias)),
                    "Data": np.tile(dias, n),
                    **{k: (peso[quais] @ v).ravel() for k, v in clima.items()},
                }
            )
        )
    pq.write_table(pa.concat_tables(partes), serving / "clima_regioes.parquet", compression="zstd")
    return len(dias)


def historico_por_regiao(
    linhas: list[tuple], codigos: list[str], nomes: list[str], contagem: np.ndarray
) -> pa.Table:
    """Reparte as somas por conjunto entre as regiões.

    `linhas` traz (conjunto, data, causa e um valor para cada um de `CAMPOS_HISTORICO`) e
    `contagem` é a matriz região × conjunto com a parcela de cada conjunto que cai na região.
    """
    indice = {c: i for i, c in enumerate(codigos)}
    linhas = [linha for linha in linhas if linha[0] in indice]
    chaves = sorted({(data, causa) for _, data, causa, *_ in linhas})
    posicao = {chave: i for i, chave in enumerate(chaves)}
    somas = np.zeros((len(chaves), len(codigos), len(CAMPOS_HISTORICO)), dtype=np.float32)
    for conjunto, data, causa, *valores in linhas:
        somas[posicao[data, causa], indice[conjunto]] += np.array(valores, dtype=np.float32)
    por_regiao = np.einsum("rc,kcf->krf", contagem.astype(np.float32), somas, optimize=True)
    k, r = np.nonzero(por_regiao[..., CAMPOS_HISTORICO.index("Registros")] > 0)
    valores = por_regiao[k, r]
    return pa.table(
        {
            "Regiao": pa.array([nomes[i] for i in r], pa.string()),
            "Data": pa.array([chaves[i][0] for i in k], pa.date32()),
            "GrupoCausa": pa.array([chaves[i][1] for i in k], pa.string()),
            **{campo: valores[:, j] for j, campo in enumerate(CAMPOS_HISTORICO)},
        }
    )


def gerar_historico(dados: Path) -> int:
    """Grava `historico.parquet` e `consumidores.parquet` e devolve as linhas do histórico."""
    import duckdb

    analytics, serving = dados / "gold" / "analytics", dados / "gold" / "serving"
    fato = (analytics / "fato_interrupcao" / "part-0.parquet").as_posix()
    causa = (analytics / "dim_causa" / "part-0.parquet").as_posix()
    linhas = duckdb.execute(
        "SELECT f.CodConjunto, f.HoraInicio::DATE, c.GrupoCausa, "
        "count(DISTINCT f.IdOcorrencia), count(*), sum(f.DuracaoMin), "
        "sum(f.ConsumidoresAfetados), sum(f.ConsumidoresHora), "
        f"count(*) FILTER (f.DuracaoMin > {MINUTOS_FALTA_LONGA}) "
        "FROM read_parquet(?) f JOIN read_parquet(?) c USING (IdCausa) "
        "WHERE year(f.HoraInicio) >= ? GROUP BY ALL",
        [fato, causa, ANO_INICIAL_HISTORICO],
    ).fetchall()
    _, codigos, _, _ = regioes.carregar_base(dados / "gold" / "ml")
    conjuntos = (analytics / "dim_conjunto" / "part-0.parquet").as_posix()
    ativos = dict(
        duckdb.execute(
            "SELECT CodConjunto, ConsumidoresAtivos FROM read_parquet(?)", [conjuntos]
        ).fetchall()
    )
    por_conjunto = np.array([ativos.get(c) or 0 for c in codigos], dtype=float)
    enderecos = regioes.ler_enderecos(dados / "silver", dados / "raw")
    poligonos = pq.read_table(serving / "regioes.parquet", columns=["Divisao", "Regiao"])
    tabelas, consumidores = [], []
    for nivel in DIVISOES_COM_HISTORICO:
        nomes, contagem, _ = regioes.pesos(enderecos, nivel, codigos, fracao_minima=0)
        servidas = {r["Regiao"] for r in poligonos.to_pylist() if r["Divisao"] == nivel}
        quais = [i for i, nome in enumerate(nomes) if nome in servidas]
        consumidores += [
            {"Divisao": nivel, "Regiao": nomes[i], "Consumidores": float(contagem[i] @ por_conjunto)}
            for i in quais
        ]
        tabela = historico_por_regiao(linhas, codigos, [nomes[i] for i in quais], contagem[quais])
        tabelas.append(tabela.add_column(0, "Divisao", pa.array([nivel] * tabela.num_rows)))
    historico = pa.concat_tables(tabelas)
    pq.write_table(historico, serving / "historico.parquet", compression="zstd")
    pq.write_table(pa.Table.from_pylist(consumidores), serving / "consumidores.parquet")
    return historico.num_rows
