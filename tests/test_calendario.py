from datetime import date

from tempo_alerta import calendario


def linha(tabela, dia):
    return next(r for r in tabela.to_pylist() if r["Data"] == dia)


def test_pascoa_em_anos_conhecidos():
    assert calendario.pascoa(2020) == date(2020, 4, 12)
    assert calendario.pascoa(2024) == date(2024, 3, 31)
    assert calendario.pascoa(2026) == date(2026, 4, 5)


def test_um_dia_por_data_e_dia_da_semana():
    t = calendario.construir(2024, 2024)
    assert t.num_rows == 366
    r = linha(t, date(2024, 1, 6))
    assert r["DiaSemana"] == 5 and r["FimDeSemana"] is True
    assert linha(t, date(2024, 1, 8))["FimDeSemana"] is False


def test_tipos_de_feriado():
    t = calendario.construir(2024, 2024)
    assert linha(t, date(2024, 9, 7))["TipoFeriado"] == "nacional"
    assert linha(t, date(2024, 7, 9))["TipoFeriado"] == "estadual"
    assert linha(t, date(2024, 1, 25))["TipoFeriado"] == "municipal"
    assert linha(t, date(2024, 5, 30))["NomeFeriado"] == "Corpus Christi"
    assert linha(t, date(2024, 1, 2))["Feriado"] is False


def test_consciencia_negra_e_municipal_antes_de_2024_e_nacional_depois():
    t = calendario.construir(2023, 2024)
    assert linha(t, date(2023, 11, 20))["TipoFeriado"] == "municipal"
    assert linha(t, date(2024, 11, 20))["TipoFeriado"] == "nacional"


def test_carnaval_e_ponto_facultativo_e_nao_feriado():
    t = calendario.construir(2024, 2024)
    r = linha(t, date(2024, 2, 13))
    assert r["Feriado"] is False
    assert r["PontoFacultativo"] is True
