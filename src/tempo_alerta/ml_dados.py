"""Camada gold/ml: features e rótulos por conjunto e hora.

Grava duas tabelas em `gold/ml`, ambas com a chave `(CodConjunto, Hora)` e ordenadas por ela:

- `features`: clima, acumulados, calendário e atributos do conjunto.
- `rotulos`: contagens das interrupções não programadas iniciadas na hora.

`Hora` é o início do intervalo `[Hora, Hora+1)`, em horário local. No Open-Meteo, a precipitação
e a rajada marcadas em `h` se referem ao intervalo que termina em `h`; por isso a linha de `Hora`
usa o clima marcado em `Hora+1`. Os acumulados incluem o próprio intervalo e os anteriores.

`consumidores` é a mediana de consumidores ativos do conjunto no ano anterior ao da linha, para
não usar informação posterior a ela; fica nula quando o conjunto não tem registros nesse ano.

`ocorrencias` conta todas as causas não programadas e se divide em `ocorrencias_clima`
(`VENTO`, `VEGETACAO` e `DESCARGA_ATMOSFERICA`) e `ocorrencias_demais`. As colunas com sufixo
`_vv` contam só os grupos `VENTO` e `VEGETACAO`.

Três grupos de features derivam da própria previsão:

- sinais de mudança rápida do tempo: variações de 1 a 6 h, razão entre rajada e vento médio e
  depressão do ponto de orvalho;
- janela centrada (`_janela`): máximos de três horas antes a três depois, o que tolera erro de
  horário da previsão. As horas seguintes vêm da previsão, disponível no instante de emissão,
  exceto nas últimas três do horizonte;
- área (`_area`): máximo e média entre todos os conjuntos na mesma hora.

Quando `silver/clima_gfs` ou `silver/clima_icon` existem, rajada, vento, chuva e CAPE desses
modelos entram como colunas `gfs_*` e `icon_*`, nulas onde o modelo não tem dado.
"""

from __future__ import annotations

from pathlib import Path

FUSO = "America/Sao_Paulo"
INICIO = "2020-01-01"
GRUPOS_VV = ("VENTO", "VEGETACAO")
GRUPOS_CLIMA = (*GRUPOS_VV, "DESCARGA_ATMOSFERICA")
MODELOS_ALTERNATIVOS = ("gfs", "icon")

_CENTRADA = "PARTITION BY CodConjunto ORDER BY HoraClima ROWS BETWEEN 3 PRECEDING AND 3 FOLLOWING"

_JANELA = "PARTITION BY CodConjunto ORDER BY HoraClima ROWS BETWEEN {} PRECEDING AND CURRENT ROW"


def _janela(horas: int) -> str:
    return _JANELA.format(horas - 1)


