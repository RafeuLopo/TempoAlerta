"""Camada silver da rede elétrica: uma linha por conjunto e versão do geodatabase (BDGD).

Cada geodatabase é uma fotografia da rede em 31/12 e gera `silver/rede_conjunto/Ano=AAAA/`.
Só as colunas de `COLUNAS` são lidas. Os indicadores de continuidade das unidades consumidoras
(`DIC`, `FIC`, `SEMRED`) medem as próprias interrupções e ficam fora dessa lista.

- Comprimentos vêm de `COMP`, em metros, e são gravados em km.
- `FracaoMtIso<código>` e `FracaoBtIso<código>` são frações do comprimento por código de isolação
  do condutor (`SEGCON.ISO_FAS_1`), o mesmo código do geodatabase.
- `Postes` conta os pontos notáveis, exceto as derivações (`TIP_PN = 'DRV'`), que só os
  geodatabases de 2019 e 2020 registram.
- Quantidades por consumidor usam as unidades consumidoras de baixa tensão ativas.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

MESES = tuple(f"ENE_{m:02d}" for m in range(1, 13))
COLUNAS = {
    "SSDMT": ("CONJ", "COMP", "TIP_CND", "ARE_LOC", "CTMT"),
    "SSDBT": ("CONJ", "COMP", "TIP_CND"),
    "RAMLIG": ("CONJ", "COMP"),
    "SEGCON": ("COD_ID", "ISO_FAS_1"),
    "PONNOT": ("CONJ", "TIP_PN"),
    "UNTRMT": ("CONJ", "POT_NOM"),
    "UNSEMT": ("CONJ", "P_N_OPE", "TLCD"),
    "UNSEBT": ("CONJ",),
    "UCBT_tab": ("CONJ", "CLAS_SUB", "SIT_ATIV", "CAR_INST", *MESES),
    "UCMT_tab": ("CONJ", "SIT_ATIV"),
    "UGBT_tab": ("CONJ", "POT_INST"),
}
CODIGOS_ISOLACAO = ("9", "10", "12")
# Camada -> nome nos geodatabases de esquema M10 (versões de 2019 e 2020), com as mesmas colunas.
NOMES_ANTIGOS = {"UNTRMT": "UNTRD"}

Leitor = Callable[[str, tuple[str, ...]], pa.Table]


def _fracoes_isolacao(prefixo: str) -> str:
    return ",\n".join(
        f"sum(l.COMP) FILTER (s.ISO_FAS_1 = '{c}') / sum(l.COMP) AS Fracao{prefixo}Iso{c}"
        for c in CODIGOS_ISOLACAO
    )


_ENERGIA = " + ".join(f"coalesce({m}, 0)" for m in MESES)

# Cada consulta devolve a coluna CONJ e uma linha por conjunto.
CONSULTAS = (
    f"""
    SELECT CONJ,
           sum(l.COMP) / 1000 AS KmMt,
           count(DISTINCT CTMT) AS Alimentadores,
           sum(l.COMP) FILTER (ARE_LOC = 'NU') / sum(l.COMP) AS FracaoMtRural,
           {_fracoes_isolacao("Mt")}
    FROM SSDMT l LEFT JOIN SEGCON s ON l.TIP_CND = s.COD_ID
    GROUP BY CONJ
    """,
    f"""
    SELECT CONJ, sum(l.COMP) / 1000 AS KmBt, {_fracoes_isolacao("Bt")}
    FROM SSDBT l LEFT JOIN SEGCON s ON l.TIP_CND = s.COD_ID
    GROUP BY CONJ
    """,
    "SELECT CONJ, sum(COMP) / 1000 AS KmRamal FROM RAMLIG GROUP BY CONJ",
    "SELECT CONJ, count(*) AS Postes FROM PONNOT WHERE TIP_PN IS DISTINCT FROM 'DRV' GROUP BY CONJ",
    """
    SELECT CONJ, count(*) AS Transformadores, sum(POT_NOM) AS PotenciaTrafosKva,
           avg(POT_NOM) AS PotenciaMediaTrafoKva
    FROM UNTRMT GROUP BY CONJ
    """,
    """
    SELECT CONJ, count(*) AS ChavesMt,
           avg((P_N_OPE = 'A')::INT) AS FracaoChavesAbertas,
           avg(coalesce(TLCD::VARCHAR = '1', false)::INT) AS FracaoChavesTelecomandadas
    FROM UNSEMT GROUP BY CONJ
    """,
    "SELECT CONJ, count(*) AS ChavesBt FROM UNSEBT GROUP BY CONJ",
    f"""
    SELECT CONJ, count(*) AS Consumidores,
           avg(starts_with(CLAS_SUB, 'RE')::INT) AS FracaoResidencial,
           avg(starts_with(CLAS_SUB, 'CO')::INT) AS FracaoComercial,
           avg(starts_with(CLAS_SUB, 'IN')::INT) AS FracaoIndustrial,
           avg(starts_with(CLAS_SUB, 'RU')::INT) AS FracaoRural,
           sum(CAR_INST) AS CargaInstalada,
           sum({_ENERGIA}) / 1000 AS EnergiaAnualMwh
    FROM UCBT_tab WHERE SIT_ATIV = 'AT' GROUP BY CONJ
    """,
    "SELECT CONJ, count(*) AS ConsumidoresMt FROM UCMT_tab WHERE SIT_ATIV = 'AT' GROUP BY CONJ",
    """
    SELECT CONJ, count(*) AS GeradoresBt, sum(POT_INST) AS PotenciaGeracaoBtKw
    FROM UGBT_tab GROUP BY CONJ
    """,
)

_DERIVADAS = """
    Transformadores / KmMt AS TrafosPorKmMt,
    Consumidores / KmMt AS ConsumidoresPorKmMt,
    Consumidores / Transformadores AS ConsumidoresPorTrafo,
    Postes / (KmMt + KmBt) AS PostesPorKm,
    ChavesMt / KmMt AS ChavesPorKmMt,
    EnergiaAnualMwh * 1000 / (PotenciaTrafosKva * 8760) AS CargaMediaDosTrafos,
    EnergiaAnualMwh / Consumidores AS EnergiaPorConsumidorMwh
