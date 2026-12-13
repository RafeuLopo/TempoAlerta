import datetime as dt
import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from tempo_alerta import api


@pytest.fixture
def cliente(tmp_path):
    pasta = tmp_path / "gold" / "serving"
    pasta.mkdir(parents=True)
    dias = [dt.date(2025, 1, 1), dt.date(2025, 1, 2)]

    def grava(nome, colunas):
        pq.write_table(pa.table(colunas), pasta / f"{nome}.parquet")

    grava(
        "previsoes",
        {
            "Divisao": ["zonas"] * 2 + ["area"] * 2,
            "Regiao": ["ABC"] * 2 + ["Área atendida"] * 2,
            "Data": dias * 2,
            "Previsto": [10.0, 30.0, 10.0, 30.0],
            "Observado": [8.0, 40.0, 8.0, 40.0],
            "Normal": [10.0] * 4,
            "Chance": [0.1, 0.9, float("nan"), 0.3],
        },
    )
    grava("regioes", {"Divisao": ["zonas"], "Regiao": ["ABC"], "GeoJson": ['{"type":"Polygon"}']})
    grava("metricas", {"nivel": ["zonas"], "ano_teste": [2025], "acerto_modelo": [0.5]})
    grava("clima", {"Data": dias, "Rajada": [20.0, 70.0], "Chuva": [0.0, 15.0]})
    grava(
        "clima_regioes",
        {
            "Divisao": ["zonas"] * 2 + ["area"] * 2,
            "Regiao": ["ABC"] * 2 + ["Área atendida"] * 2,
            "Data": dias * 2,
            "Rajada": [25.0, 80.0, 20.0, 70.0],
            "Chuva": [1.0, 18.0, 0.0, 15.0],
        },
    )
    grava(
        "historico",
        {"Divisao": ["zonas"] * 3, "Regiao": ["ABC"] * 3,
         "Data": [dias[0], dias[0], dias[1]],
         "GrupoCausa": ["VENTO", "PROGRAMADA", "VENTO"], "Ocorrencias": [3.0, 1.0, 2.0],
         "Registros": [4.0, 1.0, 2.0], "DuracaoMin": [600.0, 60.0, 120.0],
         "ConsumidoresAfetados": [50.0, 5.0, 10.0], "ConsumidoresHora": [200.0, 5.0, 20.0],
         "Longas": [1.0, 0.0, 0.0]},
    )
    grava("consumidores", {"Divisao": ["zonas"], "Regiao": ["ABC"], "Consumidores": [100.0]})
    return TestClient(api.criar_app(tmp_path))


def test_dia_traz_avisos_e_semana(cliente):
    corpo = cliente.get("/api/dias/2025-01-02?divisao=zonas").json()
    assert corpo["regioes"][0]["aviso"] == "alerta"
    assert corpo["clima"] == {"rajada": 70.0, "chuva": 15.0}
    assert (corpo["regioes"][0]["rajada"], corpo["regioes"][0]["chuva"]) == (80.0, 18.0)
    assert [s["alertas"] for s in corpo["semana"]] == [0, 1]


def test_chance_ausente_vira_nulo(cliente):
    corpo = cliente.get("/api/series/area", params={"regiao": "Área atendida"}).json()
    assert corpo["chance"] == [None, 0.3]
    assert corpo["aviso"] == [None, "atencao"]


def test_destaques_ordenam_pela_razao(cliente):
    assert cliente.get("/api/destaques?quantos=1").json()[0]["data"] == "2025-01-02"


def test_alertas_contam_so_os_dias_com_chance(cliente):
    # Um alerta, em um dia com 40 faltas para uma média de 10.
    [zonas] = cliente.get("/api/alertas").json()
    assert (zonas["alertas"], zonas["confirmados"], zonas["dias_ruins"]) == (1, 1, 1)


def test_historico_separa_o_periodo_do_total_por_ano(cliente):
    parametros = {"regiao": "ABC", "de": "2025-01-02", "ate": "2025-01-02"}
    corpo = cliente.get("/api/historico/zonas", params=parametros).json()
    assert [c["Ocorrencias"] for c in corpo["causas"]] == [2.0]
    assert (corpo["unidade"], corpo["serie"]) == ("dia", [{"Quando": "2025-01-02", "Ocorrencias": 2.0}])
    assert corpo["anos"] == [{"Ano": "2025", "Ocorrencias": 5.0}]


def test_panorama_soma_o_periodo_sem_as_programadas(cliente):
    [abc] = cliente.get("/api/panorama/zonas").json()
    assert (abc["consumidores"], abc["ConsumidoresHora"], abc["Longas"]) == (100.0, 220.0, 1.0)
    assert list(abc["causas"]) == ["VENTO"]
    [dia] = cliente.get("/api/panorama/zonas", params={"ate": "2025-01-01"}).json()
    assert dia["ConsumidoresHora"] == 200.0


@pytest.mark.parametrize(
    "caminho",
    ["/api/dias/2030-01-01", "/api/regioes/bairros", "/api/series/zonas?regiao=Norte"],
)
def test_pedido_desconhecido_devolve_404(cliente, caminho):
    assert cliente.get(caminho).status_code == 404


def test_cenario_sem_modelo_devolve_503(cliente):
    assert cliente.get("/api/cenario/2025-01-02").status_code == 503


def test_previsao_e_lida_do_arquivo_a_cada_pedido(cliente, tmp_path):
    assert cliente.get("/api/previsao").status_code == 503
    arquivo = tmp_path / "gold" / "serving" / "previsao.json"
    corpo = {"emitida_em": "2026-01-02T06:00-03:00", "faltas_ate": "2025-09-30",
             "divisoes": {"zonas": [{"data": "2026-01-02", "regioes": []}]}}
    arquivo.write_text(json.dumps(corpo), encoding="utf-8")

    resposta = cliente.get("/api/previsao?divisao=zonas").json()

    assert resposta["faltas_ate"] == "2025-09-30"
    assert resposta["dias"] == corpo["divisoes"]["zonas"]
    assert cliente.get("/api/previsao?divisao=area").status_code == 404


def test_superiores_ligam_distritos_e_municipios_as_zonas():
    pais = api.superiores(["São Paulo / Sé", "Santo André / Santo André"],
                          ["São Paulo", "Santo André"])
    assert pais["distritos"] == {"São Paulo / Sé": "Centro", "Santo André / Santo André": "ABC"}
    assert pais["municipios"] == {"Santo André": "ABC"}
