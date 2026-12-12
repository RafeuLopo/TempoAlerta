import zipfile

import pyarrow as pa
import pytest
import shapely

from tempo_alerta import censo


def zip_agregados(tmp_path, linhas):
    cab = '"CD_SETOR";"NM_MUN";"v0001";"v0002";"v0007"\r\n'
    corpo = "".join(f'"{s}";"S\xe3o Paulo";"{p}";"{d}";"{o}"\r\n' for s, p, d, o in linhas)
    caminho = tmp_path / "agregados.zip"
    with zipfile.ZipFile(caminho, "w") as zf:
        zf.writestr("agregados.csv", (cab + corpo).encode("latin-1"))
    return caminho


def test_ler_agregados_converte_e_anula_valores_nao_numericos(tmp_path):
    caminho = zip_agregados(tmp_path, [("350000000000001", "100", "40", "35"), ("350000000000002", ".", "5", "x")])
    t = censo.ler_agregados(caminho)
    assert t["CodSetor"].to_pylist() == ["350000000000001", "350000000000002"]
    assert t["Populacao"].to_pylist() == [100, None]
    assert t["DomiciliosOcupados"].to_pylist() == [35, None]


def enderecos(setores, hexes, especies, lat=None, lon=None):
    n = len(setores)
    return pa.table(
        {
            "CodSetor": setores,
            "Hex": hexes,
            "CodEspecie": pa.array(especies, pa.int32()),
            "Latitude": pa.array(lat or [-23.55] * n, pa.float64()),
            "Longitude": pa.array(lon or [-46.63] * n, pa.float64()),
        }
    )


def agregados(linhas):
    return pa.table(
        {
            "CodSetor": [l[0] for l in linhas],
            "Populacao": pa.array([l[1] for l in linhas], pa.int64()),
            "Domicilios": pa.array([l[2] for l in linhas], pa.int64()),
            "DomiciliosOcupados": pa.array([l[3] for l in linhas], pa.int64()),
        }
    )


def test_setor_efetivo_remove_sufixo_e_reatribui_pela_posicao():
    e = enderecos(
        ["111111111111111P", "999999999999999P", "999999999999999P"],
        ["h"] * 3,
        [1, 1, 1],
        lat=[-23.55, -23.551, -23.9],
        lon=[-46.63, -46.629, -46.0],
    )
    malha_cod = ["222222222222222"]
    malha_pol = [shapely.box(-46.64, -23.56, -46.62, -23.54)]
    setor, reatribuidos = censo.setor_efetivo(
        e, {"111111111111111", "222222222222222"}, malha_cod, malha_pol
    )
    assert setor.to_pylist() == ["111111111111111", "222222222222222", None]
    assert reatribuidos == 1


def test_distribuir_divide_o_setor_pelos_enderecos_residenciais():
    e = enderecos(["s1"] * 4 + ["s2"], ["a", "a", "b", "b", "b"], [1, 1, 1, 6, 1])
    setor = pa.array(["s1", "s1", "s1", "s1", "s2"])
    ag = agregados([("s1", 90, 30, 27), ("s2", 10, 4, 3)])
    t = censo.distribuir(e, setor, ag)
    por_hex = {r["Hex"]: r for r in t.to_pylist()}
    # s1: 3 endereços residenciais (2 em a, 1 em b); o de espécie 6 não pesa.
    assert por_hex["a"]["Populacao"] == pytest.approx(60)
    assert por_hex["b"]["Populacao"] == pytest.approx(30 + 10)
    assert por_hex["b"]["Domicilios"] == pytest.approx(10 + 4)
    assert por_hex["b"]["NSetores"] == 2
    assert sum(r["Populacao"] for r in t.to_pylist()) == pytest.approx(100)


def test_distribuir_usa_todos_os_enderecos_sem_residencial_e_ignora_sem_setor():
    e = enderecos(["s1", "s1", "x"], ["a", "b", "c"], [6, 6, 1])
    setor = pa.array(["s1", "s1", None])
    t = censo.distribuir(e, setor, agregados([("s1", 20, 8, 7)]))
    assert {r["Hex"]: r["Populacao"] for r in t.to_pylist()} == {"a": 10.0, "b": 10.0}


def test_distribuir_com_setor_de_valor_nulo_nao_gera_populacao():
    e = enderecos(["s1"], ["a"], [1])
    ag = pa.table(
        {
            "CodSetor": ["s1"],
            "Populacao": pa.array([None], pa.int64()),
            "Domicilios": pa.array([5], pa.int64()),
            "DomiciliosOcupados": pa.array([4], pa.int64()),
        }
    )
    t = censo.distribuir(e, pa.array(["s1"]), ag)
    assert t.to_pylist()[0]["Populacao"] == 0.0
    assert t.to_pylist()[0]["Domicilios"] == 5.0


def test_distribuir_por_conjunto_mantem_a_parcela_de_fora_na_linha_nula():
    e = enderecos(["s1"] * 4, ["h"] * 4, [1, 1, 1, 1]).append_column(
        "CodConjunto", pa.array(["A", "A", "B", None])
    )
    t = censo.distribuir(e, pa.array(["s1"] * 4), agregados([("s1", 80, 40, 36)]), "CodConjunto")
    assert {r["CodConjunto"]: r["Populacao"] for r in t.to_pylist()} == {"A": 40, "B": 20, None: 20}
