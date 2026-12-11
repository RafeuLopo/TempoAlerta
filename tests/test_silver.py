import datetime as dt

import pyarrow as pa
import pytest

from tempo_alerta import silver


def bronze_minimo(**sobrescritas) -> pa.Table:
    n = 2
    base = {
        "SigAgente": ["ELETROPAULO"] * n,
        "CodMunicipioIBGE": [None] * n,
        "CodInterrupcao": ["100-1", "100-1"],
        "CodConjUnidadeConsumidora": ["12922", "12922"],
        "DscConjuntoUnidadeConsumidora": ["ITAQUERA"] * n,
        "DscAlimentador": ["ITR 0108", "ITR 0110"],
        "DscSubestacao": ["ITAQUERA"] * n,
        "CodAlimentador": [None] * n,
        "CodSubestacao": [None] * n,
        "DscMotivoExpurgo": [None, "NAO HOUVE EXPURGO"],
        "DatInicioInterrupcao": [dt.datetime(2024, 1, 2, 6, 19, 45), dt.datetime(2024, 1, 2, 10, 31, 39)],
        "DatFimInterrupcao": [dt.datetime(2024, 1, 2, 8, 19, 45), dt.datetime(2024, 1, 2, 11, 31, 39)],
        "DscFatoGeradorOrigem": ["INTERNA"] * n,
        "DscFatoGeradorTipo": ["NAO PROGRAMADA"] * n,
        "DscFatoGeradorCausa": ["MEIO AMBIENTE", "PROPRIAS DO SISTEMA"],
        "DscFatoGeradorDetalhe": ["ARVORE OU VEGETACAO", "FALHA DE MATERIAL OU EQUIPAMENTO"],
        "NumNivelTensao": [13800] * n,
        "QtdConsumidoresAfetados": [60, 10],
        "QtdConsumidoresAtivos": [1000] * n,
        "AnoArquivo": [2024] * n,
    }
    base.update(sobrescritas)
    schema = pa.schema(
        [
            ("SigAgente", pa.string()),
            ("CodMunicipioIBGE", pa.string()),
            ("CodInterrupcao", pa.string()),
            ("CodConjUnidadeConsumidora", pa.string()),
            ("DscConjuntoUnidadeConsumidora", pa.string()),
            ("DscAlimentador", pa.string()),
            ("DscSubestacao", pa.string()),
            ("CodAlimentador", pa.string()),
            ("CodSubestacao", pa.string()),
            ("DscMotivoExpurgo", pa.string()),
            ("DatInicioInterrupcao", pa.timestamp("ms")),
            ("DatFimInterrupcao", pa.timestamp("ms")),
            ("DscFatoGeradorOrigem", pa.string()),
            ("DscFatoGeradorTipo", pa.string()),
            ("DscFatoGeradorCausa", pa.string()),
            ("DscFatoGeradorDetalhe", pa.string()),
            ("NumNivelTensao", pa.int32()),
            ("QtdConsumidoresAfetados", pa.int64()),
            ("QtdConsumidoresAtivos", pa.int64()),
            ("AnoArquivo", pa.int16()),
        ]
    )
    return pa.table(base, schema=schema)


