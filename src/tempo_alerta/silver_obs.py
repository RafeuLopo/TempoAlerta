"""Camada silver das observações: rajadas medidas nas estações do INMET e nos boletins METAR.

Instantes em UTC e velocidades em km/h. O INMET fornece um arquivo zip por ano, com um CSV por
estação; o METAR é um CSV por aeroporto e dia, baixado com horários de America/Sao_Paulo.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pv
import pyarrow.parquet as pq

ESTACOES = {"A701": "Mirante", "A771": "Interlagos", "A755": "Barueri"}
# Rajadas fora de [0, 100) m/s são leituras inválidas.
RAJADA_MAXIMA_MS = 100
NO_EM_KMH = 1.852
# America/Sao_Paulo está em UTC-3 sem horário de verão desde 2019.
FUSO_METAR_S = 3 * 3600


def _numero(texto: str) -> float | None:
    texto = texto.strip().replace(",", ".")
    return float(texto) if texto else None


def ler_inmet(arquivo: Path) -> list[dict]:
    """Linhas horárias das estações de `ESTACOES` em um zip anual."""
    linhas_saida = []
    with zipfile.ZipFile(arquivo) as zf:
        for nome in zf.namelist():
            codigo = next((c for c in ESTACOES if f"_{c}_" in nome), None)
            if codigo is None:
                continue
            linhas = zf.read(nome).decode("latin-1").splitlines()
            cabecalho = dict(linha.split(";", 1) for linha in linhas[:8])
            lat, lon = (_numero(cabecalho[k].strip(";")) for k in ("LATITUDE:", "LONGITUDE:"))
            colunas = linhas[8].split(";")
            rajada = next(i for i, c in enumerate(colunas) if "RAJADA" in c.upper())
            for linha in linhas[9:]:
                campos = linha.split(";")
                v = _numero(campos[rajada])
                valida = v is not None and 0 <= v < RAJADA_MAXIMA_MS
                data = campos[0].replace("/", "-")
                linhas_saida.append(
                    {
                        "Codigo": codigo,
                        "Estacao": ESTACOES[codigo],
                        "DataHora": f"{data} {campos[1][:2]}:00",
                        "Latitude": lat,
                        "Longitude": lon,
                        "RajadaKmh": v * 3.6 if valida else None,
                    }
                )
    return linhas_saida


def ler_metar(arquivo: Path) -> pa.Table:
    """Boletins de um arquivo; sem grupo de rajada, `VentoMaximoKmh` é o vento médio."""
    tipos = {"valid": pa.timestamp("s"), "sknt": pa.float64(), "gust": pa.float64()}
    t = pv.read_csv(
        io.BytesIO(arquivo.read_bytes()),
        convert_options=pv.ConvertOptions(column_types=tipos, strings_can_be_null=True),
    )
    instante = pc.add(t["valid"].cast(pa.int64()), FUSO_METAR_S)
    return pa.table(
        {
            "Aeroporto": t["station"],
            "DataHora": instante.cast(pa.timestamp("s", tz="UTC")),
            "VentoMaximoKmh": pc.multiply(
                pc.max_element_wise(t["sknt"], t["gust"]), NO_EM_KMH
            ),
        }
    )


def _gravar(tabela: pa.Table, destino: Path) -> int:
    destino.mkdir(parents=True, exist_ok=True)
    pq.write_table(tabela, destino / "part-0.parquet", compression="zstd")
    return tabela.num_rows


def build_observacoes(raw_dir: Path, silver_dir: Path) -> dict[str, int]:
    """Gera `silver/obs_inmet` e `silver/obs_metar`."""
    zips = sorted((raw_dir / "inmet").glob("*.zip"))
    boletins = sorted((raw_dir / "metar").glob("*.csv"))
    if not zips or not boletins:
        raise FileNotFoundError(f"Faltam arquivos em {raw_dir / 'inmet'} ou {raw_dir / 'metar'}")
    linhas = [linha for arquivo in zips for linha in ler_inmet(arquivo)]
    inmet = pa.Table.from_pylist(linhas)
    instante = pc.strptime(inmet["DataHora"], format="%Y-%m-%d %H:%M", unit="s")
    inmet = inmet.set_column(
        inmet.column_names.index("DataHora"),
        "DataHora",
        instante.cast(pa.timestamp("s", tz="UTC")),
    ).sort_by([("Codigo", "ascending"), ("DataHora", "ascending")])
    metar = pa.concat_tables([ler_metar(a) for a in boletins]).sort_by(
        [("Aeroporto", "ascending"), ("DataHora", "ascending")]
    )
    return {
        "inmet": _gravar(inmet, silver_dir / "obs_inmet"),
        "metar": _gravar(metar, silver_dir / "obs_metar"),
    }
