import numpy as np
import pyarrow as pa
import pytest

from tempo_alerta import previsao


def test_faltas_recentes_usam_os_ultimos_dias():
    treinado = np.concatenate([np.full(400, 2.0), np.full(7, 9.0)])[None, :]
    treinado[0, -1] = 16.0

    r = previsao.faltas_recentes(treinado)

    normal = treinado[0, -365:].mean()
    assert r["normal_365d"][0] == pytest.approx(normal)
    assert r["faltas_1d_sobre_normal"][0] == pytest.approx(16 / normal)
    assert r["faltas_7d_sobre_normal"][0] == pytest.approx(10 / normal)


def test_habitual_e_a_media_do_ano_anterior():
    dias = np.array(["2025-12-30", "2025-12-31", "2026-01-01"], dtype="datetime64[D]")
    observado = np.array([[2.0, 4.0, 100.0]])

    assert previsao.habitual(observado, dias, 2026).tolist() == [3.0]
    with pytest.raises(ValueError, match="2023"):
        previsao.habitual(observado, dias, 2024)


def test_grade_alinha_ponto_e_hora():
    tabela = pa.table(
        {
            "PontoId": ["b", "a", "fora"],
            "DataHora": pa.array(
                np.array(["2026-01-01T01", "2026-01-01T00", "2026-01-01T00"], "datetime64[s]")
            ),
            "Valor": [2.0, 1.0, 9.0],
        }
    )

    r = previsao.grade(tabela, "Valor", ["a", "b"], np.datetime64("2026-01-01T00", "h"), 2)

    np.testing.assert_array_equal(r, [[1.0, np.nan], [np.nan, 2.0]])


def test_repetir_continua_depois_de_uma_falha():
    class Fim(Exception):
        pass

    esperas, mensagens, chamadas = [], [], []

    def executar():
        chamadas.append(1)
        if len(chamadas) == 1:
            raise RuntimeError("sem rede")

    def dormir(segundos):
        esperas.append(segundos)
        if len(esperas) == 2:
            raise Fim

    with pytest.raises(Fim):
        previsao.repetir(executar, 24, dormir=dormir, informar=mensagens.append)

    assert len(chamadas) == 2
    assert mensagens == ["Falha na execução: sem rede"]
    assert 0 < esperas[0] <= 24 * 3600
