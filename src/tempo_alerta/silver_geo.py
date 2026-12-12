"""Camada silver geográfica: conjuntos, endereços, hexágonos e conjunto_hex.

Cada endereço do CNEFE recebe um hexágono H3 e o conjunto cujo polígono o
contém. A partir dessa atribuição são derivadas as tabelas `hexagonos` e
`conjunto_hex`, em que a fração de cada hexágono por conjunto é proporcional
ao número de endereços.
"""

from __future__ import annotations

import math
import zipfile
from pathlib import Path

import h3
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import pyogrio.raw as ogr_raw
import shapely

from tempo_alerta.bronze import fold_text

H3_RESOLUCAO = 8
RAIO_AUTALICO_M = 6371007.2
CAMADA_CONJUNTOS = "CONJ"
COLUNAS_CNEFE = {
    "COD_UNICO_ENDERECO": pa.string(),
    "COD_MUNICIPIO": pa.string(),
    "COD_SETOR": pa.string(),
    "LATITUDE": pa.float64(),
    "LONGITUDE": pa.float64(),
    "COD_ESPECIE": pa.int32(),
}


def area_km2(geom: shapely.Geometry) -> float:
    """Área em km² por projeção azimutal equivalente de Lambert na esfera autálica.

    A projeção é centrada no centroide da geometria. O erro em relação ao
    elipsoide é da ordem de décimos de ponto percentual em áreas urbanas.
    """
    centro = shapely.centroid(geom)
    lon0, lat0 = math.radians(centro.x), math.radians(centro.y)

    def projetar(coords: np.ndarray) -> np.ndarray:
        lon, lat = np.radians(coords[:, 0]), np.radians(coords[:, 1])
        k = np.sqrt(
            2 / (1 + np.sin(lat0) * np.sin(lat) + np.cos(lat0) * np.cos(lat) * np.cos(lon - lon0))
        )
        x = RAIO_AUTALICO_M * k * np.cos(lat) * np.sin(lon - lon0)
        y = RAIO_AUTALICO_M * k * (
            np.cos(lat0) * np.sin(lat) - np.sin(lat0) * np.cos(lat) * np.cos(lon - lon0)
        )
        return np.column_stack([x, y])

    return float(shapely.transform(geom, projetar).area / 1e6)


def ler_poligonos_conjuntos(geodatabase: Path) -> tuple[list[str], list[str], list[shapely.Geometry]]:
    """Códigos, nomes e geometrias válidas da camada de conjuntos."""
    _, _, geometrias, dados = ogr_raw.read(
        str(geodatabase), layer=CAMADA_CONJUNTOS, columns=["COD_ID", "NOME"], read_geometry=True
    )
    codigos = [str(c).strip() for c in dados[0]]
    nomes = [str(n).strip() for n in dados[1]]
    poligonos = [shapely.make_valid(g) for g in shapely.from_wkb(geometrias)]
    return codigos, nomes, poligonos


def atribuir_conjunto(
    lon: np.ndarray, lat: np.ndarray, poligonos: list[shapely.Geometry]
) -> tuple[np.ndarray, int]:
    """Índice do polígono que contém cada ponto, ou -1 se nenhum.

    Retorna também quantos pontos caíram em mais de um polígono; nesses casos
    vale o de menor índice.
    """
    pontos = shapely.points(lon, lat)
    arvore = shapely.STRtree(poligonos)
    ponto_idx, poligono_idx = arvore.query(pontos, predicate="within")
    resultado = np.full(len(lon), -1, dtype=np.int64)
    if len(ponto_idx) == 0:
        return resultado, 0
    ordem = np.lexsort((poligono_idx, ponto_idx))
    ponto_idx, poligono_idx = ponto_idx[ordem], poligono_idx[ordem]
    primeiros = np.unique(ponto_idx, return_index=True)[1]
    resultado[ponto_idx[primeiros]] = poligono_idx[primeiros]
    return resultado, int(len(ponto_idx) - len(primeiros))


def hexagonos(lat: np.ndarray, lon: np.ndarray, resolucao: int = H3_RESOLUCAO) -> list[str]:
    return [h3.latlng_to_cell(a, b, resolucao) for a, b in zip(lat.tolist(), lon.tolist())]


