import datetime as dt

import numpy as np

from tempo_alerta import cenario, serving


def test_ajustar_chuva_multiplica_um_dia_chuvoso():
    chuva = np.zeros((2, 24))
    chuva[:, 3] = 10.0
    saida = cenario.ajustar_chuva(chuva, 10.0, 25.0)
    assert saida.sum(axis=1).tolist() == [25.0, 25.0]
    assert saida[0, 3] == 25.0


def test_ajustar_chuva_distribui_a_tarde_num_dia_seco():
    saida = cenario.ajustar_chuva(np.zeros((1, 24)), 0.0, 12.0)
    assert saida.sum() == 12.0
    assert np.flatnonzero(saida[0]).tolist() == list(range(14, 20))


def test_soma_72h_descarta_o_que_saiu_da_janela():
    horas = np.zeros((1, 100))
    horas[0, 0] = 5.0
    saida = cenario.soma_72h(horas)
    assert saida[0, 71] == 5.0 and saida[0, 72] == 0.0


def test_so_entradas_de_vento_e_chuva_mudam():
    assert cenario.depende_do_cenario("gfs_rajada_max")
    assert cenario.depende_do_cenario("chuva_30d")
    assert not cenario.depende_do_cenario("faltas_7d_sobre_normal")
    assert not cenario.depende_do_cenario("pressao_min")


def test_historico_reparte_o_conjunto_entre_regioes():
    dia = dt.date(2025, 1, 1)
    linhas = [("1", dia, "VENTO", 10, 20, 100, 40, 8, 4), ("9", dia, "VENTO", 5, 5, 5, 5, 5, 0)]
    saida = serving.historico_por_regiao(linhas, ["1"], ["A", "B"], np.array([[0.75], [0.25]]))
    assert saida["Regiao"].to_pylist() == ["A", "B"]
    assert saida["Data"].to_pylist() == [dia, dia]
    assert saida["ConsumidoresHora"].to_pylist() == [6.0, 2.0]
    assert saida["DuracaoMin"].to_pylist() == [75.0, 25.0]