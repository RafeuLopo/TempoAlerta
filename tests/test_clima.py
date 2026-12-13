import json
from datetime import date

import pyarrow as pa
import pytest
import requests
import shapely

from tempo_alerta import clima, silver_clima

UNIDADES = {api: unidade for api, (_, unidade, _) in silver_clima.COLUNAS.items()}


def resposta_api(inicio: str, horas: int, lat=-23.51, lon=-46.61, nulos=()):
    from datetime import datetime, timedelta

    t0 = datetime.fromisoformat(inicio)
    horario = {"time": [(t0 + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(horas)]}
    for api in silver_clima.COLUNAS:
        horario[api] = [None if api in nulos else float(h) for h in range(horas)]
    return {
        "latitude": lat,
        "longitude": lon,
        "elevation": 771.0,
        "hourly_units": {"time": "iso8601", **UNIDADES},
        "hourly": horario,
    }


class RespostaFalsa:
    def __init__(self, status=200, corpo=None, cabecalhos=None):
        self.status_code = status
        self._corpo = corpo or {}
        self.content = json.dumps(self._corpo).encode()
        self.text = json.dumps(self._corpo)
        self.headers = cabecalhos or {"X-RateLimit-Cost": "36.6", "X-RateLimit-Remaining": "500"}

    def json(self):
        return self._corpo

    def raise_for_status(self):
        raise requests.HTTPError(str(self.status_code))


class SessaoFalsa:
    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.chamadas = []

    def get(self, url, params=None, timeout=None):
        self.chamadas.append(params)
        item = self.respostas.pop(0) if self.respostas else RespostaFalsa(200, resposta_api(params["start_date"] + "T00:00", 24))
        if isinstance(item, Exception):
            raise item
        return item


def conjuntos_tabela():
    def poligono(lon, lat):
        return shapely.box(lon, lat, lon + 0.02, lat + 0.02).wkb

    linhas = [
        ("A", True, "3550308", poligono(-46.63, -23.55)),
        ("B", True, "3550308", poligono(-46.62, -23.54)),
        ("C", True, "3509007", poligono(-46.40, -23.40)),
        ("D", False, None, None),
    ]
    return pa.table(
        {
            "CodConjunto": [r[0] for r in linhas],
            "TemPoligono": [r[1] for r in linhas],
            "CodMunicipioPredominante": [r[2] for r in linhas],
            "GeometriaWkb": [r[3] for r in linhas],
        }
    )


def test_id_ponto_e_ponto_da_geometria():
    assert clima.id_ponto(-23.5, -46.6) == "-23.5_-46.6"
    lat, lon = clima.ponto_da_geometria(shapely.box(-46.64, -23.56, -46.62, -23.54))
    assert (lat, lon) == (-23.5, -46.6)


def test_pontos_ligam_conjuntos_com_poligono_e_filtram_municipio():
    todos = clima.construir_pontos(conjuntos_tabela())
    assert todos["CodConjunto"].to_pylist() == ["A", "B", "C"]
    assert todos["PontoId"].to_pylist()[0] == todos["PontoId"].to_pylist()[1]
    so_sp = clima.construir_pontos(conjuntos_tabela(), municipio="3550308")
    assert so_sp["CodConjunto"].to_pylist() == ["A", "B"]
    assert len(clima.pontos_distintos(todos)) == 2


def test_planejar_cobre_anos_fechados_e_ano_corrente(tmp_path):
    pontos = [("p1", -23.5, -46.6)]
    tarefas = clima.planejar(pontos, tmp_path, date(2021, 3, 10), ano_inicial=2020)
    assert [(t.inicio, t.fim) for t in tarefas] == [
        (date(2020, 1, 1), date(2020, 12, 31)),
        (date(2021, 1, 1), date(2021, 3, 10)),
    ]
    assert tarefas[0].arquivo.name == "2020.json"
    assert tarefas[1].arquivo.name == "2021_2021-03-10.json"


def test_planejar_pula_o_que_existe_e_completa_o_ano_corrente(tmp_path):
    pasta = tmp_path / "p1"
    pasta.mkdir()
    (pasta / "2020.json").write_text("{}")
    (pasta / "2021_2021-03-10.json").write_text("{}")
    pontos = [("p1", -23.5, -46.6)]
    assert clima.planejar(pontos, tmp_path, date(2021, 3, 10), ano_inicial=2020) == []
    tarefas = clima.planejar(pontos, tmp_path, date(2021, 3, 20), ano_inicial=2020)
    assert [(t.inicio, t.fim) for t in tarefas] == [(date(2021, 3, 11), date(2021, 3, 20))]


def test_baixar_grava_bruto_e_e_idempotente(tmp_path):
    pontos = [("p1", -23.5, -46.6)]
    tarefas = clima.planejar(pontos, tmp_path, date(2020, 12, 31), ano_inicial=2020)
    sessao = SessaoFalsa([RespostaFalsa(200, resposta_api("2020-01-01T00:00", 24))])
    resumo = clima.baixar(tarefas, tmp_path / "uso.txt", sessao, dormir=lambda s: None)
    assert resumo["baixadas"] == 1 and resumo["chamadas"] == 36.6
    arquivo = tmp_path / "p1" / "2020.json"
    assert json.loads(arquivo.read_text())["latitude"] == -23.51
    assert not list(tmp_path.glob("p1/*.tmp"))
    assert clima.planejar(pontos, tmp_path, date(2020, 12, 31), ano_inicial=2020) == []


def test_baixar_para_no_orcamento_diario_e_persiste_o_uso(tmp_path):
    pontos = [(f"p{i}", -23.5, -46.0 - i / 10) for i in range(300)]
    tarefas = clima.planejar(pontos, tmp_path, date(2020, 12, 31), ano_inicial=2020)
    relogio = [1_000_000.0]
    sessao = SessaoFalsa([])
    resumo = clima.baixar(
        tarefas, tmp_path / "uso.txt", sessao, dormir=lambda s: relogio.__setitem__(0, relogio[0] + s),
        agora=lambda: relogio[0],
    )
    assert resumo["parou_por_limite_diario"] is True
    assert resumo["chamadas"] <= clima.LIMITE_DIA * clima.FOLGA
    antes = resumo["baixadas"]
    segunda = clima.baixar(
        clima.planejar(pontos, tmp_path, date(2020, 12, 31), ano_inicial=2020),
        tmp_path / "uso.txt", SessaoFalsa([]), dormir=lambda s: None, agora=lambda: relogio[0],
    )
    assert segunda["baixadas"] == 0 and segunda["parou_por_limite_diario"] is True
    assert antes > 0


def test_baixar_espera_no_429_por_minuto_e_para_no_diario(tmp_path):
    pontos = [("p1", -23.5, -46.6)]
    tarefas = clima.planejar(pontos, tmp_path, date(2020, 12, 31), ano_inicial=2020)
    esperas = []
    sessao = SessaoFalsa(
        [
            RespostaFalsa(429, {"reason": "Minutely API request limit exceeded."}),
            RespostaFalsa(200, resposta_api("2020-01-01T00:00", 24)),
        ]
    )
    resumo = clima.baixar(tarefas, tmp_path / "uso.txt", sessao, dormir=esperas.append)
    assert resumo["baixadas"] == 1 and clima.ESPERA_ERRO_S in esperas

    outra = tmp_path / "outra"
    tarefas = clima.planejar(pontos, outra, date(2020, 12, 31), ano_inicial=2020)
    sessao = SessaoFalsa([RespostaFalsa(429, {"reason": "Daily API request limit exceeded."})])
    resumo = clima.baixar(tarefas, outra / "uso.txt", sessao, dormir=lambda s: None)
    assert resumo["baixadas"] == 0 and resumo["parou_por_limite_diario"] is True
    assert not (outra / "p1" / "2020.json").exists()


def test_baixar_tenta_de_novo_em_erro_de_rede(tmp_path):
    pontos = [("p1", -23.5, -46.6)]
    tarefas = clima.planejar(pontos, tmp_path, date(2020, 12, 31), ano_inicial=2020)
    sessao = SessaoFalsa(
        [requests.ConnectionError("falha"), RespostaFalsa(200, resposta_api("2020-01-01T00:00", 24))]
    )
    resumo = clima.baixar(tarefas, tmp_path / "uso.txt", sessao, dormir=lambda s: None)
    assert resumo["baixadas"] == 1


def gravar(pasta, nome, corpo):
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / nome).write_text(json.dumps(corpo), encoding="utf-8")


