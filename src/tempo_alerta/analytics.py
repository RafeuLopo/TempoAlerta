"""Camada gold/analytics: esquema em estrela, agregados e catálogo DuckDB.

Tabelas geradas a partir do silver, em `gold/analytics/<nome>/part-0.parquet`:

- `fato_interrupcao`: um registro de interrupção por linha. Conjuntos que mudaram de código
  aparecem com o código atual (`CONJUNTOS_RENOMEADOS`).
- `dim_conjunto`: conjuntos com área, endereços, população, consumidores ativos e ponto de clima.
- `dim_causa`: combinações dos quatro níveis do fato gerador e o grupo de causa.
- `dim_tempo`: uma linha por hora local, do primeiro ao último dia com eventos.
- `agg_conjunto_dia_causa` e `agg_mes_causa`: somas por dia e conjunto, e por mês na área toda.

`NOcorrencias` conta ocorrências distintas dentro de cada linha do agregado. Uma ocorrência
pode atingir vários conjuntos e dias, então essa coluna não é somável entre linhas.

População e domicílios de cada conjunto vêm de `silver/populacao_conjunto`.

O catálogo `gold/catalogo.duckdb` expõe o silver e o gold como visões nos esquemas
`silver` e `analytics`. As visões guardam caminhos absolutos dos Parquet.
"""

from __future__ import annotations

from pathlib import Path

from tempo_alerta import calendario

FUSO = "America/Sao_Paulo"
GRUPOS_CLIMATICOS = ("VEGETACAO", "VENTO", "DESCARGA_ATMOSFERICA", "OUTRO_MEIO_AMBIENTE")
NIVEIS_CAUSA = (
    "DscFatoGeradorOrigem",
    "DscFatoGeradorTipo",
    "DscFatoGeradorCausa",
    "DscFatoGeradorDetalhe",
)
TABELAS_SILVER = (
    "eventos",
    "conjuntos",
    "conjunto_hex",
    "hexagonos",
    "populacao_hex",
    "populacao_conjunto",
    "clima",
    "clima_pontos",
    "calendario",
)

# Código antigo -> código atual de conjuntos renumerados pela distribuidora (Cambuci e Bandeirantes,
# em 2024). O polígono da BDGD existe só para o código atual.
CONJUNTOS_RENOMEADOS = {"16574": "17112", "12839": "17111"}

_CODIGO_ATUAL = "CASE e.CodConjUnidadeConsumidora {} ELSE e.CodConjUnidadeConsumidora END".format(
    " ".join(f"WHEN '{antigo}' THEN '{atual}'" for antigo, atual in CONJUNTOS_RENOMEADOS.items())
)

_MEDIDAS = """
    count(*) AS NRegistros,
    count(DISTINCT IdOcorrencia) AS NOcorrencias,
    sum(ConsumidoresAfetados)::BIGINT AS ConsumidoresAfetados,
    sum(ConsumidoresHora) AS ConsumidoresHora
"""

_MESMA_CAUSA = " AND ".join(f"e.{c} IS NOT DISTINCT FROM c.{c}" for c in NIVEIS_CAUSA)