@pytest.mark.parametrize(
    "origem,tipo,causa,detalhe,esperado",
    [
        ("INTERNA", "NAO PROGRAMADA", "MEIO AMBIENTE", "ARVORE OU VEGETACAO", "VEGETACAO"),
        ("INTERNA", "NAO PROGRAMADA", "MEIO AMBIENTE", "VENTO", "VENTO"),
        ("INTERNA", "NAO PROGRAMADA", "MEIO AMBIENTE", "DESCARGA ATMOSFERICA", "DESCARGA_ATMOSFERICA"),
        ("INTERNA", "NAO PROGRAMADA", "MEIO AMBIENTE", "ANIMAIS", "OUTRO_MEIO_AMBIENTE"),
        ("INTERNA", "NAO PROGRAMADA", "PROPRIAS DO SISTEMA", "FALHA DE MATERIAL OU EQUIPAMENTO", "EQUIPAMENTO"),
        ("INTERNA", "NAO PROGRAMADA", "PROPRIAS DO SISTEMA", "SOBRECARGA", "SOBRECARGA"),
        ("INTERNA", "NAO PROGRAMADA", "PROPRIAS DO SISTEMA", "NAO IDENTIFICADA", "OUTRA_DO_SISTEMA"),
        ("INTERNA", "NAO PROGRAMADA", "TERCEIROS", "ROUBO", "TERCEIROS"),
        ("INTERNA", "NAO PROGRAMADA", "FALHA OPERACIONAL", "ERRO DE OPERACAO", "FALHA_OPERACIONAL"),
        ("INTERNA", "PROGRAMADA", "ALTERACAO", "MELHORIA", "PROGRAMADA"),
        ("INTERNA", "PROGRAMADA", "ALTERACAO", "PARA MELHORIA", "PROGRAMADA"),
        ("EXTERNA", "NAO PROGRAMADA", "NAO CLASSIFICADA", "SEM DETALHAMENTO", "EXTERNA"),
        ("INTERNA", "NAO PROGRAMADA", "ALIVIO DE CARGA", "SEM DETALHAMENTO", "NAO_CLASSIFICADA"),
        (None, None, None, "SEM DETALHAMENTO", "DESCONHECIDA"),
    ],
)
def test_grupo_causa(origem, tipo, causa, detalhe, esperado):
    assert silver.grupo_causa(origem, tipo, causa, detalhe) == esperado


def test_colunas_derivadas():
    eventos = silver.construir_eventos(bronze_minimo()).to_pylist()
    primeiro = eventos[0]
    assert primeiro["IdOcorrencia"] == "100"
    assert primeiro["DuracaoMin"] == 120.0
    assert primeiro["ConsumidoresHora"] == 120.0
    assert primeiro["HoraInicio"] == dt.datetime(2024, 1, 2, 6, 0)
    assert primeiro["AnoInicio"] == 2024
    assert primeiro["GrupoCausa"] == "VEGETACAO"
    assert primeiro["ExpurgoInformado"] is None
    assert eventos[1]["ExpurgoInformado"] is False


def test_ids_de_registro_sao_unicos_e_estaveis():
    a = silver.construir_eventos(bronze_minimo())
    b = silver.construir_eventos(bronze_minimo())
    assert a["IdRegistro"].to_pylist() == b["IdRegistro"].to_pylist()
    silver.verificar_unicidade(a)


def test_colisao_de_id_gera_erro():
    iguais = bronze_minimo(
        DscAlimentador=["ITR 0108", "ITR 0108"],
        DatInicioInterrupcao=[dt.datetime(2024, 1, 2, 6, 19, 45)] * 2,
        DatFimInterrupcao=[dt.datetime(2024, 1, 2, 8, 19, 45)] * 2,
        DscFatoGeradorDetalhe=["VENTO", "VENTO"],
        QtdConsumidoresAfetados=[60, 60],
    )
    with pytest.raises(ValueError):
        silver.verificar_unicidade(silver.construir_eventos(iguais))


def test_registros_que_diferem_so_na_quantidade_de_consumidores_tem_ids_distintos():
    tabela = bronze_minimo(
        DscAlimentador=["ITR 0108", "ITR 0108"],
        DatInicioInterrupcao=[dt.datetime(2024, 1, 2, 6, 19, 45)] * 2,
        DatFimInterrupcao=[dt.datetime(2024, 1, 2, 8, 19, 45)] * 2,
        DscFatoGeradorDetalhe=["VENTO", "VENTO"],
        QtdConsumidoresAfetados=[870, 910],
    )
    eventos = silver.construir_eventos(tabela)
    silver.verificar_unicidade(eventos)