def test_ler_arquivo_padroniza_tipos_nomes_e_nulos(tmp_path):
    corpo = resposta_api("2020-01-01T00:00", 3, nulos=("cape",))
    corpo["hourly_units"]["wind_direction_10m"] = "�"
    gravar(tmp_path / "p1", "2020.json", corpo)
    t = silver_clima.ler_arquivo(tmp_path / "p1" / "2020.json", "p1")
    assert t.schema == silver_clima.ESQUEMA
    assert t["CapeJkg"].null_count == 3
    assert t["DataHora"].to_pylist()[1].isoformat() == "2020-01-01T01:00:00+00:00"
    assert t["Ano"].to_pylist() == [2020] * 3


def test_ler_arquivo_rejeita_unidade_inesperada(tmp_path):
    corpo = resposta_api("2020-01-01T00:00", 2)
    corpo["hourly_units"]["wind_speed_10m"] = "mp/h"
    gravar(tmp_path / "p1", "2020.json", corpo)
    with pytest.raises(ValueError, match="wind_speed_10m"):
        silver_clima.ler_arquivo(tmp_path / "p1" / "2020.json", "p1")


def test_consolidar_remove_horas_repetidas_e_conta_faltantes(tmp_path):
    pasta = tmp_path / "p1"
    gravar(pasta, "2021_2021-01-01.json", resposta_api("2021-01-01T00:00", 24))
    gravar(pasta, "2021_2021-01-02.json", resposta_api("2021-01-01T20:00", 28))
    t = silver_clima.consolidar(pasta, "p1")
    assert t.num_rows == 48
    assert silver_clima.horas_faltantes(t) == 0
    gravar(pasta, "2021_2021-01-05.json", resposta_api("2021-01-04T00:00", 24))
    t = silver_clima.consolidar(pasta, "p1")
    assert silver_clima.horas_faltantes(t) == 24


