"""População e domicílios do Censo 2022 por hexágono e por conjunto.

Os agregados do IBGE são por setor censitário. Cada setor distribui seus totais pelos
destinos (hexágonos ou conjuntos) em proporção aos endereços residenciais do CNEFE
(espécies 1 e 2) que ele tem em cada um. Endereços cujo código de setor não existe nos agregados (códigos
preliminares do CNEFE) são reatribuídos ao setor da malha final que os contém.

Colunas dos agregados: v0001 = pessoas residentes, v0002 = domicílios, v0007 = domicílios
particulares ocupados.

A distribuição é feita em cada resolução H3 de `silver/enderecos`; a coluna `Resolucao`
identifica a de cada linha, e os totais valem dentro de cada uma. A distribuição por
conjunto parte do conjunto de cada endereço, sem passar pelos hexágonos.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import pyogrio.raw as ogr_raw
import shapely

from tempo_alerta.silver_geo import RESOLUCOES_H3

ESPECIES_RESIDENCIAIS = (1, 2)
COLUNAS_AGREGADOS = {
    "CD_SETOR": "CodSetor",
    "v0001": "Populacao",
    "v0002": "Domicilios",
    "v0007": "DomiciliosOcupados",
}
MEDIDAS = ("Populacao", "Domicilios", "DomiciliosOcupados")


def ler_agregados(zip_agregados: Path) -> pa.Table:
    """Setor, população, domicílios e domicílios ocupados; valores não numéricos viram nulos."""
    with zipfile.ZipFile(zip_agregados) as zf:
        nomes = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if len(nomes) != 1:
            raise ValueError(f"Esperado um CSV em {zip_agregados.name}, encontrado {nomes}")
        with zf.open(nomes[0]) as arquivo:
            bruto = pacsv.read_csv(
                arquivo,
                read_options=pacsv.ReadOptions(encoding="latin-1"),
                parse_options=pacsv.ParseOptions(delimiter=";"),
                convert_options=pacsv.ConvertOptions(
                    include_columns=list(COLUNAS_AGREGADOS),
                    column_types={c: pa.string() for c in COLUNAS_AGREGADOS},
                ),
            )
    colunas = {"CodSetor": bruto["CD_SETOR"]}
    for origem, destino in COLUNAS_AGREGADOS.items():
        if origem == "CD_SETOR":
            continue
        texto = bruto[origem]
        numerico = pc.if_else(pc.match_substring_regex(texto, r"^\d+$"), texto, None)
        colunas[destino] = pc.cast(numerico, pa.int64())
    return pa.table(colunas)


def ler_malha(setores: Path) -> tuple[list[str], list[shapely.Geometry]]:
    """Códigos e geometrias da malha final de setores."""
    _, _, geometrias, dados = ogr_raw.read(
        str(setores), columns=["CD_SETOR"], read_geometry=True
    )
    return [str(c) for c in dados[0]], list(shapely.from_wkb(geometrias))


def setor_efetivo(
    enderecos: pa.Table,
    setores_com_dados: set[str],
    malha_codigos: list[str],
    malha_poligonos: list[shapely.Geometry],
) -> tuple[pa.Array, int]:
    """Código de setor de 15 dígitos de cada endereço, existente nos agregados.

    O código do CNEFE perde o sufixo de letra. Se o resultado não está em
    `setores_com_dados`, usa o setor da malha que contém o ponto; sem correspondência,
    nulo. Retorna também quantos endereços foram reatribuídos pela posição.
    """
    base = pc.utf8_slice_codeunits(enderecos["CodSetor"], 0, 15)
    conhecido = pc.is_in(base, value_set=pa.array(sorted(setores_com_dados), pa.string()))
    resultado = pc.if_else(conhecido, base, None)
    faltam = np.flatnonzero(~conhecido.to_numpy(zero_copy_only=False))
    if len(faltam) == 0:
        return resultado, 0
    lat = enderecos["Latitude"].to_numpy()[faltam]
    lon = enderecos["Longitude"].to_numpy()[faltam]
    pontos = shapely.points(lon, lat)
    arvore = shapely.STRtree(malha_poligonos)
    ponto_idx, poligono_idx = arvore.query(pontos, predicate="within")
    candidato = np.full(len(faltam), None, dtype=object)
    codigos = np.array(malha_codigos, dtype=object)
    ordem = np.lexsort((poligono_idx, ponto_idx))
    ponto_idx, poligono_idx = ponto_idx[ordem], poligono_idx[ordem]
    primeiros = np.unique(ponto_idx, return_index=True)[1]
    candidato[ponto_idx[primeiros]] = codigos[poligono_idx[primeiros]]
    validos = [c if c in setores_com_dados else None for c in candidato]
    valores = resultado.to_pylist()
    reatribuidos = 0
    for posicao, codigo in zip(faltam.tolist(), validos):
        if codigo is not None:
            valores[posicao] = codigo
            reatribuidos += 1
    return pa.array(valores, pa.string()), reatribuidos


def distribuir(
    enderecos: pa.Table, setor: pa.Array, agregados: pa.Table, chave: str = "Hex"
) -> pa.Table:
    """Distribui os totais de cada setor pelos valores de `chave`, proporcionalmente aos endereços.

    `enderecos` tem as colunas `chave` e `CodEspecie`; `setor` é o setor de cada endereço.
    Endereços com `chave` nula contam no total do setor, e a parcela deles fica na linha nula.
    Em setor sem endereço residencial, o peso passa a ser o conjunto de todos os endereços.
    """
    base = pa.table({"Setor": setor, "Hex": enderecos[chave], "Especie": enderecos["CodEspecie"]})
    base = base.filter(pc.is_valid(base["Setor"]))
    residencial = pc.is_in(base["Especie"], value_set=pa.array(ESPECIES_RESIDENCIAIS, pa.int32()))
    base = base.append_column("Res", residencial.cast(pa.int64()))
    base = base.append_column("Todos", pa.array(np.ones(base.num_rows, dtype=np.int64)))

    por_par = base.group_by(["Setor", "Hex"]).aggregate([("Res", "sum"), ("Todos", "sum")])
    total = por_par.group_by("Setor").aggregate([("Res_sum", "sum"), ("Todos_sum", "sum")])
    total = total.rename_columns(
        [{"Res_sum_sum": "ResSetor", "Todos_sum_sum": "TodosSetor"}.get(n, n) for n in total.column_names]
    )
    por_par = por_par.join(total, "Setor")
    usa_res = pc.greater(por_par["ResSetor"], 0)
    peso = pc.if_else(usa_res, por_par["Res_sum"], por_par["Todos_sum"]).cast(pa.float64())
    denominador = pc.if_else(usa_res, por_par["ResSetor"], por_par["TodosSetor"]).cast(pa.float64())
    fracao = pc.divide(peso, denominador)
    por_par = por_par.append_column("Fracao", fracao)

    dados = agregados.rename_columns(["Setor", *MEDIDAS])
    por_par = por_par.join(dados, "Setor")
    saida = {"Hex": por_par["Hex"]}
    for medida in MEDIDAS:
        valor = pc.multiply(por_par["Fracao"], por_par[medida].cast(pa.float64()))
        saida[medida] = pc.fill_null(valor, 0.0)
    saida["NSetores"] = pa.array(np.ones(por_par.num_rows, dtype=np.int64))
    tabela = pa.table(saida)
    agrupado = tabela.group_by("Hex").aggregate(
        [(m, "sum") for m in MEDIDAS] + [("NSetores", "sum")]
    )
    agrupado = agrupado.rename_columns(
        ["Hex" if n == "Hex" else n.removesuffix("_sum") for n in agrupado.column_names]
    )
    agrupado = agrupado.select(["Hex", *MEDIDAS, "NSetores"]).sort_by("Hex")
    return agrupado.rename_columns([chave, *MEDIDAS, "NSetores"])


def build_censo(raw_dir: Path, silver_dir: Path) -> dict[str, int | float]:
    """Gera `silver/populacao_hex` e `silver/populacao_conjunto` a partir de `silver/enderecos` e dos agregados do Censo."""
    agregados = ler_agregados(next((raw_dir / "ibge" / "agregados").glob("*.zip")))
    enderecos = pq.read_table(
        silver_dir / "enderecos" / "part-0.parquet",
        columns=["CodSetor", *(f"Hex{r}" for r in RESOLUCOES_H3), "CodEspecie", "CodConjunto", "Latitude", "Longitude"],
    )
    codigos, poligonos = ler_malha(next((raw_dir / "ibge" / "setores").glob("*.gpkg")))
    setor, reatribuidos = setor_efetivo(
        enderecos, set(agregados["CodSetor"].to_pylist()), codigos, poligonos
    )
    partes = {}
    for r in RESOLUCOES_H3:
        parte = distribuir(enderecos.append_column("Hex", enderecos[f"Hex{r}"]), setor, agregados)
        partes[r] = parte.add_column(0, "Resolucao", pa.array(np.full(parte.num_rows, r, np.int8)))
    populacao = pa.concat_tables(partes.values())
    destino = silver_dir / "populacao_hex"
    destino.mkdir(parents=True, exist_ok=True)
    pq.write_table(populacao, destino / "part-0.parquet", compression="zstd")

    conjuntos = distribuir(enderecos, setor, agregados, chave="CodConjunto")
    conjuntos = conjuntos.filter(pc.is_valid(conjuntos["CodConjunto"]))
    destino = silver_dir / "populacao_conjunto"
    destino.mkdir(parents=True, exist_ok=True)
    pq.write_table(conjuntos, destino / "part-0.parquet", compression="zstd")

    usados = set(pc.unique(pc.drop_null(setor)).to_pylist())
    usados_tabela = agregados.filter(pc.is_in(agregados["CodSetor"], value_set=pa.array(sorted(usados))))
    return {
        **{f"hexagonos_res{r}": parte.num_rows for r, parte in partes.items()},
        "setores_distribuidos": len(usados),
        "enderecos_reatribuidos_por_posicao": reatribuidos,
        "enderecos_sem_setor": int(pc.sum(pc.is_null(setor).cast(pa.int64())).as_py()),
        "conjuntos": conjuntos.num_rows,
        "populacao_nos_conjuntos": round(pc.sum(conjuntos["Populacao"]).as_py()),
        "populacao_dos_setores": int(pc.sum(usados_tabela["Populacao"]).as_py()),
        **{
            f"populacao_nos_hexagonos_res{r}": round(pc.sum(parte["Populacao"]).as_py())
            for r, parte in partes.items()
        },
    }
