"""Página HTML com o mapa das previsões por região.

Lê `gold/ml/avaliacao/regioes/<nivel>/`, gerado por `avaliar-regioes`, e grava um único arquivo
com os polígonos de cada divisão, o previsto e o observado por dia em `ANO` e as métricas do
modelo. A página carrega o Leaflet e o mapa de fundo pela internet.

Há atenção quando a chance de dia ruim é de pelo menos `CHANCE_ATENCAO`, e alerta a partir de
`CHANCE_ALERTA`.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import shapely

from tempo_alerta import regioes

ANO = 2026
CHANCE_ATENCAO = 0.25
CHANCE_ALERTA = 0.5
MODELO_HTML = Path(__file__).with_suffix(".html")
TITULOS = (
    ("zonas", "Zonas e sub-regiões"),
    ("area", "Área inteira"),
    ("sub_regioes", "Sub-regiões"),
    ("municipios", "Municípios"),
    ("distritos", "Distritos"),
    *((f"atuacao_{k}", f"Atuação ({k} regiões)") for k in regioes.ATUACOES),
    ("conjuntos", "Conjuntos"),
)


def carregar_geometrias(dados: Path):
    """Função `(divisão, nomes) -> polígono por região` e os conjuntos `código -> (nome, polígono)`."""
    import duckdb
    from pyogrio.raw import read

    gold, silver, raw = dados / "gold", dados / "silver", dados / "raw"
    linhas = regioes.ler_enderecos(silver, raw)
    f = pq.read_table(gold / "ml/features/part-0.parquet", columns=["CodConjunto", "latitude", "longitude"])
    codigos = f["CodConjunto"].unique().to_pylist(); passo = f.num_rows // len(codigos)
    lat, lon = (f[c].to_numpy()[::passo] for c in ("latitude", "longitude"))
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
        if nivel.startswith("atuacao_"):
            g = regioes.agrupar_conjuntos(lat, lon, int(nivel.split("_")[1]))
            return {r: shapely.union_all([conj[c][1] for c, i in zip(codigos, g) if f"Região {i + 1:02d}" == r]).simplify(0.001) for r in nomes}
        grupos = {}
        for s in desenhados:
            if s in setor:
                i, m, d = setor[s]
                grupos.setdefault(regioes.nome_da_regiao(nivel, m, d, ""), set()).add(i)
        return {r: limpa(shapely.union_all(shapely.make_valid(shapely.from_wkb(np.array([geoms[i] for i in grupos[r]], dtype=object))), grid_size=1e-6)) for r in nomes}

    return geometrias, conj


def gerar_mapa(dados: Path, saida: Path) -> dict[str, int]:
    """Grava a página em `saida` e devolve o número de regiões de cada divisão."""
    gold = dados / "gold"
    geometrias, conj = carregar_geometrias(dados)

    pacote = {"niveis": [], "atencao": CHANCE_ATENCAO, "alerta": CHANCE_ALERTA}
    resumo = {}
    for chave, titulo in TITULOS:
        pasta = gold / "ml/avaliacao/regioes" / chave
        t = pq.read_table(pasta / "previsoes.parquet")
        nomes = list(dict.fromkeys(t["Regiao"].to_pylist())); n = len(nomes)
        col = lambda c: t[c].to_numpy().reshape(n, -1)
        datas = col("Data")[0].astype("datetime64[D]"); ano = datas.astype("datetime64[Y]").astype(int) + 1970
        o, normal, p = col("Observado"), col("Normal"), col("Previsto")
        tem = (normal > 0).all(axis=1)
        nomes = [r for r, ok in zip(nomes, tem) if ok]; o, normal, p = o[tem], normal[tem], p[tem]
        b = ano == ANO
        chance = col("Chance")[tem][:, b]
        ruim = (o >= regioes.FATOR_RUIM * normal) & (o >= regioes.MINIMO_RUIM)
        alerta, rb = chance >= CHANCE_ALERTA, ruim[:, b]
        atencao = (chance >= CHANCE_ATENCAO) & ~alerta
        geo = geometrias(chave, nomes)
        feicoes = [{"type": "Feature", "geometry": json.loads(shapely.to_geojson(shapely.set_precision(geo[r], 1e-4))),
                    "properties": {"i": k, "nome": f"{conj[r][0]} ({r})" if chave == "conjuntos" else r,
                                   "normal": round(float(normal[k, b][0]), 1), "alertas": int(alerta[k].sum()),
                                   "certos": int((alerta[k] & rb[k]).sum()), "ruins": int(rb[k].sum()),
                                   "atencoes": int(atencao[k].sum()), "atencoes_certas": int((atencao[k] & rb[k]).sum())}} for k, r in enumerate(nomes)]
        pacote["datas"] = [str(d) for d in datas[b]]
        pacote["niveis"].append({"chave": chave, "titulo": titulo, "metricas": pq.read_table(pasta / "metricas.parquet").to_pylist(),
                                 "geo": {"type": "FeatureCollection", "features": feicoes},
                                 "chance": np.round(100 * chance).astype(int).tolist(),
                                 "obs": np.round(o[:, b]).astype(int).tolist(), "prev": np.round(p[:, b]).astype(int).tolist()})
        resumo[chave] = len(nomes)
    saida.parent.mkdir(parents=True, exist_ok=True)
    conteudo = json.dumps(pacote, ensure_ascii=False, separators=(",", ":"))
    saida.write_text(MODELO_HTML.read_text(encoding="utf-8").replace("__DADOS__", conteudo), encoding="utf-8")
    return resumo
