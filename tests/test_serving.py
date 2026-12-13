import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

from tempo_alerta import regioes, serving


def test_avisos_seguem_os_limites_do_mapa():
    saida = serving.avisos(np.array([0.1, 0.25, 0.5, np.nan]))
    assert saida.tolist() == ["sem_aviso", "atencao", "alerta", None]


def test_gerar_junta_as_divisoes(tmp_path):
    for nivel in regioes.NIVEIS:
        pasta = tmp_path / "gold" / "ml" / "avaliacao" / "regioes" / nivel
        pasta.mkdir(parents=True)
        pq.write_table(
            pa.table(
                {"Regiao": ["A"], "Data": [1], "Observado": [2.0], "Normal": [1.0],
                 "Previsto": [3.0], "Chance": [0.6]}
            ),
            pasta / "previsoes.parquet",
        )
        pq.write_table(pa.table({"nivel": [nivel]}), pasta / "metricas.parquet")

    quadrado = lambda nivel, nomes: {n: shapely.box(0, 0, 1, 1) for n in nomes}
    resumo = serving.gerar(tmp_path, quadrado)

    assert resumo == {nome: len(regioes.NIVEIS) for nome in ("previsoes", "regioes", "metricas")}
    t = pq.read_table(tmp_path / "gold" / "serving" / "previsoes.parquet")
    assert set(t["Divisao"].to_pylist()) == set(regioes.NIVEIS)
    assert set(t["Aviso"].to_pylist()) == {"alerta"}
