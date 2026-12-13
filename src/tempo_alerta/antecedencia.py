"""Desempenho do modelo por região quando o clima é a previsão feita 1 a 3 dias antes.

O histórico de clima usado no treino é o da previsão de curtíssimo prazo. A API de rodadas
anteriores do Open-Meteo guarda as previsões emitidas dias antes para o GFS, mas não para o
ECMWF; por isso a diferença (antecipada - curtíssimo prazo) do GFS é somada ao ECMWF e ao
próprio GFS. O CAPE fica com o curtíssimo prazo.

Com `h` dias de antecedência, o dia previsto usa a previsão feita `h` dias antes, cada dia
anterior a ele ainda não ocorrido na emissão usa a antecedência que tinha então, e as faltas
conhecidas terminam `h + 1` dias antes. O modelo de cada antecedência é treinado nos anos
anteriores a `ANO` e prevê `ANO` com os dois climas. As medidas são a média de `SEMENTES`
treinos.
"""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from tempo_alerta import clima, regioes, silver_clima

URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
ANO = 2026
NIVEIS = ("zonas", "sub_regioes", "municipios", "distritos")
SEMENTES = 5
ANTECEDENCIAS = (1, 2, 3)
# Pasta do bruto -> antecedências, em dias, guardadas nos seus arquivos.
PASTAS = {"previsao_vespera": (1,), "previsao_antecipada": (2, 3)}
# Variável da API -> coluna das features.
VARIAVEIS = {
    "wind_gusts_10m": "rajada",
    "wind_speed_10m": "vento",
    "precipitation": "chuva",
    "temperature_2m": "temperatura",
    "relative_humidity_2m": "umidade",
    "pressure_msl": "pressao",
}
CUSTO_ESTIMADO = 30.0


def baixar(silver_dir: Path, raw_dir: Path, inicio: str, fim: str) -> int:
    """Baixa os arquivos que faltam nas pastas de `PASTAS`; devolve quantos baixou."""
    import requests

    orcamento = clima.Orcamento(raw_dir / "openmeteo" / "_uso.txt")
    pontos = clima.pontos_distintos(pq.read_table(silver_dir / "clima_pontos" / "part-0.parquet"))
    baixados = 0
    for nome_pasta, antecedencias in PASTAS.items():
        pasta = raw_dir / "openmeteo" / nome_pasta
        pasta.mkdir(parents=True, exist_ok=True)
        sufixos = [f"_previous_day{h}" for h in antecedencias]
        if 1 in antecedencias:  # o curtíssimo prazo do GFS vem junto da véspera
            sufixos = ["", *sufixos]
        for ponto, lat, lon in pontos:
            arquivo = pasta / f"{ponto}.json"
            if arquivo.exists():
                continue
            if not orcamento.cabe_no_dia(CUSTO_ESTIMADO):
                raise clima.LimiteDiario("Orçamento diário esgotado; a próxima execução retoma.")
            time.sleep(orcamento.espera_hora_s(CUSTO_ESTIMADO))
            for tentativa in range(1, clima.MAX_TENTATIVAS + 1):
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
                        "hourly": ",".join(v + s for v in VARIAVEIS for s in sufixos),
                    },
                )
                if resposta.status_code != 429 or tentativa == clima.MAX_TENTATIVAS:
                    break
                motivo = resposta.text.lower()
                if "daily" in motivo:
                    raise clima.LimiteDiario(motivo)
                time.sleep(3600.0 if "hourly" in motivo else clima.ESPERA_ERRO_S)
            resposta.raise_for_status()
            orcamento.registrar(float(resposta.headers.get("X-RateLimit-Cost", CUSTO_ESTIMADO)))
            parcial = arquivo.with_suffix(".json.tmp")
            parcial.write_bytes(resposta.content)
            parcial.replace(arquivo)
            baixados += 1
    return baixados