def _consulta_features(alternativos: list[str]) -> str:
    colunas_alt = "".join(
        f""",
               {m}.VentoRajadaKmh AS {m}_rajada,
               max({m}.VentoRajadaKmh) OVER ({_janela(6)}) AS {m}_rajada_6h,
               {m}.VentoMedioKmh AS {m}_vento,
               {m}.PrecipitacaoMm AS {m}_chuva,
               {m}.CapeJkg AS {m}_cape"""
        for m in alternativos
    )
    juncoes_alt = "".join(
        f"\n        LEFT JOIN silver.clima_{m} {m} "
        f"ON {m}.PontoId = k.PontoId AND {m}.DataHora = c.DataHora"
        for m in alternativos
    )
    return f"""
    WITH clima AS (
        SELECT k.CodConjunto,
               timezone('{FUSO}', c.DataHora) AS HoraClima,
               c.VentoRajadaKmh AS rajada,
               c.VentoMedioKmh AS vento,
               sin(radians(c.VentoDirecaoGraus))::FLOAT AS direcao_sen,
               cos(radians(c.VentoDirecaoGraus))::FLOAT AS direcao_cos,
               c.PrecipitacaoMm AS chuva,
               c.TemperaturaC AS temperatura,
               c.UmidadeRelativaPct AS umidade,
               c.PontoOrvalhoC AS orvalho,
               c.PressaoNivelMarHpa AS pressao,
               c.NuvensPct AS nuvens,
               sum(c.PrecipitacaoMm) OVER ({_janela(3)})::FLOAT AS chuva_3h,
               sum(c.PrecipitacaoMm) OVER ({_janela(6)})::FLOAT AS chuva_6h,
               sum(c.PrecipitacaoMm) OVER ({_janela(24)})::FLOAT AS chuva_24h,
               sum(c.PrecipitacaoMm) OVER ({_janela(72)})::FLOAT AS chuva_72h,
               max(c.VentoRajadaKmh) OVER ({_janela(3)}) AS rajada_3h,
               max(c.VentoRajadaKmh) OVER ({_janela(6)}) AS rajada_6h,
               max(c.VentoRajadaKmh) OVER ({_janela(24)}) AS rajada_24h,
               (c.PressaoNivelMarHpa - lag(c.PressaoNivelMarHpa, 3) OVER w)::FLOAT AS pressao_var_3h,
               (c.TemperaturaC - lag(c.TemperaturaC, 3) OVER w)::FLOAT AS temperatura_var_3h,
               (c.PressaoNivelMarHpa - lag(c.PressaoNivelMarHpa, 1) OVER w)::FLOAT AS pressao_var_1h,
               (c.PressaoNivelMarHpa - lag(c.PressaoNivelMarHpa, 6) OVER w)::FLOAT AS pressao_var_6h,
               (c.TemperaturaC - lag(c.TemperaturaC, 1) OVER w)::FLOAT AS temperatura_var_1h,
               (c.VentoRajadaKmh - lag(c.VentoRajadaKmh, 3) OVER w)::FLOAT AS rajada_var_3h,
               (c.VentoRajadaKmh / greatest(c.VentoMedioKmh, 1))::FLOAT AS razao_rajada_vento,
               (c.TemperaturaC - c.PontoOrvalhoC)::FLOAT AS depressao_orvalho,
               max(c.VentoRajadaKmh) OVER ({_CENTRADA}) AS rajada_janela,
               max(c.PrecipitacaoMm) OVER ({_CENTRADA}) AS chuva_janela,
               max(c.VentoRajadaKmh) OVER (PARTITION BY c.DataHora) AS rajada_area_max,
               avg(c.VentoRajadaKmh) OVER (PARTITION BY c.DataHora)::FLOAT AS rajada_area_media,
               max(c.PrecipitacaoMm) OVER (PARTITION BY c.DataHora) AS chuva_area_max,
               avg(c.PrecipitacaoMm) OVER (PARTITION BY c.DataHora)::FLOAT AS chuva_area_media{colunas_alt}
        FROM silver.clima c
        JOIN silver.clima_pontos k USING (PontoId){juncoes_alt}
        WINDOW w AS (PARTITION BY k.CodConjunto ORDER BY c.DataHora)
    ),
    ativos AS (
        SELECT CodConjUnidadeConsumidora AS CodConjunto,
               AnoInicio + 1 AS Ano,
               median(QtdConsumidoresAtivos)::FLOAT AS consumidores
        FROM silver.eventos
        GROUP BY ALL
    )
    SELECT clima.* EXCLUDE (HoraClima),
           HoraClima - INTERVAL 1 HOUR AS Hora,
           t.Hora::FLOAT AS hora_do_dia,
           t.Mes::FLOAT AS mes,
           t.DiaSemana::FLOAT AS dia_semana,
           t.Feriado::INT::FLOAT AS feriado,
           d.AreaKm2::FLOAT AS area_km2,
           d.Populacao::FLOAT AS populacao,
           d.NEnderecos::FLOAT AS enderecos,
           a.consumidores,
           d.CentroideLat::FLOAT AS latitude,
           d.CentroideLon::FLOAT AS longitude
    FROM clima
    JOIN analytics.dim_conjunto d USING (CodConjunto)
    JOIN analytics.dim_tempo t ON t.HoraLocal = clima.HoraClima - INTERVAL 1 HOUR
    LEFT JOIN ativos a ON a.CodConjunto = clima.CodConjunto AND a.Ano = year(t.HoraLocal)
    WHERE t.HoraLocal >= '{INICIO}'
    ORDER BY clima.CodConjunto, Hora
    """