# Ordem de construção: cada consulta só usa o silver e tabelas anteriores.
CONSULTAS = {
    "dim_causa": f"""
        SELECT row_number() OVER (ORDER BY {", ".join(NIVEIS_CAUSA)}, GrupoCausa)::SMALLINT AS IdCausa,
               *,
               GrupoCausa IN {GRUPOS_CLIMATICOS} AS Climatica
        FROM (SELECT DISTINCT {", ".join(NIVEIS_CAUSA)}, GrupoCausa FROM silver.eventos)
        ORDER BY IdCausa
    """,
    "fato_interrupcao": f"""
        SELECT e.IdRegistro,
               e.IdOcorrencia,
               {_CODIGO_ATUAL} AS CodConjunto,
               c.IdCausa,
               e.HoraInicio,
               e.DatInicioInterrupcao AS Inicio,
               e.DatFimInterrupcao AS Fim,
               e.DuracaoMin,
               e.QtdConsumidoresAfetados AS ConsumidoresAfetados,
               e.ConsumidoresHora,
               e.NumNivelTensao AS NivelTensao,
               e.ExpurgoInformado
        FROM silver.eventos e
        JOIN analytics.dim_causa c ON {_MESMA_CAUSA}
        ORDER BY e.HoraInicio, e.IdRegistro
    """,
    "dim_conjunto": f"""
        WITH ativos AS (
            SELECT CodConjUnidadeConsumidora AS CodConjunto,
                   median(QtdConsumidoresAtivos) AS ConsumidoresAtivos
            FROM silver.eventos
            GROUP BY CodConjUnidadeConsumidora, AnoInicio
            QUALIFY AnoInicio = max(AnoInicio) OVER (PARTITION BY CodConjUnidadeConsumidora)
        )
        SELECT s.* EXCLUDE (GeometriaWkb),
               p.Populacao,
               p.Domicilios,
               ativos.ConsumidoresAtivos,
               k.PontoId
        FROM silver.conjuntos s
        LEFT JOIN silver.populacao_conjunto p USING (CodConjunto)
        LEFT JOIN ativos USING (CodConjunto)
        LEFT JOIN silver.clima_pontos k USING (CodConjunto)
        ORDER BY s.CodConjunto
    """,
    "dim_tempo": """
        SELECT h.HoraLocal,
               d.Data,
               hour(h.HoraLocal)::TINYINT AS Hora,
               d.* EXCLUDE (Data)
        FROM (
            SELECT unnest(generate_series(
                       date_trunc('day', min(HoraInicio)),
                       date_trunc('day', max(HoraInicio)) + INTERVAL 23 HOUR,
                       INTERVAL 1 HOUR)) AS HoraLocal
            FROM silver.eventos
        ) h
        JOIN dias d ON d.Data = h.HoraLocal::DATE
        ORDER BY h.HoraLocal
    """,
    "agg_conjunto_dia_causa": f"""
        SELECT f.HoraInicio::DATE AS Data, f.CodConjunto, c.GrupoCausa, {_MEDIDAS}
        FROM analytics.fato_interrupcao f
        JOIN analytics.dim_causa c USING (IdCausa)
        GROUP BY ALL
        ORDER BY Data, f.CodConjunto, c.GrupoCausa
    """,
    "agg_mes_causa": f"""
        SELECT year(f.HoraInicio)::SMALLINT AS Ano,
               month(f.HoraInicio)::TINYINT AS Mes,
               c.GrupoCausa,
               {_MEDIDAS}
        FROM analytics.fato_interrupcao f
        JOIN analytics.dim_causa c USING (IdCausa)
        GROUP BY ALL
        ORDER BY Ano, Mes, c.GrupoCausa
    """,
}


def _literal(caminho: Path) -> str:
    return "'" + caminho.resolve().as_posix().replace("'", "''") + "'"


def _criar_visao(con, nome: str, pasta: Path) -> None:
    arquivos = pasta.resolve() / "**" / "*.parquet"
    con.execute(
        f"CREATE OR REPLACE VIEW {nome} AS "
        f"SELECT * FROM read_parquet({_literal(arquivos)}, hive_partitioning = true)"
    )


def build_analytics(silver_dir: Path, gold_dir: Path) -> dict[str, int]:
    """Gera as tabelas de `gold/analytics` e o catálogo; retorna as linhas por tabela."""
    import duckdb

    gold_dir.mkdir(parents=True, exist_ok=True)
    catalogo = gold_dir / "catalogo.duckdb"
    catalogo.unlink(missing_ok=True)
    resumo: dict[str, int] = {}
    with duckdb.connect(str(catalogo)) as con:
        con.execute("CREATE SCHEMA silver")
        con.execute("CREATE SCHEMA analytics")
        for nome in TABELAS_SILVER:
            _criar_visao(con, f"silver.{nome}", silver_dir / nome)

        primeiro, ultimo = con.execute(
            "SELECT year(min(HoraInicio)), year(max(HoraInicio)) FROM silver.eventos"
        ).fetchall()[0]
        con.register("dias", calendario.construir(primeiro, ultimo))

        for nome, consulta in CONSULTAS.items():
            destino = gold_dir / "analytics" / nome
            destino.mkdir(parents=True, exist_ok=True)
            arquivo = destino / "part-0.parquet"
            con.execute(f"COPY ({consulta}) TO {_literal(arquivo)} (FORMAT parquet, COMPRESSION zstd)")
            _criar_visao(con, f"analytics.{nome}", destino)
            resumo[nome] = con.execute(f"SELECT count(*) FROM analytics.{nome}").fetchall()[0][0]

        total = con.execute("SELECT count(*) FROM silver.eventos").fetchall()[0][0]
        if resumo["fato_interrupcao"] != total:
            raise ValueError(
                f"fato_interrupcao tem {resumo['fato_interrupcao']} linhas e silver/eventos, {total}"
            )
        orfaos = con.execute(
            "SELECT count(*) FROM analytics.fato_interrupcao f "
            "ANTI JOIN analytics.dim_conjunto d USING (CodConjunto)"
        ).fetchall()[0][0]
        if orfaos:
            raise ValueError(f"{orfaos} registros sem conjunto em dim_conjunto")

        con.execute(
            f"""
            CREATE VIEW silver.clima_conjunto AS
            SELECT k.CodConjunto,
                   timezone('{FUSO}', c.DataHora) AS HoraLocal,
                   c.* EXCLUDE (PontoId, DataHora)
            FROM silver.clima c
            JOIN silver.clima_pontos k USING (PontoId)
            """
        )
    return resumo