def diferencas(
    silver_dir: Path,
    codigos: list[str],
    inicio: np.datetime64,
    horas: int,
    antecedencia: int,
) -> dict[str, np.ndarray]:
    """Arrays conjunto × hora com antecipada menos curtíssimo prazo; zero onde não há dado.

    O alinhamento é o das features: a hora H, local, usa o clima marcado em H+1.
    """
    tabela = pq.read_table(silver_dir / "clima_pontos" / "part-0.parquet")
    ponto_de = {r["CodConjunto"]: r["PontoId"] for r in tabela.to_pylist()}
    delta = {c: np.zeros((len(codigos), horas), np.float32) for c in VARIAVEIS.values()}
    deslocamento = np.timedelta64(regioes.FUSO_HORAS - 1, "h")
    previsoes = pq.read_table(
        silver_dir / "clima_antecipado" / "part-0.parquet",
        filters=[("AntecedenciaDias", "in", [0, antecedencia])],
    )

    def ler(ponto: str, dias: int) -> pa.Table:
        quais = pc.and_(
            pc.equal(previsoes["PontoId"], ponto), pc.equal(previsoes["AntecedenciaDias"], dias)
        )
        return previsoes.filter(quais)

    for i, codigo in enumerate(codigos):
        curto, antes = ler(ponto_de[codigo], 0), ler(ponto_de[codigo], antecedencia)
        if not curto["DataHora"].equals(antes["DataHora"]):
            raise ValueError(f"Ponto {ponto_de[codigo]}: horas diferentes entre as antecedências")
        hora = curto["DataHora"].to_numpy().astype("datetime64[h]") + deslocamento
        k = (hora - inicio).astype(int)
        dentro = (k >= 0) & (k < horas)
        for api, coluna in VARIAVEIS.items():
            nome = silver_clima.COLUNAS[api][0]
            d = antes[nome].to_numpy(zero_copy_only=False) - curto[nome].to_numpy(zero_copy_only=False)
            delta[coluna][i, k[dentro]] = np.nan_to_num(d)[dentro]
    return delta


def features_antecipadas(features: pa.Table, delta: dict[str, np.ndarray]) -> pa.Table:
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


def entradas_antecipadas(
    curto: dict[str, np.ndarray], previstas: dict[int, dict[str, np.ndarray]], antecedencia: int
) -> dict[str, np.ndarray]:
    """Entradas de cada dia como seriam `antecedencia` dias antes dele.

    `previstas[h]` são as entradas calculadas inteiramente com a previsão feita `h` dias antes.
    O dia previsto vem de `previstas[antecedencia]`, a véspera dele da antecedência um dia menor,
    e assim por diante; o que já tinha ocorrido na emissão vem de `curto`.
    """
    saida = dict(previstas[antecedencia])
    vespera = previstas.get(antecedencia - 1, curto)
    for nome in curto:
        if nome.endswith("_vespera"):
            saida[nome] = vespera[nome]
        elif nome.startswith("faltas_") or nome == "normal_365d":
            saida[nome] = curto[nome]
    for nome, janela in (("chuva_7d", 7), ("chuva_30d", 30)):
        troca = sum(
            regioes.dias_antes(
                previstas[antecedencia - k]["chuva_soma"] - curto["chuva_soma"], k
            )
            for k in range(min(antecedencia, janela))
        )
        saida[nome] = curto[nome] + troca
    return saida


def avaliar(gold_dir: Path, silver_dir: Path, raw_dir: Path) -> list[dict]:
    """Uma linha por antecedência, nível e clima, com as medidas de `ANO`."""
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
    silver_clima.build_antecipado(raw_dir / "openmeteo", silver_dir)
    inicio = features["Hora"].to_numpy()[0].astype("datetime64[h]")
    gfs = regioes.ler_gfs(silver_dir, codigos, dias)
    climas_antecipados = {}
    for h in ANTECEDENCIAS:
        delta = diferencas(silver_dir, codigos, inicio, horas, h)
        gfs_h = dict(gfs)
        for nome in ("rajada", "vento", "chuva"):
            d = delta[nome][:, : len(dias) * 24].reshape(len(codigos), len(dias), 24)
            gfs_h[nome] = np.maximum(gfs[nome] + d, 0).astype(np.float32)
        climas_antecipados[h] = (features_antecipadas(features, delta), gfs_h)

    enderecos = regioes.ler_enderecos(silver_dir, raw_dir)
    finas, contagem_fina, peso = regioes.pesos(
        regioes.unidades_finas(enderecos), "municipios", codigos, fracao_minima=0
    )
    treinado = contagem_fina @ por_conjunto

    saida = []
    for antecedencia in ANTECEDENCIAS:
        atraso = antecedencia + 1
        curto = regioes.montar_entradas(features, gfs, treinado, peso, dias, atraso)
        previstas = {
            h: regioes.montar_entradas(*climas_antecipados[h], treinado, peso, dias, atraso)
            for h in range(1, antecedencia + 1)
        }
        climas = {
            "curtissimo_prazo": curto,
            "antecipado": entradas_antecipadas(curto, previstas, antecedencia),
        }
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
                bruto = modelo.predict(matriz(entradas, teste), raw_score=True)
                previstos[nome].append(np.exp(bruto + base[:, teste].ravel()).reshape(len(finas), -1))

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
                        "antecedencia_dias": antecedencia,
                        "nivel": nivel,
                        "clima": nome,
                        "dias_ruins": k,
                        "acerto": float(acerto),
                        "erro_medio": float(erro),
                        "previsto_sobre_observado_nos_dias_ruins": float(nos_ruins),
                    }
                )
    return saida
