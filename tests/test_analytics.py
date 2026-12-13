from datetime import datetime, timezone

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from tempo_alerta import analytics


def gravar(pasta, colunas):
    pasta.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table(colunas), pasta / "part-0.parquet")


def silver_sintetico(silver, conjunto_do_ultimo="B"):
    inicios = [datetime(2023, 5, 1, 10, 30), datetime(2024, 1, 1, 0, 15), datetime(2024, 1, 1, 0, 45)]
    gravar(
        silver / "eventos",
        {
            "IdRegistro": ["r1", "r2", "r3"],
            "IdOcorrencia": ["o1", "o2", "o2"],
            "CodConjUnidadeConsumidora": ["A", "A", conjunto_do_ultimo],
            "DscFatoGeradorOrigem": ["INTERNA"] * 3,
            "DscFatoGeradorTipo": ["NAO PROGRAMADA"] * 3,
            "DscFatoGeradorCausa": ["MEIO AMBIENTE"] * 3,
            "DscFatoGeradorDetalhe": pa.array([None, "VENTO", "VENTO"], pa.string()),
            "GrupoCausa": ["OUTRO_MEIO_AMBIENTE", "VENTO", "VENTO"],
            "HoraInicio": pa.array([i.replace(minute=0) for i in inicios], pa.timestamp("ms")),
            "DatInicioInterrupcao": pa.array(inicios, pa.timestamp("ms")),
            "DatFimInterrupcao": pa.array(inicios, pa.timestamp("ms")),
            "DuracaoMin": [60.0, 30.0, 30.0],
            "QtdConsumidoresAfetados": [10, 20, 30],
            "QtdConsumidoresAtivos": [900, 1000, 500],
            "ConsumidoresHora": [10.0, 10.0, 15.0],
            "NumNivelTensao": [13800] * 3,
            "ExpurgoInformado": [False] * 3,
            "AnoInicio": [2023, 2024, 2024],
        },
    )
    gravar(
        silver / "conjuntos",
        {"CodConjunto": ["A", "B"], "NomeConjunto": ["UM", "DOIS"], "GeometriaWkb": [b"", b""]},
    )
    gravar(silver / "conjunto_hex", {"Hex": ["h"]})
    gravar(silver / "hexagonos", {"Hex": ["h"]})
    gravar(silver / "populacao_hex", {"Hex": ["h"]})
    gravar(
        silver / "populacao_conjunto",
        {"CodConjunto": ["A", "B"], "Populacao": [60.0, 20.0], "Domicilios": [30.0, 10.0]},
    )
    gravar(
        silver / "clima",
        {"PontoId": ["p"], "DataHora": pa.array(
            [datetime(2024, 1, 1, 3, tzinfo=timezone.utc)], pa.timestamp("ms", tz="UTC"))},
    )
    gravar(silver / "clima_pontos", {"CodConjunto": ["A"], "PontoId": ["p"]})
    gravar(silver / "calendario", {"Data": [datetime(2024, 1, 1).date()]})


@pytest.fixture
def catalogo(tmp_path):
    silver_sintetico(tmp_path / "silver")
    resumo = analytics.build_analytics(tmp_path / "silver", tmp_path / "gold")
    with duckdb.connect(str(tmp_path / "gold" / "catalogo.duckdb"), read_only=True) as con:
        yield con, resumo


def linhas(con, consulta):
    return con.execute(consulta).fetchall()


def test_fato_preserva_os_registros_e_liga_causa_com_detalhe_nulo(catalogo):
    con, resumo = catalogo
    assert resumo["fato_interrupcao"] == 3
    assert resumo["dim_causa"] == 2
    assert linhas(
        con,
        "SELECT f.IdRegistro, c.GrupoCausa, c.Climatica FROM analytics.fato_interrupcao f "
        "JOIN analytics.dim_causa c USING (IdCausa) ORDER BY 1",
    ) == [("r1", "OUTRO_MEIO_AMBIENTE", True), ("r2", "VENTO", True), ("r3", "VENTO", True)]


def test_dim_conjunto_junta_populacao_e_usa_o_ultimo_ano_de_consumidores(catalogo):
    con, _ = catalogo
    assert linhas(
        con,
        "SELECT CodConjunto, Populacao, Domicilios, ConsumidoresAtivos, PontoId "
        "FROM analytics.dim_conjunto ORDER BY 1",
    ) == [("A", 60.0, 30.0, 1000.0, "p"), ("B", 20.0, 10.0, 500.0, None)]


def test_dim_tempo_cobre_todas_as_horas_e_marca_feriado(catalogo):
    con, resumo = catalogo
    dias = (datetime(2024, 1, 1) - datetime(2023, 5, 1)).days + 1
    assert resumo["dim_tempo"] == dias * 24
    assert linhas(
        con, "SELECT Hora, Feriado FROM analytics.dim_tempo WHERE HoraLocal = '2024-01-01 05:00'"
    ) == [(5, True)]


def test_agregados_contam_registros_e_ocorrencias_distintas(catalogo):
    con, _ = catalogo
    assert linhas(
        con,
        "SELECT NRegistros, NOcorrencias, ConsumidoresAfetados, ConsumidoresHora "
        "FROM analytics.agg_mes_causa WHERE Ano = 2024",
    ) == [(2, 1, 50, 25.0)]


def test_clima_por_conjunto_sai_em_hora_local(catalogo):
    con, _ = catalogo
    assert linhas(con, "SELECT CodConjunto, HoraLocal FROM silver.clima_conjunto") == [
        ("A", datetime(2024, 1, 1, 0))
    ]


def test_conjunto_ausente_na_dimensao_interrompe(tmp_path):
    silver_sintetico(tmp_path / "silver", conjunto_do_ultimo="Z")
    with pytest.raises(ValueError, match="sem conjunto"):
        analytics.build_analytics(tmp_path / "silver", tmp_path / "gold")


def test_conjunto_renumerado_entra_com_o_codigo_atual(tmp_path, monkeypatch):
    silver_sintetico(tmp_path / "silver", conjunto_do_ultimo="Z")
    consulta = analytics.CONSULTAS["fato_interrupcao"].replace("WHEN '16574' THEN '17112'", "WHEN 'Z' THEN 'B'")
    monkeypatch.setitem(analytics.CONSULTAS, "fato_interrupcao", consulta)
    analytics.build_analytics(tmp_path / "silver", tmp_path / "gold")
    with duckdb.connect(str(tmp_path / "gold" / "catalogo.duckdb"), read_only=True) as con:
        assert linhas(con, "SELECT CodConjunto FROM analytics.fato_interrupcao WHERE IdRegistro = 'r3'") == [("B",)]
