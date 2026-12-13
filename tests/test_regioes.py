from datetime import datetime, timezone

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from tempo_alerta import antecedencia, regioes


def test_nome_da_regiao_separa_capital_por_zona_e_resto_por_sub_regiao():
    assert regioes.nome_da_regiao("zonas", "São Paulo", "Pinheiros", "1") == "Zona Oeste"
    assert regioes.nome_da_regiao("zonas", "São Paulo", "Itaquera", "1") == "Zona Leste"
    assert regioes.nome_da_regiao("zonas", "Diadema", "Diadema", "1") == "ABC"
    assert regioes.nome_da_regiao("zonas", None, None, "1") is None
    assert regioes.nome_da_regiao("sub_regioes", "São Paulo", "Sé", "1") == "Capital"


def test_pesos_repartem_o_conjunto_pelos_enderecos():
    enderecos = [("a", "Osasco", "Osasco", 30), ("a", "Diadema", "Diadema", 10),
                 ("b", "Diadema", "Diadema", 60)]
    nomes, contagem, media = regioes.pesos(enderecos, "municipios", ["a", "b"])
    assert nomes == ["Diadema", "Osasco"]
    np.testing.assert_allclose(contagem, [[0.25, 1.0], [0.75, 0.0]])
    np.testing.assert_allclose(media, [[1 / 7, 6 / 7], [1.0, 0.0]])


def test_regioes_atendidas_incluem_as_pequenas_e_excluem_as_de_borda():
    enderecos = [
        ("a", "X", "grande", 10_000),
        ("a", "X", "pequena", 10),
        ("a", "X", "borda", 10),
        (None, "X", "borda", 90),
    ]
    nomes, _, _, avaliada = regioes.regioes_atendidas(enderecos, "distritos", ["a"])
    assert nomes == ["X / grande", "X / pequena"]
    assert avaliada.tolist() == [True, False]


def test_media_anterior_nao_usa_o_proprio_dia_nem_os_do_atraso():
    valores = np.array([[1.0, 2.0, 4.0, 8.0, 16.0]])
    np.testing.assert_allclose(
        regioes.media_anterior(valores, 2), [[np.nan, np.nan, 1.5, 3.0, 6.0]]
    )
    np.testing.assert_allclose(
        regioes.media_anterior(valores, 2, atraso=2), [[np.nan, np.nan, np.nan, 1.5, 3.0]]
    )


def test_chance_de_dia_ruim_recupera_a_frequencia_observada():
    previsto = np.array([80.0] * 10 + [200.0] * 10)
    normal = np.full(20, 100.0)
    ruim = np.array([True] * 1 + [False] * 9 + [True] * 7 + [False] * 3)
    coef = regioes.ajustar_chance(previsto, normal, ruim)
    chance = regioes.chance_de_dia_ruim(coef, np.array([80.0, 200.0]), np.array([100.0, 100.0]))
    np.testing.assert_allclose(chance, [0.1, 0.7], atol=1e-3)


def test_cauda_de_poisson():
    saida = regioes.cauda_de_poisson(np.array([2.0, 2.0, 900.0]), np.array([0, 2, 900]))
    np.testing.assert_allclose(saida[:2], [1.0, 1 - 3 * np.exp(-2)])
    assert 0.45 < saida[2] < 0.55


def test_chance_considera_o_minimo_de_faltas():
    coef = np.array([0.0, 1.0, 0.0])
    # Mesma razão sobre o normal, em uma região pequena e em uma grande.
    pequena, grande = regioes.chance_de_dia_ruim(coef, np.array([2.0, 200.0]), np.array([1.0, 100.0]))
    assert pequena < 0.1 < 0.9 < grande


def test_vespera_e_acumulados_usam_so_o_dia_e_os_anteriores():
    clima = {nome: np.arange(1.0, 41.0)[None] for nome in ("rajada_max", "rajada_horas40", "chuva_soma")}
    saida = regioes.vespera_e_acumulados(clima)
    assert saida["rajada_max_vespera"][0, :3].tolist() == [1.0, 1.0, 2.0]
    assert saida["chuva_7d"][0, 9] == sum(range(4, 11))
    assert saida["chuva_30d"][0, 39] == sum(range(11, 41))


def test_matriz_de_soma_junta_os_distritos_da_zona():
    enderecos = [
        ("a", "São Paulo", "Sé", 5),
        ("a", "São Paulo", "Pinheiros", 5),
        ("b", "São Paulo", "Bela Vista", 5),
        ("b", None, None, 1),
    ]
    finas = regioes.pesos(regioes.unidades_finas(enderecos), "municipios", ["a", "b"], 0)[0]
    assert finas == ["São Paulo / Bela Vista", "São Paulo / Pinheiros", "São Paulo / Sé"]
    soma = regioes.matriz_de_soma(enderecos, "zonas", ["Centro", "Zona Oeste"], finas)
    assert soma.tolist() == [[1, 0, 1], [0, 1, 0]]


def test_ler_gfs_alinha_a_hora_local_e_deixa_nulo_o_que_falta(tmp_path):
    (tmp_path / "clima_pontos").mkdir()
    pq.write_table(
        pa.table({"CodConjunto": ["a"], "PontoId": ["p"]}),
        tmp_path / "clima_pontos" / "part-0.parquet",
    )
    (tmp_path / "clima_gfs").mkdir()
    # 04:00 UTC é 01:00 em São Paulo, o clima da hora que começa à meia-noite.
    pq.write_table(
        pa.table(
            {
                "PontoId": ["p"],
                "DataHora": pa.array([datetime(2024, 1, 2, 4, tzinfo=timezone.utc)], pa.timestamp("s", tz="UTC")),
                **{coluna: [30.0] for coluna in regioes.VARIAVEIS_GFS.values()},
            }
        ),
        tmp_path / "clima_gfs" / "part-0.parquet",
    )
    dias = np.array(["2024-01-01", "2024-01-02"], dtype="datetime64[D]")
    horas = regioes.ler_gfs(tmp_path, ["a"], dias)
    assert horas["rajada"][0, 1, 0] == 30.0
    assert np.isnan(horas["rajada"]).sum() == 47

    resumo = regioes.resumo_gfs(horas, np.array([[1.0]]))
    assert np.isnan(resumo["gfs_rajada_max"][0, 0])
    assert resumo["gfs_rajada_max"][0, 1] == 30.0


def test_entradas_antecipadas_usam_a_antecedencia_que_cada_dia_tinha_na_emissao():
    nomes = ("chuva_soma", "chuva_7d", "chuva_30d", "chuva_vespera", "faltas_1d_sobre_normal")
    curto = {nome: np.full((1, 3), 10.0) for nome in nomes}
    previstas = {h: {nome: np.full((1, 3), float(h)) for nome in nomes} for h in (1, 2)}
    um = antecedencia.entradas_antecipadas(curto, previstas, 1)
    assert (um["chuva_soma"][0, 2], um["chuva_vespera"][0, 2], um["chuva_7d"][0, 2]) == (1.0, 10.0, 1.0)
    dois = antecedencia.entradas_antecipadas(curto, previstas, 2)
    assert (dois["chuva_soma"][0, 2], dois["chuva_vespera"][0, 2]) == (2.0, 1.0)
    assert dois["chuva_7d"][0, 2] == 10.0 + (2.0 - 10.0) + (1.0 - 10.0)
    assert dois["faltas_1d_sobre_normal"][0, 2] == 10.0
