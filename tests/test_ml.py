from datetime import datetime, timedelta, timezone

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tempo_alerta import ml_dados


def catalogo_sintetico(gold):
    """Um conjunto, com clima a cada hora de 2023-12-31 22h a 2024-01-02 (horário local)."""
    gold.mkdir(parents=True)
    inicio_utc = datetime(2024, 1, 1, 1, tzinfo=timezone.utc)
    horas = 30
    clima = pa.table(
        {
            "PontoId": ["p"] * horas,
            "DataHora": pa.array(
                [inicio_utc + timedelta(hours=h) for h in range(horas)], pa.timestamp("s", tz="UTC")
            ),
            **{
                nome: pa.array([float(h) for h in range(horas)], pa.float32())
                for nome in (
                    "VentoRajadaKmh", "VentoMedioKmh", "VentoDirecaoGraus", "PrecipitacaoMm",
                    "TemperaturaC", "UmidadeRelativaPct", "PontoOrvalhoC", "PressaoNivelMarHpa",
                    "NuvensPct",
                )
            },
        }
    )
    with duckdb.connect(str(gold / "catalogo.duckdb")) as con:
        con.execute("CREATE SCHEMA silver")
        con.execute("CREATE SCHEMA analytics")
        con.register("c", clima)
        con.execute("CREATE TABLE silver.clima AS SELECT * FROM c")
        con.execute("CREATE TABLE silver.clima_pontos AS SELECT 'A' AS CodConjunto, 'p' AS PontoId")
        con.execute(
            "CREATE TABLE analytics.dim_conjunto AS SELECT 'A' AS CodConjunto, 1.0 AS AreaKm2, "
            "2.0 AS Populacao, 3 AS NEnderecos, "
            "-23.5 AS CentroideLat, -46.6 AS CentroideLon"
        )
        con.execute(
            "CREATE TABLE analytics.dim_tempo AS SELECT h AS HoraLocal, hour(h) AS Hora, "
            "month(h) AS Mes, 0 AS DiaSemana, false AS Feriado FROM (SELECT unnest("
            "generate_series(TIMESTAMP '2023-12-31', TIMESTAMP '2024-01-01 23:00', "
            "INTERVAL 1 HOUR)) AS h)"
        )
        con.execute(
            "CREATE TABLE analytics.dim_causa AS SELECT * FROM (VALUES (1, 'VENTO'), "
            "(2, 'EQUIPAMENTO'), (3, 'PROGRAMADA')) t(IdCausa, GrupoCausa)"
        )
        con.execute(
            "CREATE TABLE analytics.fato_interrupcao AS SELECT 'A' AS CodConjunto, "
            "TIMESTAMP '2024-01-01 05:00' AS HoraInicio, o AS IdOcorrencia, c AS IdCausa, "
            "10 AS ConsumidoresAfetados, 5.0 AS ConsumidoresHora "
            "FROM (VALUES ('o1', 1), ('o1', 1), ('o2', 2), ('o3', 3)) t(o, c)"
        )


@pytest.fixture
def ml(tmp_path):
    catalogo_sintetico(tmp_path / "gold")
    resumo = ml_dados.build_ml(tmp_path / "gold")
    ler = lambda n: pq.read_table(tmp_path / "gold" / "ml" / n / "part-0.parquet").to_pylist()
    return resumo, ler("features"), ler("rotulos")


def test_features_usam_o_clima_do_fim_do_intervalo(ml):
    resumo, features, _ = ml
    assert resumo["features"] == resumo["rotulos"]
    assert features[0]["Hora"] == datetime(2023, 12, 31, 21)
    # O clima marcado em 01h local (índice 3 da série) descreve o intervalo que começa à 0h.
    linha = next(f for f in features if f["Hora"] == datetime(2024, 1, 1, 0))
    assert linha["rajada"] == 3.0
    assert linha["chuva_72h"] == 1 + 2 + 3
    assert linha["pressao_var_3h"] == 3.0


def test_rotulos_contam_ocorrencias_distintas_e_excluem_programadas(ml):
    _, _, rotulos = ml
    linha = next(r for r in rotulos if r["Hora"] == datetime(2024, 1, 1, 5))
    assert linha["ocorrencias"] == 2.0
    assert sum(r["ocorrencias"] for r in rotulos) == 2.0
