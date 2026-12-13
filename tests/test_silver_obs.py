import zipfile
from datetime import datetime, timezone

import pyarrow.parquet as pq

from tempo_alerta import silver_obs


def test_observacoes_saem_em_utc_e_kmh(tmp_path):
    raw, silver = tmp_path / "raw", tmp_path / "silver"
    (raw / "inmet").mkdir(parents=True)
    (raw / "metar").mkdir()
    cabecalho = ["REGIAO:;SE", "UF:;SP", "ESTACAO:;X", "CODIGO (WMO):;A701",
                 "LATITUDE:;-23,5", "LONGITUDE:;-46,6", "ALTITUDE:;1", "FUNDACAO:;01/01/00"]
    csv = [*cabecalho, "Data;Hora UTC;VENTO, RAJADA MAXIMA (m/s);",
           "2023/11/03;1800 UTC;10;", "2023/11/03;1900 UTC;-9999;", "2023/11/03;2000 UTC;;"]
    with zipfile.ZipFile(raw / "inmet" / "2023.zip", "w") as zf:
        zf.writestr("INMET_SE_SP_A701_X.CSV", "\n".join(csv).encode("latin-1"))
    (raw / "metar" / "SBSP_2023-11-03.csv").write_text(
        "station,valid,sknt,gust,peak_wind_gust,metar\n"
        "SBSP,2023-11-03 15:00,10,,,x\n"
        "SBSP,2023-11-03 16:00,10,30,,x\n",
        encoding="utf-8",
    )

    assert silver_obs.build_observacoes(raw, silver) == {"inmet": 3, "metar": 2}
    inmet = pq.read_table(silver / "obs_inmet" / "part-0.parquet").to_pylist()
    assert [r["RajadaKmh"] for r in inmet] == [36.0, None, None]
    assert inmet[0]["DataHora"] == datetime(2023, 11, 3, 18, tzinfo=timezone.utc)
    metar = pq.read_table(silver / "obs_metar" / "part-0.parquet").to_pylist()
    assert metar[0]["DataHora"] == datetime(2023, 11, 3, 18, tzinfo=timezone.utc)
    assert [round(r["VentoMaximoKmh"], 2) for r in metar] == [18.52, 55.56]
