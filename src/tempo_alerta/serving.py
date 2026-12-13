"""Camada gold/serving: as previsões por região em tabelas prontas para o site e a API.

Junta as saídas de `avaliar-regioes` de todas as divisões em `gold/serving`:

- `previsoes.parquet`: divisão, região, data, faltas previstas e observadas, média do ano
  anterior, chance de dia ruim e aviso (`alerta`, `atencao`, `sem_aviso`, ou nulo sem chance);
- `regioes.parquet`: polígono de cada região, em GeoJSON;
- `metricas.parquet`: métricas do modelo por divisão e ano;
- `clima.parquet`: rajada máxima e chuva de cada dia, na média dos conjuntos (ECMWF);
- `clima_regioes.parquet`: o mesmo por divisão e região, com os conjuntos ponderados pelos
  endereços que têm na região;
- `historico.parquet`: ocorrências, registros e duração das interrupções por divisão, região,
  mês e grupo de causa, a partir de `ANO_INICIAL_HISTORICO`.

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

from tempo_alerta import mapa_regioes, regioes

# Os conjuntos de anos anteriores usam códigos que não existem no geodatabase atual.
ANO_INICIAL_HISTORICO = 2020
DIVISOES_COM_HISTORICO = ("area", *regioes.NIVEIS_SOMADOS)


def avisos(chance: np.ndarray) -> np.ndarray:
    """Aviso de cada chance, com os limites do mapa; `None` onde não há chance."""
    saida = np.full(chance.shape, "sem_aviso", dtype=object)
    saida[chance >= mapa_regioes.CHANCE_ATENCAO] = "atencao"
    saida[chance >= mapa_regioes.CHANCE_ALERTA] = "alerta"
    saida[np.isnan(chance)] = None
    return saida


def gerar(dados: Path, geometrias: Callable | None = None) -> dict[str, int]:
    """Grava as tabelas em `gold/serving` e devolve o número de linhas de cada uma."""
    if geometrias is None:
        geometrias = mapa_regioes.carregar_geometrias(dados)[0]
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
) -> list[dict]:
    """Reparte as somas por conjunto entre as regiões.

    `linhas` traz (conjunto, ano, mês, causa, ocorrências, registros, minutos) e `contagem` é a
    matriz região × conjunto com a parcela de cada conjunto que cai na região.
    """
    indice = {c: i for i, c in enumerate(codigos)}
    somas: dict[tuple, np.ndarray] = {}
    for conjunto, ano, mes, causa, *valores in linhas:
        if conjunto in indice:
            vetor = somas.setdefault((ano, mes, causa), np.zeros((len(codigos), 3)))
            vetor[indice[conjunto]] += valores
    saida = []
    for (ano, mes, causa), vetor in sorted(somas.items()):
        for nome, (ocorrencias, registros, minutos) in zip(nomes, contagem @ vetor):
            if registros > 0:
                saida.append(
                    {
                        "Regiao": nome,
                        "Ano": ano,
                        "Mes": mes,
                        "GrupoCausa": causa,
                        "Ocorrencias": float(ocorrencias),
                        "Registros": float(registros),
                        "DuracaoMin": float(minutos),
                    }
                )
    return saida


def gerar_historico(dados: Path) -> int:
    """Grava `historico.parquet` a partir de `gold/analytics` e devolve o número de linhas."""
    import duckdb

    analytics, serving = dados / "gold" / "analytics", dados / "gold" / "serving"
    fato = (analytics / "fato_interrupcao" / "part-0.parquet").as_posix()
    causa = (analytics / "dim_causa" / "part-0.parquet").as_posix()
    linhas = duckdb.execute(
        "SELECT f.CodConjunto, year(f.HoraInicio), month(f.HoraInicio), c.GrupoCausa, "
        "count(DISTINCT f.IdOcorrencia), count(*), sum(f.DuracaoMin) "
        "FROM read_parquet(?) f JOIN read_parquet(?) c USING (IdCausa) "
        "WHERE year(f.HoraInicio) >= ? GROUP BY ALL",
        [fato, causa, ANO_INICIAL_HISTORICO],
    ).fetchall()
    _, codigos, _, _ = regioes.carregar_base(dados / "gold" / "ml")
    enderecos = regioes.ler_enderecos(dados / "silver", dados / "raw")
    poligonos = pq.read_table(serving / "regioes.parquet", columns=["Divisao", "Regiao"])
    saida = []
    for nivel in DIVISOES_COM_HISTORICO:
        nomes, contagem, _ = regioes.pesos(enderecos, nivel, codigos, fracao_minima=0)
        servidas = {r["Regiao"] for r in poligonos.to_pylist() if r["Divisao"] == nivel}
        quais = [i for i, nome in enumerate(nomes) if nome in servidas]
        for linha in historico_por_regiao(
            linhas, codigos, [nomes[i] for i in quais], contagem[quais]
        ):
            saida.append({"Divisao": nivel, **linha})
    pq.write_table(pa.Table.from_pylist(saida), serving / "historico.parquet", compression="zstd")
    return len(saida)