_CONSULTA_ROTULOS = f"""
    WITH eventos AS (
        SELECT f.CodConjunto,
               f.HoraInicio AS Hora,
               count(DISTINCT f.IdOcorrencia) AS ocorrencias,
               sum(f.ConsumidoresAfetados) AS consumidores_afetados,
               sum(f.ConsumidoresHora) AS consumidores_hora,
               count(DISTINCT f.IdOcorrencia) FILTER (c.GrupoCausa IN {GRUPOS_CLIMA})
                   AS ocorrencias_clima,
               count(DISTINCT f.IdOcorrencia) FILTER (c.GrupoCausa IN {GRUPOS_VV}) AS ocorrencias_vv,
               sum(f.ConsumidoresAfetados) FILTER (c.GrupoCausa IN {GRUPOS_VV})
                   AS consumidores_afetados_vv,
               sum(f.ConsumidoresHora) FILTER (c.GrupoCausa IN {GRUPOS_VV}) AS consumidores_hora_vv
        FROM analytics.fato_interrupcao f
        JOIN analytics.dim_causa c USING (IdCausa)
        WHERE c.GrupoCausa <> 'PROGRAMADA'
        GROUP BY ALL
    )
    SELECT x.CodConjunto,
           x.Hora,
           coalesce(e.ocorrencias, 0)::FLOAT AS ocorrencias,
           coalesce(e.consumidores_afetados, 0)::FLOAT AS consumidores_afetados,
           coalesce(e.consumidores_hora, 0)::DOUBLE AS consumidores_hora,
           coalesce(e.ocorrencias_clima, 0)::FLOAT AS ocorrencias_clima,
           coalesce(e.ocorrencias - e.ocorrencias_clima, 0)::FLOAT AS ocorrencias_demais,
           coalesce(e.ocorrencias_vv, 0)::FLOAT AS ocorrencias_vv,
           coalesce(e.consumidores_afetados_vv, 0)::FLOAT AS consumidores_afetados_vv,
           coalesce(e.consumidores_hora_vv, 0)::DOUBLE AS consumidores_hora_vv
    FROM ml_features x
    LEFT JOIN eventos e USING (CodConjunto, Hora)
    ORDER BY x.CodConjunto, x.Hora
"""


def _literal(caminho: Path) -> str:
    return "'" + caminho.resolve().as_posix().replace("'", "''") + "'"


def build_ml(silver_dir: Path, gold_dir: Path) -> dict[str, int]:
    """Gera `gold/ml/features` e `gold/ml/rotulos` a partir do catálogo de `gold-analytics`.

    Só entram horas com interrupções registradas até o fim do período (`dim_tempo`) e com clima.
    """
    import duckdb

    alternativos = [m for m in MODELOS_ALTERNATIVOS if (silver_dir / f"clima_{m}").is_dir()]
    destino = gold_dir / "ml"
    with duckdb.connect(str(gold_dir / "catalogo.duckdb"), read_only=True) as con:
        for m in alternativos:
            arquivos = _literal(silver_dir / f"clima_{m}")[:-1] + "/**/*.parquet'"
            con.execute(
                f"CREATE TEMP VIEW clima_{m} AS "
                f"SELECT * FROM read_parquet({arquivos}, hive_partitioning = true)"
            )
        consulta = _consulta_features(alternativos)
        for m in alternativos:
            consulta = consulta.replace(f"silver.clima_{m} ", f"clima_{m} ")
        resumo = {}
        for nome, sql in (("features", consulta), ("rotulos", _CONSULTA_ROTULOS)):
            arquivo = destino / nome / "part-0.parquet"
            arquivo.parent.mkdir(parents=True, exist_ok=True)
            con.execute(f"COPY ({sql}) TO {_literal(arquivo)} (FORMAT parquet, COMPRESSION zstd)")
            con.execute(
                f"CREATE TEMP VIEW ml_{nome} AS SELECT * FROM read_parquet({_literal(arquivo)})"
            )
            resumo[nome] = con.execute(f"SELECT count(*) FROM ml_{nome}").fetchall()[0][0]
        resumo["modelos_alternativos"] = len(alternativos)
    return resumo
