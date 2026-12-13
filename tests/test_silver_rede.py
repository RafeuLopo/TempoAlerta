from pathlib import Path

import pyarrow as pa
import pytest

from tempo_alerta import silver_rede

MESES = {m: [100.0, 100.0, 100.0] for m in silver_rede.MESES}
CAMADAS = {
    "SSDMT": {"CONJ": ["A", "A"], "COMP": [1000.0, 3000.0], "TIP_CND": ["1", "2"],
              "ARE_LOC": ["UB", "NU"], "CTMT": ["x", "y"]},
    "SSDBT": {"CONJ": ["A"], "COMP": [1000.0], "TIP_CND": ["1"]},
    "RAMLIG": {"CONJ": ["A"], "COMP": [500.0]},
    "SEGCON": {"COD_ID": ["1", "2"], "ISO_FAS_1": ["10", "12"]},
    "PONNOT": {"CONJ": ["A"] * 12, "TIP_PN": ["POS"] * 10 + ["DRV"] * 2},
    "UNTRMT": {"CONJ": ["A", "A"], "POT_NOM": [50.0, 150.0]},
    "UNSEMT": {"CONJ": ["A", "A"], "P_N_OPE": ["A", "F"], "TLCD": ["1", "0"]},
    "UNSEBT": {"CONJ": ["A"]},
    "UCBT_tab": {"CONJ": ["A"] * 3, "CLAS_SUB": ["RE1", "RE2", "CO1"],
                 "SIT_ATIV": ["AT", "AT", "DS"], "CAR_INST": [1.0, 2.0, 9.0], **MESES},
    "UCMT_tab": {"CONJ": ["A"], "SIT_ATIV": ["AT"]},
    "UGBT_tab": {"CONJ": ["A"], "POT_INST": [5.0]},
}


@pytest.fixture
def resultado():
    pedidas = {}

    def ler(camada, colunas):
        pedidas[camada] = colunas
        return pa.table({c: CAMADAS[camada][c] for c in colunas})

    return silver_rede.agregar(ler).to_pylist(), pedidas


def test_agrega_por_conjunto(resultado):
    (linha,), _ = resultado
    assert linha["CodConjunto"] == "A"
    assert linha["KmMt"] == 4.0 and linha["Alimentadores"] == 2
    assert linha["FracaoMtRural"] == 0.75
    assert linha["FracaoMtIso10"] == 0.25 and linha["FracaoMtIso12"] == 0.75
    assert linha["Transformadores"] == 2 and linha["PotenciaTrafosKva"] == 200.0
    assert linha["Consumidores"] == 2 and linha["FracaoResidencial"] == 1.0
    assert linha["CargaInstalada"] == 3.0
    assert linha["EnergiaAnualMwh"] == pytest.approx(2.4)
    assert linha["ConsumidoresPorKmMt"] == 0.5


def test_nao_le_indicadores_de_interrupcao(resultado):
    _, pedidas = resultado
    lidas = [c for colunas in pedidas.values() for c in colunas]
    assert not [c for c in lidas if c.startswith(("DIC", "FIC", "SEMRED"))]


def test_ano_da_versao():
    assert silver_rede.ano_da_versao(Path("Enel_SP_390_2019-12-31_M10.gdb.zip")) == 2019
    with pytest.raises(ValueError):
        silver_rede.ano_da_versao(Path("ENEL_SP_390_2019-01-31_M10.gdb.zip"))
