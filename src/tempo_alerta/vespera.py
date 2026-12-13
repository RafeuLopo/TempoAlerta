"""Desempenho do modelo por região quando o dia previsto usa a previsão feita na véspera.

O histórico de clima usado no treino é o da previsão de curtíssimo prazo. A API de rodadas
anteriores do Open-Meteo guarda a previsão emitida um dia antes para o GFS, mas não para o
ECMWF; por isso a diferença (véspera - curtíssimo prazo) do GFS é somada ao ECMWF e ao próprio
GFS. O CAPE e as entradas sobre dias anteriores ao previsto ficam com o curtíssimo prazo.

O modelo de cada nível é treinado nos anos anteriores a `ANO` e prevê `ANO` duas vezes, com os
dois climas. As medidas são a média de `SEMENTES` treinos.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from tempo_alerta import clima, regioes

URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
ANO = 2026
NIVEIS = ("zonas", "sub_regioes", "municipios", "distritos")
SEMENTES = 5
ATRASO_DIAS = 2
# Variável da API -> coluna das features.
VARIAVEIS = {
    "wind_gusts_10m": "rajada",
    "wind_speed_10m": "vento",
    "precipitation": "chuva",
    "temperature_2m": "temperatura",
    "relative_humidity_2m": "umidade",
    "pressure_msl": "pressao",
}
CUSTO_ESTIMADO = 25.0


def baixar(silver_dir: Path, raw_dir: Path, inicio: str, fim: str) -> int:
    """Baixa os pontos que faltam em `openmeteo/previsao_vespera`; devolve quantos baixou."""
    import requests

    pasta = raw_dir / "openmeteo" / "previsao_vespera"
    pasta.mkdir(parents=True, exist_ok=True)
    orcamento = clima.Orcamento(raw_dir / "openmeteo" / "_uso.txt")
    pontos = clima.pontos_distintos(pq.read_table(silver_dir / "clima_pontos" / "part-0.parquet"))
    baixados = 0
    for ponto, lat, lon in pontos:
        arquivo = pasta / f"{ponto}.json"
        if arquivo.exists():
            continue
        if not orcamento.cabe_no_dia(CUSTO_ESTIMADO):
            raise clima.LimiteDiario("Orçamento diário esgotado; a próxima execução retoma.")
        time.sleep(orcamento.espera_hora_s(CUSTO_ESTIMADO))
        resposta = requests.get(
            URL,
            timeout=120,
            params={
                "latitude": lat,
                "longitude": lon,
                "start_date": inicio,
                "end_date": fim,
                "models": "gfs_seamless",
                "timezone": "UTC",
                "hourly": ",".join(v + s for v in VARIAVEIS for s in ("", "_previous_day1")),
            },
        )
        resposta.raise_for_status()
        orcamento.registrar(float(resposta.headers.get("X-RateLimit-Cost", CUSTO_ESTIMADO)))
        parcial = arquivo.with_suffix(".json.tmp")
        parcial.write_bytes(resposta.content)
        parcial.replace(arquivo)
        baixados += 1
    return baixados


def diferencas(
    silver_dir: Path, raw_dir: Path, codigos: list[str], inicio: np.datetime64, horas: int
) -> dict[str, np.ndarray]:
    """Arrays conjunto × hora com véspera menos curtíssimo prazo; zero onde não há dado.

    O alinhamento é o das features: a hora H, local, usa o clima marcado em H+1.
    """
    tabela = pq.read_table(silver_dir / "clima_pontos" / "part-0.parquet")
    ponto_de = {r["CodConjunto"]: r["PontoId"] for r in tabela.to_pylist()}
    delta = {c: np.zeros((len(codigos), horas), np.float32) for c in VARIAVEIS.values()}
    deslocamento = np.timedelta64(regioes.FUSO_HORAS - 1, "h")
    for i, codigo in enumerate(codigos):
        arquivo = raw_dir / "openmeteo" / "previsao_vespera" / f"{ponto_de[codigo]}.json"
        serie = json.loads(arquivo.read_text(encoding="utf-8"))["hourly"]
        hora = np.array(serie["time"], dtype="datetime64[h]") + deslocamento
        k = (hora - inicio).astype(int)
        dentro = (k >= 0) & (k < horas)
        for api, coluna in VARIAVEIS.items():
            d = np.array(serie[f"{api}_previous_day1"], float) - np.array(serie[api], float)
            delta[coluna][i, k[dentro]] = np.nan_to_num(d)[dentro]
    return delta


def features_da_vespera(features: pa.Table, delta: dict[str, np.ndarray]) -> pa.Table:
    """Features com as diferenças somadas, incluindo as colunas derivadas de chuva e pressão."""
    forma = next(iter(delta.values())).shape

    def coluna(nome: str) -> np.ndarray:
        return features[nome].to_numpy(zero_copy_only=False).astype(np.float32).reshape(forma)

    novas = {nome: coluna(nome) + d for nome, d in delta.items()}
    for nome in ("rajada", "vento", "chuva"):
        novas[nome] = np.maximum(novas[nome], 0)
    novas["umidade"] = np.clip(novas["umidade"], 0, 100)
    soma = np.concatenate([np.zeros((forma[0], 1)), np.cumsum(delta["chuva"], axis=1, dtype=float)], axis=1)
    inicio = np.maximum(np.arange(forma[1]) + 1 - 72, 0)
    em_72h = (soma[:, 1:] - soma[:, inicio]).astype(np.float32)
    novas["chuva_72h"] = np.maximum(coluna("chuva_72h") + em_72h, 0)
    em_3h = delta["pressao"].copy()
    em_3h[:, 3:] -= delta["pressao"][:, :-3]
    novas["pressao_var_3h"] = coluna("pressao_var_3h") + em_3h
    for nome, valores in novas.items():
        features = features.set_column(
            features.column_names.index(nome), nome, pa.array(valores.ravel())
        )
    return features


def entradas_da_vespera(
    curto: dict[str, np.ndarray], vespera: dict[str, np.ndarray]
) -> dict[str, np.ndarray]:
    """Entradas do dia previsto com a previsão da véspera e as dos dias anteriores sem ela."""
    saida = dict(vespera)
    for nome in curto:
        if nome.endswith("_vespera"):
            saida[nome] = curto[nome]
    for nome in ("chuva_7d", "chuva_30d"):
        saida[nome] = curto[nome] + vespera["chuva_soma"] - curto["chuva_soma"]
    return saida


def avaliar(gold_dir: Path, silver_dir: Path, raw_dir: Path) -> list[dict]:
    """Uma linha por nível e clima, com as medidas de `ANO`."""
    import lightgbm as lgb

    colunas = ["CodConjunto", "Hora", "rajada", "vento", "chuva", "chuva_72h", "pressao",
               "pressao_var_3h", "temperatura", "umidade", "feriado"]
    features = pq.read_table(gold_dir / "ml" / "features" / "part-0.parquet", columns=colunas)
    rotulos = pq.read_table(gold_dir / "ml" / "rotulos" / "part-0.parquet", columns=["ocorrencias"])
    codigos = features["CodConjunto"].unique().to_pylist()
    horas = features.num_rows // len(codigos)
    dias = features["Hora"].slice(0, horas // 24 * 24).to_numpy()[::24].astype("datetime64[D]")
    ano = dias.astype("datetime64[Y]").astype(int) + 1970
    por_conjunto = rotulos["ocorrencias"].to_numpy().reshape(len(codigos), -1)
    por_conjunto = por_conjunto[:, : len(dias) * 24].reshape(len(codigos), len(dias), 24).sum(axis=2)

    baixar(silver_dir, raw_dir, f"{ANO - 1}-12-25", str(dias[-1]))
    inicio = features["Hora"].to_numpy()[0].astype("datetime64[h]")
    delta = diferencas(silver_dir, raw_dir, codigos, inicio, horas)
    vespera = features_da_vespera(features, delta)
    gfs = regioes.ler_gfs(silver_dir, codigos, dias)
    gfs_vespera = dict(gfs)
    for nome in ("rajada", "vento", "chuva"):
        d = delta[nome][:, : len(dias) * 24].reshape(len(codigos), len(dias), 24)
        gfs_vespera[nome] = np.maximum(gfs[nome] + d, 0).astype(np.float32)

    enderecos = regioes.ler_enderecos(silver_dir, raw_dir)
    finas, contagem_fina, peso = regioes.pesos(
        regioes.unidades_finas(enderecos), "municipios", codigos, fracao_minima=0
    )
    treinado = contagem_fina @ por_conjunto
    curto = regioes.montar_entradas(features, gfs, treinado, peso, dias, ATRASO_DIAS)
    previsao = regioes.montar_entradas(vespera, gfs_vespera, treinado, peso, dias, ATRASO_DIAS)
    climas = {"curtissimo_prazo": curto, "vespera": entradas_da_vespera(curto, previsao)}

    ano_anterior = curto["normal_365d"]
    base = np.log(np.maximum(ano_anterior, 0.5))
    treino, teste = (ano < ANO) & ~np.isnan(ano_anterior[0]), ano == ANO

    def matriz(entradas: dict[str, np.ndarray], quais: np.ndarray) -> np.ndarray:
        return np.stack([entradas[k][:, quais].ravel() for k in curto], axis=1)

    dados = lgb.Dataset(
        matriz(curto, treino), treinado[:, treino].ravel(), init_score=base[:, treino].ravel()
    )
    previstos: dict[str, list[np.ndarray]] = {nome: [] for nome in climas}
    for semente in range(SEMENTES):
        modelo = lgb.train({**regioes.PARAMETROS, "seed": semente}, dados, regioes.RODADAS)
        for nome, entradas in climas.items():
            p = np.exp(modelo.predict(matriz(entradas, teste), raw_score=True) + base[:, teste].ravel())
            previstos[nome].append(p.reshape(len(finas), -1))

    saida = []
    for nivel in NIVEIS:
        nomes, contagem, _ = regioes.pesos(enderecos, nivel, codigos)
        soma = regioes.matriz_de_soma(enderecos, nivel, nomes, finas)
        observado = contagem @ por_conjunto
        normal = observado[:, ano == ANO - 1].mean(axis=1, keepdims=True)
        real, com = observado[:, teste], normal[:, 0] > 0
        ruim = ((real >= regioes.FATOR_RUIM * normal) & (real >= regioes.MINIMO_RUIM))[com]
        k = int(ruim.sum())
        for nome, lista in previstos.items():
            medidas = []
            for p in lista:
                p = soma @ p
                nota = (p[com] / normal[com]).ravel()
                escolhidos = np.argsort(nota, kind="stable")[-k:]
                medidas.append(
                    (
                        ruim.ravel()[escolhidos].mean(),
                        np.abs(p - real).mean(),
                        p[com][ruim].sum() / real[com][ruim].sum(),
                    )
                )
            acerto, erro, nos_ruins = np.mean(medidas, axis=0)
            saida.append(
                {
                    "nivel": nivel,
                    "clima": nome,
                    "dias_ruins": k,
                    "acerto": float(acerto),
                    "erro_medio": float(erro),
                    "previsto_sobre_observado_nos_dias_ruins": float(nos_ruins),
                }
            )
    return saida
