"""Polígonos das regiões de cada divisão, para os mapas do site.

Os conjuntos usam o polígono do geodatabase. As demais divisões unem os setores censitários da
região que têm endereço atendido; setores sem endereço, como água, mata e parques, entram se
estiverem dentro da área dos conjuntos.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np
import shapely

from tempo_alerta import regioes


def carregar_geometrias(dados: Path) -> Callable[[str, list[str]], dict]:
    """Devolve a função `(divisão, nomes) -> polígono de cada região`."""
    import duckdb
    from pyogrio.raw import read

    silver, raw = dados / "silver", dados / "raw"
    con = duckdb.connect()
    conj = {c: (n, shapely.make_valid(shapely.from_wkb(bytes(g)))) for c, n, g in con.execute(
        "select CodConjunto, NomeConjunto, GeometriaWkb from read_parquet(?) where TemPoligono", [(silver / "conjuntos/part-0.parquet").as_posix()]).fetchall()}
    por_setor = con.execute("select CodConjunto, left(CodSetor,15) from read_parquet(?) where CodConjunto is not null group by all", [(silver / "enderecos/part-0.parquet").as_posix()]).fetchall()
    meta, _, geoms, dados = read(str(next((raw / "ibge/setores").glob("*.gpkg"))), columns=["CD_SETOR", "NM_MUN", "NM_DIST"])
    campos = dict(zip(meta["fields"], dados))
    setor = {c: (i, m, d) for i, (c, m, d) in enumerate(zip(campos["CD_SETOR"], campos["NM_MUN"], campos["NM_DIST"]))}
    # Setores sem nenhum endereço (água, mata, parques) entram pelo lugar onde estão.
    com_endereco = {s for s, in con.execute("select distinct left(CodSetor,15) from read_parquet(?)", [(silver / "enderecos/part-0.parquet").as_posix()]).fetchall()}
    atendida = shapely.union_all([g for _, g in conj.values()])
    shapely.prepare(atendida)
    vazios = [c for c in setor if c not in com_endereco]
    pontos = shapely.point_on_surface(shapely.from_wkb(np.array([geoms[setor[c][0]] for c in vazios], dtype=object)))
    desenhados = [s for _, s in por_setor] + [c for c, dentro in zip(vazios, shapely.contains(atendida, pontos)) if dentro]

    def limpa(u):
        u = u.buffer(0.004).buffer(-0.004)
        partes = list(getattr(u, "geoms", [u]))
        partes = [x for x in partes if x.area > 2e-4] or partes
        return shapely.union_all([shapely.Polygon(x.exterior) for x in partes]).simplify(0.001)

    def geometrias(nivel, nomes):
        if nivel == "conjuntos":
            return {c: conj[c][1].simplify(0.001) for c in nomes}
        grupos = {}
        for s in desenhados:
            if s in setor:
                i, m, d = setor[s]
                grupos.setdefault(regioes.nome_da_regiao(nivel, m, d, ""), set()).add(i)
        return {r: limpa(shapely.union_all(shapely.make_valid(shapely.from_wkb(np.array([geoms[i] for i in grupos[r]], dtype=object))), grid_size=1e-6)) for r in nomes}

    return geometrias
