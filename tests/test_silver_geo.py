import h3
import numpy as np
import pyarrow as pa
import pytest
import shapely

from tempo_alerta import silver_geo as geo

LON0, LAT0 = -46.63, -23.55


def quadrado(lon, lat, lado=0.01):
    return shapely.box(lon, lat, lon + lado, lat + lado)


def test_area_km2_de_um_quadrado_de_centesimo_de_grau():
    area = geo.area_km2(quadrado(LON0, LAT0))
    esperado = (0.01 * 111.19) * (0.01 * 111.19 * np.cos(np.radians(LAT0 - 0.005)))
    assert abs(area - esperado) / esperado < 0.01


def test_atribuir_conjunto_dentro_fora_e_sobreposicao():
    a = quadrado(LON0, LAT0)
    b = quadrado(LON0 + 0.02, LAT0)
    c = quadrado(LON0 + 0.005, LAT0)  # sobrepõe parte de a
    lon = np.array([LON0 + 0.002, LON0 + 0.022, LON0 + 0.5, LON0 + 0.007])
    lat = np.array([LAT0 + 0.005] * 4)
    indice, sobrepostos = geo.atribuir_conjunto(lon, lat, [a, b, c])
    assert indice.tolist() == [0, 1, -1, 0]
    assert sobrepostos == 1


def cnefe_sintetico() -> pa.Table:
    lon = [LON0 + 0.002, LON0 + 0.003, LON0 + 0.022, LON0 + 0.5, None]
    lat = [LAT0 + 0.005, LAT0 + 0.005, LAT0 + 0.005, LAT0 + 0.005, LAT0]
    return pa.table(
        {
            "COD_UNICO_ENDERECO": ["1", "2", "3", "4", "5"],
            "COD_MUNICIPIO": ["3550308"] * 5,
            "COD_SETOR": ["S1", "S1", "S2", "S3", "S4"],
            "LATITUDE": pa.array(lat, type=pa.float64()),
            "LONGITUDE": pa.array(lon, type=pa.float64()),
            "COD_ESPECIE": pa.array([1, 1, 2, 1, 1], type=pa.int32()),
        }
    )


def enderecos_sinteticos():
    poligonos = [quadrado(LON0, LAT0), quadrado(LON0 + 0.02, LAT0)]
    tabela, sobrepostos = geo.construir_enderecos(cnefe_sintetico(), ["A", "B"], poligonos)
    return tabela, poligonos, sobrepostos


def test_enderecos_sem_coordenada_sao_descartados_e_fora_de_conjunto_ficam_nulos():
    tabela, _, sobrepostos = enderecos_sinteticos()
    linhas = {r["IdEndereco"]: r for r in tabela.to_pylist()}
    assert set(linhas) == {"1", "2", "3", "4"}
    assert linhas["1"]["CodConjunto"] == "A"
    assert linhas["3"]["CodConjunto"] == "B"
    assert linhas["4"]["CodConjunto"] is None
    assert sobrepostos == 0


@pytest.mark.parametrize("resolucao", geo.RESOLUCOES_H3)
def test_conjunto_hex_fracoes_somam_um(resolucao):
    tabela, _, _ = enderecos_sinteticos()
    ch = geo.construir_conjunto_hex(tabela, resolucao).to_pylist()
    assert {r["Resolucao"] for r in ch} == {resolucao}
    assert {h3.get_resolution(r["Hex"]) for r in ch} == {resolucao}
    por_conjunto: dict[str, float] = {}
    por_hex: dict[str, float] = {}
    for r in ch:
        por_conjunto[r["CodConjunto"]] = por_conjunto.get(r["CodConjunto"], 0) + r["FracaoDoConjunto"]
        por_hex[r["Hex"]] = por_hex.get(r["Hex"], 0) + r["FracaoDoHexagono"]
    assert all(abs(v - 1) < 1e-9 for v in por_conjunto.values())
    assert all(abs(v - 1) < 1e-9 for v in por_hex.values())
    assert sum(r["NEnderecos"] for r in ch) == 3


@pytest.mark.parametrize("resolucao", geo.RESOLUCOES_H3)
def test_hexagonos_contam_enderecos_e_especies(resolucao):
    tabela, _, _ = enderecos_sinteticos()
    h = geo.construir_hexagonos(tabela, resolucao)
    assert set(h["Resolucao"].to_pylist()) == {resolucao}
    assert sum(h["NEnderecos"].to_pylist()) == 4
    assert sum(h["NEspecie1"].to_pylist()) == 3
    assert sum(h["NEspecie2"].to_pylist()) == 1


def test_conjuntos_incluem_os_sem_poligono():
    tabela, poligonos, _ = enderecos_sinteticos()
    eventos = pa.table(
        {
            "CodConjunto": ["A", "Z"],
            "NomeConjunto": ["ITAQUERA", "EXTINTO"],
            "PrimeiroAno": pa.array([2018, 2018], type=pa.int16()),
            "UltimoAno": pa.array([2026, 2019], type=pa.int16()),
        }
    )
    conjuntos = geo.construir_conjuntos(["A", "B"], ["Itaquera", "Butantã"], poligonos, tabela, eventos)
    linhas = {r["CodConjunto"]: r for r in conjuntos.to_pylist()}
    assert set(linhas) == {"A", "B", "Z"}
    assert linhas["A"]["TemPoligono"] is True and linhas["A"]["NEnderecos"] == 2
    assert linhas["A"]["NomeConjunto"] == "ITAQUERA"
    assert linhas["B"]["NomeConjunto"] == "BUTANTA"
    assert linhas["Z"]["TemPoligono"] is False and linhas["Z"]["GeometriaWkb"] is None
    assert linhas["A"]["CodMunicipioPredominante"] == "3550308"


def test_verificar_cnefe_completo_lista_municipios_sem_arquivo():
    from pathlib import Path

    zips = [Path("3550308_SAO_PAULO.zip"), Path("3518800_GUARULHOS.zip")]
    faltando = geo.verificar_cnefe_completo(zips, {"3550308": 10, "3518800": 2, "3509007": 1})
    assert faltando == ["3509007"]
