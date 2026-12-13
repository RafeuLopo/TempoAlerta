from datetime import datetime, timedelta, timezone

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tempo_alerta import avaliacao, ml_dados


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
            "CREATE TABLE silver.eventos AS SELECT 'A' AS CodConjUnidadeConsumidora, a AS AnoInicio, "
            "n AS QtdConsumidoresAtivos FROM (VALUES (2022, 7), (2023, 9)) t(a, n)"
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
    resumo = ml_dados.build_ml(tmp_path / "silver", tmp_path / "gold")
    ler = lambda n: pq.read_table(tmp_path / "gold" / "ml" / n / "part-0.parquet").to_pylist()
    return resumo, ler("features"), ler("rotulos")


def test_features_usam_o_clima_do_fim_do_intervalo(ml):
    resumo, features, _ = ml
    assert resumo["features"] == resumo["rotulos"] and resumo["modelos_alternativos"] == 0
    assert features[0]["Hora"] == datetime(2023, 12, 31, 21)
    # O clima marcado em 01h local (índice 3 da série) descreve o intervalo que começa à 0h.
    linha = next(f for f in features if f["Hora"] == datetime(2024, 1, 1, 0))
    assert linha["rajada"] == 3.0
    assert linha["chuva_3h"] == 1 + 2 + 3
    assert linha["rajada_6h"] == 3.0
    # Linhas de 2023 usam os consumidores de 2022, e as de 2024, os de 2023.
    assert features[0]["consumidores"] == 7.0 and linha["consumidores"] == 9.0


def test_rotulos_contam_ocorrencias_distintas_e_excluem_programadas(ml):
    _, _, rotulos = ml
    linha = next(r for r in rotulos if r["Hora"] == datetime(2024, 1, 1, 5))
    assert linha["ocorrencias"] == 2.0
    assert linha["ocorrencias_vv"] == 1.0
    assert (linha["ocorrencias_clima"], linha["ocorrencias_demais"]) == (1.0, 1.0)
    assert linha["consumidores_afetados"] == 30.0
    assert linha["consumidores_hora_vv"] == 10.0
    assert sum(r["ocorrencias"] for r in rotulos) == 2.0


def test_desvio_de_poisson_e_captura():
    y = np.array([0.0, 0.0, 2.0, 1.0])
    assert avaliacao.desvio_poisson(y, np.maximum(y, 1e-12)) == pytest.approx(0, abs=1e-6)
    assert avaliacao.captura_no_topo(y, np.array([0.1, 0.2, 0.9, 0.3]), 0.25) == pytest.approx(2 / 3)


def test_climatologia_usa_so_o_treino():
    conjunto = np.array([0, 0, 1, 1])
    mes = np.array([1.0, 1.0, 1.0, 1.0])
    hora = np.array([0.0, 0.0, 0.0, 0.0])
    y = np.array([1.0, 100.0, 3.0, 100.0])
    treino = np.array([True, False, True, False])
    taxa, previsto = avaliacao.climatologia(conjunto, mes, hora, y, treino)
    assert taxa.tolist() == [1.0, 3.0]
    assert previsto.tolist() == [1.0, 1.0, 3.0, 3.0]


def test_avaliar_reconhece_o_sinal_do_clima(tmp_path):
    rng = np.random.default_rng(0)
    horas = np.arange("2022-01-01", "2024-01-01", dtype="datetime64[h]").astype("datetime64[us]")
    n = len(horas)
    rajada = rng.uniform(0, 1, n).astype(np.float32)
    y = rng.poisson(0.05 + 2.0 * (rajada > 0.9)).astype(np.float32)
    chave = {"CodConjunto": ["A"] * n, "Hora": pa.array(horas)}
    colunas = {c: np.zeros(n, np.float32) for c in avaliacao.CALENDARIO_E_CONJUNTO[:-1]}
    colunas["mes"] = np.ones(n, np.float32)
    for nome, tabela in (
        ("features", {**chave, **colunas, "rajada": rajada}),
        ("rotulos", {**chave, "ocorrencias_vv": y}),
    ):
        (tmp_path / nome).mkdir()
        pq.write_table(pa.table(tabela), tmp_path / nome / "part-0.parquet")

    linhas = avaliacao.avaliar(
        tmp_path, anos_teste=(2023,), rodadas=100, parametros={"min_data_in_leaf": 50, "learning_rate": 0.1}
    )
    m = {r["estimador"]: r for r in linhas}
    assert m["com_clima"]["desvio_poisson"] < 0.8 * m["sem_clima"]["desvio_poisson"]
    assert (tmp_path / "avaliacao" / "ocorrencias_vv" / "calibracao.parquet").exists()


def test_fator_nivel():
    assert avaliacao.fator_nivel(np.array([2.0, 4.0]), np.array([1.0, 2.0])) == 2.0
    assert avaliacao.fator_nivel(np.array([0.0]), np.array([0.5])) == 1.0


def test_somar_janelas_separa_conjuntos_e_alinha_a_meia_noite():
    hora = np.array(["2024-01-01T02", "2024-01-01T03", "2024-01-01T02"], dtype="datetime64[us]")
    (soma,) = avaliacao.somar_janelas(np.array([0, 0, 1]), hora, 3, np.array([1.0, 2.0, 4.0]))
    assert soma.tolist() == [1.0, 2.0, 4.0]
    (soma,) = avaliacao.somar_janelas(np.array([0, 0, 1]), hora, 6, np.array([1.0, 2.0, 4.0]))
    assert soma.tolist() == [3.0, 4.0]


def test_taxa_por_condicao_usa_so_o_treino_e_puxa_para_a_base():
    conjunto = np.array([0, 0, 0, 0])
    condicao = np.array([0, 0, 1, 1])
    y = np.array([0.0, 0.0, 4.0, 100.0])
    treino = np.array([True, True, True, False])
    sem_peso = avaliacao.taxa_por_condicao(conjunto, condicao, y, treino, peso=0.0)
    assert sem_peso.tolist() == [0.0, 0.0, 4.0, 4.0]
    com_peso = avaliacao.taxa_por_condicao(conjunto, condicao, y, treino, peso=1.0)
    assert com_peso[2] == pytest.approx((4.0 + 4.0) / 2)