"""


def agregar(ler: Leitor) -> pa.Table:
    """Monta a tabela por conjunto a partir das camadas entregues por `ler(camada, colunas)`."""
    import duckdb

    with duckdb.connect() as con:
        partes = []
        for camada, colunas in COLUNAS.items():
            con.register(camada, ler(camada, colunas))
        for i, consulta in enumerate(CONSULTAS):
            con.execute(f"CREATE TEMP TABLE p{i} AS {consulta}")
            partes.append(f"p{i}")
        juncoes = partes[0] + "".join(f" LEFT JOIN {p} USING (CONJ)" for p in partes[1:])
        return con.sql(
            f"SELECT CONJ::VARCHAR AS CodConjunto, * EXCLUDE (CONJ), {_DERIVADAS} "
            f"FROM {juncoes} WHERE CONJ IS NOT NULL ORDER BY CodConjunto"
        ).to_arrow_table()


def ler_geodatabase(arquivo: Path) -> Leitor:
    def ler(camada: str, colunas: tuple[str, ...]) -> pa.Table:
        import pyogrio

        antiga = NOMES_ANTIGOS.get(camada)
        if antiga and antiga in {nome for nome, _ in pyogrio.list_layers(str(arquivo))}:
            camada = antiga

        disponiveis = set(pyogrio.read_info(str(arquivo), layer=camada)["fields"])
        faltando = [c for c in colunas if c not in disponiveis]
        if faltando:
            raise ValueError(f"{arquivo.name}: camada {camada} sem as colunas {faltando}")
        _, tabela = pyogrio.read_arrow(
            str(arquivo), layer=camada, columns=list(colunas), read_geometry=False
        )
        return tabela.select(list(colunas))

    return ler


def ano_da_versao(arquivo: Path) -> int:
    achado = re.search(r"_(\d{4})-12-31_", arquivo.name)
    if not achado:
        raise ValueError(f"Nome sem data de referência em 31/12: {arquivo.name}")
    return int(achado.group(1))


def build_rede(raw_dir: Path, silver_dir: Path, anos: list[int] | None = None) -> dict[int, int]:
    """Gera uma partição por geodatabase de `raw/aneel/bdgd` e `raw/aneel/bdgd/historico`.

    Retorna o número de conjuntos por ano. `anos` restringe as versões processadas.
    """
    base = raw_dir / "aneel" / "bdgd"
    arquivos = {ano_da_versao(a): a for a in [*base.glob("*.gdb.zip"), *base.glob("historico/*.gdb.zip")]}
    resumo: dict[int, int] = {}
    for ano, arquivo in sorted(arquivos.items()):
        if anos and ano not in anos:
            continue
        tabela = agregar(ler_geodatabase(arquivo))
        destino = silver_dir / "rede_conjunto" / f"Ano={ano}"
        destino.mkdir(parents=True, exist_ok=True)
        pq.write_table(tabela, destino / "part-0.parquet", compression="zstd")
        resumo[ano] = tabela.num_rows
        print(f"ano={ano} conjuntos={tabela.num_rows}", flush=True)
    return resumo
