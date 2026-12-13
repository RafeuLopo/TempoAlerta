import numpy as np

from tempo_alerta import regioes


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


def test_media_anterior_nao_usa_o_proprio_dia_nem_os_do_atraso():
    valores = np.array([[1.0, 2.0, 4.0, 8.0, 16.0]])
    np.testing.assert_allclose(
        regioes.media_anterior(valores, 2), [[np.nan, np.nan, 1.5, 3.0, 6.0]]
    )
    np.testing.assert_allclose(
        regioes.media_anterior(valores, 2, atraso=2), [[np.nan, np.nan, np.nan, 1.5, 3.0]]
    )


def test_chance_de_dia_ruim_recupera_a_frequencia_observada():
    razao = np.array([0.8] * 10 + [2.0] * 10)
    ruim = np.array([True] * 1 + [False] * 9 + [True] * 7 + [False] * 3)
    coef = regioes.ajustar_chance(razao, ruim)
    np.testing.assert_allclose(
        regioes.chance_de_dia_ruim(coef, np.array([0.8, 2.0])), [0.1, 0.7], atol=1e-4
    )