def ler_cnefe_zip(caminho: Path) -> pa.Table:
    """Lê as colunas usadas do CSV contido em um zip do CNEFE."""
    with zipfile.ZipFile(caminho) as zf:
        nomes = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if len(nomes) != 1:
            raise ValueError(f"Esperado um CSV em {caminho.name}, encontrado {nomes}")
        with zf.open(nomes[0]) as arquivo:
            return pacsv.read_csv(
                arquivo,
                parse_options=pacsv.ParseOptions(delimiter=";"),
                convert_options=pacsv.ConvertOptions(
                    include_columns=list(COLUNAS_CNEFE), column_types=COLUNAS_CNEFE
                ),
            )


def construir_enderecos(
    cnefe: pa.Table, codigos: list[str], poligonos: list[shapely.Geometry]
) -> tuple[pa.Table, int]:
    """Acrescenta hexágono e conjunto aos endereços; descarta os sem coordenada."""
    cnefe = cnefe.filter(pc.and_(pc.is_valid(cnefe["LATITUDE"]), pc.is_valid(cnefe["LONGITUDE"])))
    lat = cnefe["LATITUDE"].to_numpy()
    lon = cnefe["LONGITUDE"].to_numpy()
    indice, sobrepostos = atribuir_conjunto(lon, lat, poligonos)
    codigos_arr = pa.array(codigos + [None], type=pa.string())
    conjunto = pc.take(codigos_arr, pa.array(np.where(indice < 0, len(codigos), indice)))
    tabela = pa.table(
        {
            "IdEndereco": cnefe["COD_UNICO_ENDERECO"],
            "CodMunicipioIBGE": cnefe["COD_MUNICIPIO"],
            "CodSetor": cnefe["COD_SETOR"],
            "CodEspecie": cnefe["COD_ESPECIE"],
            "Latitude": cnefe["LATITUDE"],
            "Longitude": cnefe["LONGITUDE"],
            "Hex": pa.array(hexagonos(lat, lon), type=pa.string()),
            "CodConjunto": conjunto,
        }
    )
    return tabela, sobrepostos


def _contar(tabela: pa.Table, chaves: list[str]) -> pa.Table:
    """Número de linhas por combinação de `chaves`, na coluna `NEnderecos`."""
    contagem = tabela.group_by(chaves).aggregate([([], "count_all")])
    contagem = contagem.rename_columns(
        ["NEnderecos" if n == "count_all" else n for n in contagem.column_names]
    )
    return contagem.select(chaves + ["NEnderecos"])


def construir_conjunto_hex(enderecos: pa.Table) -> pa.Table:
    """Endereços por conjunto e hexágono, com a fração em cada direção."""
    dentro = enderecos.filter(pc.is_valid(enderecos["CodConjunto"]))
    par = _contar(dentro, ["CodConjunto", "Hex"])
    total_conjunto = par.group_by("CodConjunto").aggregate([("NEnderecos", "sum")])
    total_conjunto = total_conjunto.rename_columns(
        ["TotalConjunto" if n == "NEnderecos_sum" else n for n in total_conjunto.column_names]
    )
    total_hex = par.group_by("Hex").aggregate([("NEnderecos", "sum")])
    total_hex = total_hex.rename_columns(
        ["TotalHex" if n == "NEnderecos_sum" else n for n in total_hex.column_names]
    )
    par = par.join(total_conjunto, "CodConjunto").join(total_hex, "Hex")
    n = par["NEnderecos"].cast(pa.float64())
    par = par.append_column("FracaoDoConjunto", pc.divide(n, par["TotalConjunto"].cast(pa.float64())))
    par = par.append_column("FracaoDoHexagono", pc.divide(n, par["TotalHex"].cast(pa.float64())))
    return par.select(
        ["CodConjunto", "Hex", "NEnderecos", "FracaoDoConjunto", "FracaoDoHexagono"]
    ).sort_by([("CodConjunto", "ascending"), ("Hex", "ascending")])


