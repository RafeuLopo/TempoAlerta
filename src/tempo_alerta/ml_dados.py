"""Camada gold/ml: features e rótulos por conjunto e hora.

Grava duas tabelas em `gold/ml`, ambas com a chave `(CodConjunto, Hora)` e ordenadas por ela:

- `features`: clima do ECMWF, chuva acumulada em 72 h, variação da pressão em 3 h, feriado e
  posição do conjunto. `avaliar-regioes` as resume por dia e região.
- `rotulos`: número de interrupções não programadas iniciadas na hora.

`Hora` é o início do intervalo `[Hora, Hora+1)`, em horário local. No Open-Meteo, a precipitação
e a rajada marcadas em `h` se referem ao intervalo que termina em `h`; por isso a linha de `Hora`
usa o clima marcado em `Hora+1`. Os acumulados incluem o próprio intervalo e os anteriores.
"""

from __future__ import annotations

from pathlib import Path

FUSO = "America/Sao_Paulo"
INICIO = "2020-01-01"

_CONSULTA_FEATURES = f"""
    WITH clima AS (
        SELECT k.CodConjunto,
               timezone('{FUSO}', c.DataHora) AS HoraClima,
               c.VentoRajadaKmh AS rajada,
               c.VentoMedioKmh AS vento,
               c.PrecipitacaoMm AS chuva,
               c.TemperaturaC AS temperatura,
               c.UmidadeRelativaPct AS umidade,
               c.PressaoNivelMarHpa AS pressao,
               sum(c.PrecipitacaoMm) OVER (
                   PARTITION BY k.CodConjunto ORDER BY c.DataHora
                   ROWS BETWEEN 71 PRECEDING AND CURRENT ROW
               )::FLOAT AS chuva_72h,
               (c.PressaoNivelMarHpa - lag(c.PressaoNivelMarHpa, 3) OVER (
                   PARTITION BY k.CodConjunto ORDER BY c.DataHora
               ))::FLOAT AS pressao_var_3h
        FROM silver.clima c
        JOIN silver.clima_pontos k USING (PontoId)
    )
    SELECT clima.* EXCLUDE (HoraClima),
           HoraClima - INTERVAL 1 HOUR AS Hora,
           t.Feriado::INT::FLOAT AS feriado,
           d.CentroideLat::FLOAT AS latitude,
           d.CentroideLon::FLOAT AS longitude
    FROM clima
    JOIN analytics.dim_conjunto d USING (CodConjunto)
    JOIN analytics.dim_tempo t ON t.HoraLocal = clima.HoraClima - INTERVAL 1 HOUR
    WHERE t.HoraLocal >= '{INICIO}'
    ORDER BY clima.CodConjunto, Hora
    """


_CONSULTA_ROTULOS = """
    WITH eventos AS (
        SELECT f.CodConjunto,
               f.HoraInicio AS Hora,
               count(DISTINCT f.IdOcorrencia) AS ocorrencias
        FROM analytics.fato_interrupcao f
        JOIN analytics.dim_causa c USING (IdCausa)
        WHERE c.GrupoCausa <> 'PROGRAMADA'
        GROUP BY ALL
    )
    SELECT x.CodConjunto,
           x.Hora,
           coalesce(e.ocorrencias, 0)::FLOAT AS ocorrencias
    FROM ml_features x
    LEFT JOIN eventos e USING (CodConjunto, Hora)
    ORDER BY x.CodConjunto, x.Hora
"""


def _literal(caminho: Path) -> str:
    return "'" + caminho.resolve().as_posix().replace("'", "''") + "'"


def build_ml(gold_dir: Path) -> dict[str, int]:
    """Gera `gold/ml/features` e `gold/ml/rotulos` a partir do catálogo de `gold-analytics`.

    Só entram horas com interrupções registradas até o fim do período (`dim_tempo`) e com clima.
    """
    import duckdb

    destino = gold_dir / "ml"
    resumo = {}
    with duckdb.connect(str(gold_dir / "catalogo.duckdb"), read_only=True) as con:
        for nome, sql in (("features", _CONSULTA_FEATURES), ("rotulos", _CONSULTA_ROTULOS)):
            arquivo = destino / nome / "part-0.parquet"
            arquivo.parent.mkdir(parents=True, exist_ok=True)
            con.execute(f"COPY ({sql}) TO {_literal(arquivo)} (FORMAT parquet, COMPRESSION zstd)")
            con.execute(
                f"CREATE TEMP VIEW ml_{nome} AS SELECT * FROM read_parquet({_literal(arquivo)})"
            )
            resumo[nome] = con.execute(f"SELECT count(*) FROM ml_{nome}").fetchall()[0][0]
    return resumo