def test_build_clima_particiona_por_ano(tmp_path):
    raw, silver = tmp_path / "raw", tmp_path / "silver"
    gravar(raw / "p1", "2020.json", resposta_api("2020-12-31T22:00", 4))
    resumo = silver_clima.build_clima(raw, silver)
    assert resumo == {"pontos": 1, "linhas": 4, "horas_faltantes": 0}
    assert sorted(p.name for p in (silver / "clima").iterdir()) == ["Ano=2020", "Ano=2021"]


def test_build_antecipado_separa_uma_linha_por_antecedencia(tmp_path):
    import pyarrow.parquet as pq

    resposta = {
        "hourly_units": {"time": "iso8601", "precipitation": "mm", "precipitation_previous_day1": "mm"},
        "hourly": {
            "time": ["2026-01-01T00:00", "2026-01-01T01:00"],
            "precipitation": [1.0, 2.0],
            "precipitation_previous_day1": [3.0, None],
        },
    }
    gravar(tmp_path / "openmeteo" / "previsao_vespera", "p1.json", resposta)
    silver = tmp_path / "silver"
    assert silver_clima.build_antecipado(tmp_path / "openmeteo", silver) == {"linhas": 4}
    linhas = pq.read_table(silver / "clima_antecipado" / "part-0.parquet").to_pylist()
    assert [(r["AntecedenciaDias"], r["PrecipitacaoMm"]) for r in linhas] == [
        (0, 1.0), (0, 2.0), (1, 3.0), (1, None)
    ]


def test_modelo_alternativo_pede_suas_variaveis_e_gera_tabela_propria(tmp_path):
    pontos = [("p1", -23.5, -46.6)]
    raw, silver = tmp_path / "raw", tmp_path / "silver"
    tarefas = clima.planejar(pontos, raw, date(2021, 12, 31), modelo="gfs_seamless")
    assert [t.inicio.year for t in tarefas] == [2021]
    sessao = SessaoFalsa([RespostaFalsa(200, resposta_api("2021-01-01T00:00", 24))])
    clima.baixar(tarefas, tmp_path / "uso.txt", sessao, dormir=lambda s: None)
    assert sessao.chamadas[0]["models"] == "gfs_seamless"
    assert sessao.chamadas[0]["hourly"] == ",".join(clima.VARIAVEIS_ALTERNATIVAS)
    silver_clima.build_clima(raw, silver, "gfs_seamless")
    tabela = silver_clima.consolidar(raw / "p1", "p1", clima.VARIAVEIS_ALTERNATIVAS)
    assert "TemperaturaC" not in tabela.column_names and "VentoRajadaKmh" in tabela.column_names
    assert (silver / "clima_gfs" / "Ano=2021").is_dir()