def construir_hexagonos(enderecos: pa.Table) -> pa.Table:
    """Contagem de endereços por hexágono, total e por código de espécie."""
    por_hex = _contar(enderecos, ["Hex"])
    colunas = {"Hex": por_hex["Hex"], "NEnderecos": por_hex["NEnderecos"]}
    for especie in range(1, 9):
        marcado = enderecos.append_column(
            "m", pc.equal(enderecos["CodEspecie"], especie).cast(pa.int64())
        )
        soma = marcado.group_by("Hex").aggregate([("m", "sum")])
        mapa = dict(zip(soma["Hex"].to_pylist(), soma["m_sum"].to_pylist()))
        colunas[f"NEspecie{especie}"] = pa.array(
            [mapa.get(h, 0) for h in por_hex["Hex"].to_pylist()], type=pa.int64()
        )
    centros = [h3.cell_to_latlng(h) for h in por_hex["Hex"].to_pylist()]
    colunas["CentroLat"] = pa.array([c[0] for c in centros], type=pa.float64())
    colunas["CentroLon"] = pa.array([c[1] for c in centros], type=pa.float64())
    return pa.table(colunas).sort_by("Hex")


def construir_conjuntos(
    codigos: list[str],
    nomes: list[str],
    poligonos: list[shapely.Geometry],
    enderecos: pa.Table,
    eventos_conjuntos: pa.Table,
) -> pa.Table:
    """Tabela de conjuntos com e sem polígono.

    `eventos_conjuntos` tem as colunas `CodConjunto`, `NomeConjunto`,
    `PrimeiroAno` e `UltimoAno`, vindas dos eventos.
    """
    contagem = _contar(enderecos.filter(pc.is_valid(enderecos["CodConjunto"])), ["CodConjunto"])
    n_enderecos = dict(zip(contagem["CodConjunto"].to_pylist(), contagem["NEnderecos"].to_pylist()))
    municipios = _municipio_predominante(enderecos)
    anos = {
        r["CodConjunto"]: (r["PrimeiroAno"], r["UltimoAno"]) for r in eventos_conjuntos.to_pylist()
    }
    linhas = []
    for cod, nome, geom in zip(codigos, nomes, poligonos):
        centro = shapely.centroid(geom)
        primeiro, ultimo = anos.get(cod, (None, None))
        linhas.append(
            {
                "CodConjunto": cod,
                "NomeConjunto": fold_text(pa.array([nome]))[0].as_py(),
                "TemPoligono": True,
                "AreaKm2": area_km2(geom),
                "CentroideLat": centro.y,
                "CentroideLon": centro.x,
                "CodMunicipioPredominante": municipios.get(cod),
                "NEnderecos": n_enderecos.get(cod, 0),
                "PrimeiroAnoEventos": primeiro,
                "UltimoAnoEventos": ultimo,
                "GeometriaWkb": shapely.to_wkb(geom),
            }
        )
    com_poligono = set(codigos)
    for r in eventos_conjuntos.to_pylist():
        if r["CodConjunto"] in com_poligono:
            continue
        linhas.append(
            {
                "CodConjunto": r["CodConjunto"],
                "NomeConjunto": r["NomeConjunto"],
                "TemPoligono": False,
                "AreaKm2": None,
                "CentroideLat": None,
                "CentroideLon": None,
                "CodMunicipioPredominante": None,
                "NEnderecos": 0,
                "PrimeiroAnoEventos": r["PrimeiroAno"],
                "UltimoAnoEventos": r["UltimoAno"],
                "GeometriaWkb": None,
            }
        )
    schema = pa.schema(
        [
            ("CodConjunto", pa.string()),
            ("NomeConjunto", pa.string()),
            ("TemPoligono", pa.bool_()),
            ("AreaKm2", pa.float64()),
            ("CentroideLat", pa.float64()),
            ("CentroideLon", pa.float64()),
            ("CodMunicipioPredominante", pa.string()),
            ("NEnderecos", pa.int64()),
            ("PrimeiroAnoEventos", pa.int16()),
            ("UltimoAnoEventos", pa.int16()),
            ("GeometriaWkb", pa.binary()),
        ]
    )
    return pa.Table.from_pylist(linhas, schema=schema).sort_by("CodConjunto")


