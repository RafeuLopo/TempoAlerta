"""Camada silver do calendário: uma linha por dia, com feriados do município de São Paulo.

Feriados nacionais e estaduais vêm do pacote `holidays`. Os municipais da capital (25 de
janeiro, Corpus Christi e, até 2023, 20 de novembro) são calculados aqui. Pontos
facultativos (Carnaval e similares) ficam em coluna própria.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import holidays
import pyarrow as pa
import pyarrow.parquet as pq

ESTADO = "SP"
IDIOMA = "pt_BR"
ESQUEMA = pa.schema(
    [
        ("Data", pa.date32()),
        ("Ano", pa.int16()),
        ("Mes", pa.int8()),
        ("DiaSemana", pa.int8()),
        ("FimDeSemana", pa.bool_()),
        ("Feriado", pa.bool_()),
        ("TipoFeriado", pa.string()),
        ("NomeFeriado", pa.string()),
        ("PontoFacultativo", pa.bool_()),
        ("NomePontoFacultativo", pa.string()),
    ]
)


def pascoa(ano: int) -> date:
    """Domingo de Páscoa (algoritmo gregoriano anônimo)."""
    a = ano % 19
    b, c = divmod(ano, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes, dia = divmod(h + l - 7 * m + 114, 31)
    return date(ano, mes, dia + 1)


def feriados_municipais(ano: int) -> dict[date, str]:
    """Feriados municipais da capital paulista no ano."""
    return {
        date(ano, 1, 25): "Aniversário da cidade de São Paulo",
        pascoa(ano) + timedelta(days=60): "Corpus Christi",
        date(ano, 11, 20): "Dia da Consciência Negra",
    }


def construir(ano_inicial: int, ano_final: int) -> pa.Table:
    anos = range(ano_inicial, ano_final + 1)
    nacionais = holidays.Brazil(years=anos, language=IDIOMA)
    estaduais = holidays.Brazil(subdiv=ESTADO, years=anos, language=IDIOMA)
    facultativos = holidays.Brazil(
        subdiv=ESTADO, years=anos, language=IDIOMA, categories=("optional",)
    )
    municipais: dict[date, str] = {}
    for ano in anos:
        municipais.update(feriados_municipais(ano))

    linhas = []
    dia = date(ano_inicial, 1, 1)
    while dia <= date(ano_final, 12, 31):
        if dia in nacionais:
            tipo, nome = "nacional", nacionais[dia]
        elif dia in estaduais:
            tipo, nome = "estadual", estaduais[dia]
        elif dia in municipais:
            tipo, nome = "municipal", municipais[dia]
        else:
            tipo, nome = None, None
        facultativo = facultativos.get(dia) if tipo is None else None
        linhas.append(
            {
                "Data": dia,
                "Ano": dia.year,
                "Mes": dia.month,
                "DiaSemana": dia.weekday(),
                "FimDeSemana": dia.weekday() >= 5,
                "Feriado": tipo is not None,
                "TipoFeriado": tipo,
                "NomeFeriado": nome,
                "PontoFacultativo": facultativo is not None,
                "NomePontoFacultativo": facultativo,
            }
        )
        dia += timedelta(days=1)
    return pa.Table.from_pylist(linhas, schema=ESQUEMA)


def build_calendario(silver_dir: Path, ano_inicial: int, ano_final: int) -> dict[str, int]:
    """Grava `silver/calendario` com os dias de `ano_inicial` a `ano_final`."""
    tabela = construir(ano_inicial, ano_final)
    destino = silver_dir / "calendario"
    destino.mkdir(parents=True, exist_ok=True)
    pq.write_table(tabela, destino / "part-0.parquet", compression="zstd")
    feriados = sum(tabela["Feriado"].to_pylist())
    return {"dias": tabela.num_rows, "feriados": feriados}
