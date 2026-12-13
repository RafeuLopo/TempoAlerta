"""Camada silver do clima: tabela por ponto e hora a partir do bruto do Open-Meteo.

Só limpa e padroniza: nomes de colunas, tipos, instante em UTC, remoção de horas repetidas
entre arquivos e verificação das unidades devolvidas pela API. Valores ausentes na origem
continuam nulos.

O `ecmwf_ifs` vai para `silver/clima`; cada modelo alternativo, para `silver/clima_<nome>`,
com o mesmo formato e só as variáveis baixadas para ele.

As previsões do GFS emitidas dias antes vão para `silver/clima_antecipado`, com uma linha por
ponto, hora e antecedência em dias; a antecedência 0 é a previsão de curtíssimo prazo.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from tempo_alerta.clima import MODELO, carregar_bruto, plano_do_modelo

COLUNAS = {
    "wind_speed_10m": ("VentoMedioKmh", "km/h", pa.float32()),
    "wind_gusts_10m": ("VentoRajadaKmh", "km/h", pa.float32()),
    "wind_direction_10m": ("VentoDirecaoGraus", "°", pa.float32()),
    "precipitation": ("PrecipitacaoMm", "mm", pa.float32()),
    "rain": ("ChuvaMm", "mm", pa.float32()),
    "temperature_2m": ("TemperaturaC", "°C", pa.float32()),
    "relative_humidity_2m": ("UmidadeRelativaPct", "%", pa.float32()),
    "dew_point_2m": ("PontoOrvalhoC", "°C", pa.float32()),
    "surface_pressure": ("PressaoSuperficieHpa", "hPa", pa.float32()),
    "pressure_msl": ("PressaoNivelMarHpa", "hPa", pa.float32()),
    "cloud_cover": ("NuvensPct", "%", pa.float32()),
    "cloud_cover_low": ("NuvensBaixasPct", "%", pa.float32()),
    "cape": ("CapeJkg", "J/kg", pa.float32()),
    "weather_code": ("CodigoTempoWmo", "wmo code", pa.int16()),
}


def esquema(variaveis: tuple[str, ...]) -> pa.Schema:
    return pa.schema(
        [
            ("PontoId", pa.string()),
            ("DataHora", pa.timestamp("s", tz="UTC")),
            *[(COLUNAS[api][0], COLUNAS[api][2]) for api in variaveis],
            ("LatitudeModelo", pa.float64()),
            ("LongitudeModelo", pa.float64()),
            ("ElevacaoM", pa.float32()),
            ("Ano", pa.int32()),
        ]
    )


ESQUEMA = esquema(tuple(COLUNAS))


def nome_tabela(modelo: str) -> str:
    return "clima" if modelo == MODELO else f"clima_{modelo.removesuffix('_seamless')}"


def _normalizar_unidade(u: str) -> str:
    """A API devolve símbolos que podem chegar com a codificação trocada."""
    return u.replace("�", "°")


def ler_arquivo(arquivo: Path, ponto: str, variaveis: tuple[str, ...] = tuple(COLUNAS)) -> pa.Table:
    """Converte um arquivo bruto em tabela, validando unidades e tamanho das séries."""
    bruto = carregar_bruto(arquivo)
    horario = bruto["hourly"]
    unidades = bruto["hourly_units"]
    for api in variaveis:
        esperada = COLUNAS[api][1]
        recebida = _normalizar_unidade(unidades[api])
        if recebida != esperada:
            raise ValueError(f"{arquivo}: unidade de {api} é {recebida!r}, esperado {esperada!r}")
    tempos = horario["time"]
    for api in variaveis:
        if len(horario[api]) != len(tempos):
            raise ValueError(f"{arquivo}: série {api} com tamanho diferente do tempo")
    instantes = [
        int(datetime.fromisoformat(t).replace(tzinfo=timezone.utc).timestamp()) for t in tempos
    ]
    n = len(tempos)
    colunas = {
        "PontoId": pa.array([ponto] * n, pa.string()),
        "DataHora": pa.array(instantes, pa.int64()).cast(pa.timestamp("s", tz="UTC")),
    }
    for api in variaveis:
        nome, _, tipo = COLUNAS[api]
        colunas[nome] = pa.array(horario[api], type=pa.float64()).cast(tipo)
    colunas["LatitudeModelo"] = pa.array([bruto["latitude"]] * n, pa.float64())
    colunas["LongitudeModelo"] = pa.array([bruto["longitude"]] * n, pa.float64())
    colunas["ElevacaoM"] = pa.array([bruto.get("elevation")] * n, pa.float32())
    colunas["Ano"] = pc.year(colunas["DataHora"]).cast(pa.int32())
    return pa.table(colunas, schema=esquema(variaveis))


def consolidar(raw_ponto: Path, ponto: str, variaveis: tuple[str, ...] = tuple(COLUNAS)) -> pa.Table:
    """Une os arquivos de um ponto; em horas repetidas vale o arquivo de maior data final."""
    arquivos = sorted(raw_ponto.glob("*.json"), key=lambda f: (f.stem[:4], f.stem))
    if not arquivos:
        return esquema(variaveis).empty_table()
    tabela = pa.concat_tables([ler_arquivo(f, ponto, variaveis) for f in arquivos])
    ordem = pc.sort_indices(tabela, sort_keys=[("DataHora", "ascending")])
    tabela = tabela.take(ordem)
    chaves = tabela["DataHora"].to_pylist()
    manter = [i for i in range(len(chaves)) if i == len(chaves) - 1 or chaves[i] != chaves[i + 1]]
    return tabela.take(pa.array(manter, pa.int64()))


def horas_faltantes(tabela: pa.Table) -> int:
    """Horas ausentes entre a primeira e a última de uma série de um único ponto."""
    if tabela.num_rows < 2:
        return 0
    t = sorted(v.timestamp() for v in tabela["DataHora"].to_pylist())
    esperado = int((t[-1] - t[0]) // 3600) + 1
    return esperado - len(t)


PASTAS_ANTECIPADAS = ("previsao_vespera", "previsao_antecipada")
SUFIXO_ANTECEDENCIA = "_previous_day"


def ler_antecipado(arquivo: Path, ponto: str) -> list[pa.Table]:
    """Uma tabela por antecedência presente no arquivo, validando as unidades."""
    bruto = carregar_bruto(arquivo)
    horario = bruto["hourly"]
    tempos = [
        int(datetime.fromisoformat(t).replace(tzinfo=timezone.utc).timestamp())
        for t in horario["time"]
    ]
    series: dict[int, dict[str, list]] = {}
    for chave, valores in horario.items():
        if chave == "time":
            continue
        api, _, dias = chave.partition(SUFIXO_ANTECEDENCIA)
        nome, esperada, _ = COLUNAS[api]
        recebida = _normalizar_unidade(bruto["hourly_units"][chave])
        if recebida != esperada:
            raise ValueError(f"{arquivo}: unidade de {chave} é {recebida!r}, esperado {esperada!r}")
        if len(valores) != len(tempos):
            raise ValueError(f"{arquivo}: série {chave} com tamanho diferente do tempo")
        series.setdefault(int(dias or 0), {})[nome] = valores
    n = len(tempos)
    return [
        pa.table(
            {
                "PontoId": pa.array([ponto] * n, pa.string()),
                "DataHora": pa.array(tempos, pa.int64()).cast(pa.timestamp("s", tz="UTC")),
                "AntecedenciaDias": pa.array([dias] * n, pa.int8()),
                **{
                    nome: pa.array(colunas[nome], pa.float64()).cast(pa.float32())
                    for nome, _, _ in COLUNAS.values()
                    if nome in colunas
                },
            }
        )
        for dias, colunas in sorted(series.items())
    ]


def build_antecipado(openmeteo_dir: Path, silver_dir: Path) -> dict[str, int]:
    """Gera `silver/clima_antecipado` a partir das pastas de `PASTAS_ANTECIPADAS`."""
    partes = [
        tabela
        for pasta in PASTAS_ANTECIPADAS
        for arquivo in sorted((openmeteo_dir / pasta).glob("*.json"))
        for tabela in ler_antecipado(arquivo, arquivo.stem)
    ]
    if not partes:
        raise FileNotFoundError(f"Nenhuma previsão antecipada em {openmeteo_dir}")
    tabela = pa.concat_tables(partes).sort_by(
        [("PontoId", "ascending"), ("AntecedenciaDias", "ascending"), ("DataHora", "ascending")]
    )
    destino = silver_dir / "clima_antecipado" / "part-0.parquet"
    destino.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(tabela, destino, compression="zstd")
    return {"linhas": tabela.num_rows}


def build_clima(raw_dir: Path, silver_dir: Path, modelo: str = MODELO) -> dict[str, int]:
    """Consolida os pontos de `raw_dir`, baixados do `modelo`, na tabela silver dele."""
    variaveis = plano_do_modelo(modelo)[1]
    pastas = sorted(p for p in raw_dir.iterdir() if p.is_dir())
    partes = []
    faltantes = 0
    for pasta in pastas:
        tabela = consolidar(pasta, pasta.name, variaveis)
        faltantes += horas_faltantes(tabela)
        partes.append(tabela)
    if not partes:
        raise FileNotFoundError(f"Nenhum ponto baixado em {raw_dir}")
    clima = pa.concat_tables(partes)
    destino = silver_dir / nome_tabela(modelo)
    pq.write_to_dataset(
        clima,
        root_path=destino,
        partition_cols=["Ano"],
        existing_data_behavior="delete_matching",
        basename_template="part-{i}.parquet",
    )
    return {"pontos": len(pastas), "linhas": clima.num_rows, "horas_faltantes": faltantes}