def _municipio_predominante(enderecos: pa.Table) -> dict[str, str]:
    dentro = enderecos.filter(pc.is_valid(enderecos["CodConjunto"]))
    g = _contar(dentro, ["CodConjunto", "CodMunicipioIBGE"]).sort_by([("NEnderecos", "descending")])
    resultado: dict[str, str] = {}
    for cod, mun in zip(g["CodConjunto"].to_pylist(), g["CodMunicipioIBGE"].to_pylist()):
        resultado.setdefault(cod, mun)
    return resultado


def conjuntos_dos_eventos(eventos_dir: Path) -> pa.Table:
    """Códigos, nomes mais recentes e anos de ocorrência dos conjuntos nos eventos."""
    import pyarrow.dataset as ds

    eventos = ds.dataset(eventos_dir, format="parquet", partitioning="hive").to_table(
        columns=["CodConjUnidadeConsumidora", "DscConjuntoUnidadeConsumidora", "AnoInicio"]
    )
    g = eventos.group_by(["CodConjUnidadeConsumidora", "DscConjuntoUnidadeConsumidora"]).aggregate(
        [("AnoInicio", "min"), ("AnoInicio", "max")]
    )
    g = g.sort_by([("AnoInicio_max", "descending")])
    vistos: dict[str, dict] = {}
    for r in g.to_pylist():
        cod = r["CodConjUnidadeConsumidora"]
        d = vistos.setdefault(
            cod,
            {
                "CodConjunto": cod,
                "NomeConjunto": r["DscConjuntoUnidadeConsumidora"],
                "PrimeiroAno": r["AnoInicio_min"],
                "UltimoAno": r["AnoInicio_max"],
            },
        )
        d["PrimeiroAno"] = min(d["PrimeiroAno"], r["AnoInicio_min"])
        d["UltimoAno"] = max(d["UltimoAno"], r["AnoInicio_max"])
    return pa.Table.from_pylist(
        list(vistos.values()),
        schema=pa.schema(
            [
                ("CodConjunto", pa.string()),
                ("NomeConjunto", pa.string()),
                ("PrimeiroAno", pa.int16()),
                ("UltimoAno", pa.int16()),
            ]
        ),
    )


def build_geo(raw_dir: Path, silver_dir: Path) -> dict[str, int | float]:
    """Gera `enderecos`, `hexagonos`, `conjunto_hex` e `conjuntos` em `silver_dir`."""
    geodatabase = next((raw_dir / "aneel" / "bdgd").glob("*.gdb.zip"))
    codigos, nomes, poligonos = ler_poligonos_conjuntos(geodatabase)
    zips = sorted((raw_dir / "ibge" / "cnefe").glob("*.zip"))
    partes = []
    sobrepostos = 0
    for zip_cnefe in zips:
        tabela, sobre = construir_enderecos(ler_cnefe_zip(zip_cnefe), codigos, poligonos)
        sobrepostos += sobre
        partes.append(tabela)
    enderecos = pa.concat_tables(partes)

    destino_enderecos = silver_dir / "enderecos"
    destino_enderecos.mkdir(parents=True, exist_ok=True)
    pq.write_table(enderecos, destino_enderecos / "part-0.parquet", compression="zstd")

    conjunto_hex = construir_conjunto_hex(enderecos)
    hex_tabela = construir_hexagonos(enderecos)
    conjuntos = construir_conjuntos(
        codigos, nomes, poligonos, enderecos, conjuntos_dos_eventos(silver_dir / "eventos")
    )
    for nome, tabela in (("conjunto_hex", conjunto_hex), ("hexagonos", hex_tabela), ("conjuntos", conjuntos)):
        pasta = silver_dir / nome
        pasta.mkdir(parents=True, exist_ok=True)
        pq.write_table(tabela, pasta / "part-0.parquet", compression="zstd")

    com_conjunto = pc.sum(pc.is_valid(enderecos["CodConjunto"]).cast(pa.int64())).as_py()
    return {
        "enderecos": enderecos.num_rows,
        "enderecos_em_conjunto": com_conjunto,
        "enderecos_em_mais_de_um_poligono": sobrepostos,
        "hexagonos": hex_tabela.num_rows,
        "pares_conjunto_hex": conjunto_hex.num_rows,
        "conjuntos": conjuntos.num_rows,
        "conjuntos_sem_poligono": pc.sum(pc.invert(conjuntos["TemPoligono"]).cast(pa.int64())).as_py(),
    }
