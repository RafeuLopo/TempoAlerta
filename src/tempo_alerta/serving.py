"""Camada gold/serving: as previsões por região em tabelas prontas para o site e a API.

Junta as saídas de `avaliar-regioes` de todas as divisões em `gold/serving`:

- `previsoes.parquet`: divisão, região, data, faltas previstas e observadas, média do ano
  anterior, chance de dia ruim e aviso (`alerta`, `atencao`, `sem_aviso`, ou nulo sem chance);
- `regioes.parquet`: polígono de cada região, em GeoJSON;
- `metricas.parquet`: métricas do modelo por divisão e ano.

As datas são as dos anos avaliados em `avaliar-regioes`, com as faltas conhecidas até dois dias
antes de cada uma; não há previsão para datas futuras.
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
