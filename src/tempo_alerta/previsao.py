"""Previsão de dia ruim por região para hoje e os dias seguintes.

Baixa do Open-Meteo a previsão atual do ECMWF e do GFS para os pontos da grade, com os dias
anteriores de que as entradas precisam, aplica o modelo mais recente salvo por `cenario-modelo`
e grava `gold/serving/previsao.json`, com o instante de emissão.

As faltas recentes são as últimas conhecidas nos dados da ANEEL, repetidas para todos os dias
previstos; a data da última é gravada em `faltas_ate`. O "habitual" de cada região é a média
diária do ano anterior ao do dia previsto, como em `avaliar-regioes`.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import requests

from tempo_alerta import calendario, cenario, clima, regioes, serving, silver_clima

URL = "https://api.open-meteo.com/v1/forecast"
FUSO = timezone(timedelta(hours=regioes.FUSO_HORAS))
# Deslocamento entre a hora local das features e o instante UTC do clima que ela usa.
ATRASO_UTC_H = 1 - regioes.FUSO_HORAS
DIAS_A_FRENTE = 3
DIAS_ANTERIORES = cenario.JANELA + 1
DIAS_PEDIDOS = DIAS_ANTERIORES + 4  # folga para a chuva acumulada em 72 h do primeiro dia
# Modelo -> variáveis pedidas.
VARIAVEIS = {
    "ecmwf_ifs": (
        "wind_speed_10m",
        "wind_gusts_10m",
        "precipitation",
        "temperature_2m",
        "relative_humidity_2m",
        "pressure_msl",
    ),
    "gfs_seamless": clima.VARIAVEIS_ALTERNATIVAS,
}
COLUNAS_ECMWF = {
    "rajada": "VentoRajadaKmh",
    "vento": "VentoMedioKmh",
    "chuva": "PrecipitacaoMm",
    "temperatura": "TemperaturaC",
    "umidade": "UmidadeRelativaPct",
    "pressao": "PressaoNivelMarHpa",
}
TEMPO_LIMITE_S = 120
MAX_TENTATIVAS = 3


def baixar(
    pontos: list[tuple[str, float, float]],
    raw_dir: Path,
    sessao: requests.Session | None = None,
    dormir: Callable[[float], None] = time.sleep,
) -> dict[str, pa.Table]:
    """Previsão atual de cada modelo nos pontos, também gravada em `raw_dir/previsao_atual`."""
    sessao = sessao or requests.Session()
    orcamento = clima.Orcamento(raw_dir / "_uso.txt")
    tabelas = {}
    for modelo, variaveis in VARIAVEIS.items():
        pasta = raw_dir / "previsao_atual" / modelo
        pasta.mkdir(parents=True, exist_ok=True)
        partes = []
        for ponto, lat, lon in pontos:
            dormir(orcamento.espera_hora_s(clima.CUSTO_PADRAO / 10))
            params = {
                "latitude": lat,
                "longitude": lon,
                "hourly": ",".join(variaveis),
                "models": modelo,
                "timezone": "UTC",
                "past_days": DIAS_PEDIDOS,
                "forecast_days": DIAS_A_FRENTE + 2,
            }
            for tentativa in range(1, MAX_TENTATIVAS + 1):
                try:
                    resposta = sessao.get(URL, params=params, timeout=TEMPO_LIMITE_S)
                    resposta.raise_for_status()
                    break
                except requests.RequestException:
                    if tentativa == MAX_TENTATIVAS:
                        raise
                    dormir(clima.ESPERA_ERRO_S)
            orcamento.registrar(float(resposta.headers.get("X-RateLimit-Cost", 1.0)))
            arquivo = pasta / f"{ponto}.json"
            parcial = arquivo.with_suffix(".json.tmp")
            parcial.write_bytes(resposta.content)
            parcial.replace(arquivo)
            partes.append(silver_clima.ler_arquivo(arquivo, ponto, variaveis))
        tabelas[modelo] = pa.concat_tables(partes)
    return tabelas


def grade(
    tabela: pa.Table, coluna: str, pontos: list[str], inicio_utc: np.datetime64, horas: int
) -> np.ndarray:
    """Array ponto × hora, a partir de `inicio_utc`, com nan onde não há dado."""
    instante = tabela["DataHora"].to_numpy().astype("datetime64[h]")
    k = (instante - inicio_utc).astype(int)
    linha = pc.index_in(tabela["PontoId"], pa.array(pontos)).to_numpy(zero_copy_only=False)
    dentro = ~np.isnan(linha.astype(float)) & (k >= 0) & (k < horas)
    saida = np.full((len(pontos), horas), np.nan, np.float32)
    saida[linha[dentro].astype(int), k[dentro]] = tabela[coluna].to_numpy(zero_copy_only=False)[
        dentro
    ]
    return saida


def entradas_do_clima(
    tabelas: dict[str, pa.Table],
    ponto_de: list[str],
    peso: np.ndarray,
    dias: np.ndarray,
) -> tuple[dict[str, np.ndarray], dict[str, np.ndarray]]:
    """Entradas de clima e calendário, região × dia, e a rajada e a chuva de cada conjunto.

    `tabelas` segue o esquema da camada silver, por modelo, e `ponto_de` dá o ponto de cada
    conjunto, na ordem das colunas de `peso`. A hora local H usa o clima marcado em H+1.
    """
    pontos = sorted(set(ponto_de))
    conjunto = [pontos.index(p) for p in ponto_de]
    n_dias, aquecimento = len(dias), 72
    inicio = dias[0].astype("datetime64[h]") + np.timedelta64(ATRASO_UTC_H - aquecimento, "h")
    horas = n_dias * 24 + aquecimento

    def por_conjunto(modelo: str, coluna: str) -> np.ndarray:
        return grade(tabelas[modelo], coluna, pontos, inicio, horas)[conjunto]

    ecmwf = {nome: por_conjunto("ecmwf_ifs", c) for nome, c in COLUNAS_ECMWF.items()}
    sem_dado = [n for n, v in ecmwf.items() if np.isnan(v[:, aquecimento:]).any()]
    if sem_dado:
        raise ValueError(f"Previsão do ECMWF incompleta: {', '.join(sem_dado)}")
    ecmwf["chuva_72h"] = cenario.soma_72h(np.nan_to_num(ecmwf["chuva"]))
    pressao = ecmwf["pressao"]
    ecmwf["pressao_var_3h"] = np.zeros_like(pressao)
    ecmwf["pressao_var_3h"][:, 3:] = pressao[:, 3:] - pressao[:, :-3]

    conjuntos = len(ponto_de)
    primeiro, ultimo = dias[0].item().year, dias[-1].item().year
    agenda = calendario.construir(primeiro, ultimo)
    feriados = {
        d for d, f in zip(agenda["Data"].to_pylist(), agenda["Feriado"].to_pylist()) if f
    }
    feriado = np.repeat([float(d in feriados) for d in dias.tolist()], 24)
    tabela = {n: v[:, aquecimento:].ravel() for n, v in ecmwf.items()}
    tabela["feriado"] = np.tile(feriado, conjuntos).astype(np.float32)
    entradas = regioes._clima_diario(pa.table(tabela), (conjuntos, n_dias), peso)

    forma = (conjuntos, n_dias, 24)
    gfs = {
        nome: por_conjunto("gfs_seamless", c)[:, aquecimento:].reshape(forma)
        for nome, c in regioes.VARIAVEIS_GFS.items()
    }
    regioes_n = len(peso)
    entradas["mes"] = np.tile(dias.astype("datetime64[M]").astype(int) % 12, (regioes_n, 1))
    entradas["dia_semana"] = np.tile((dias.astype(int) + 3) % 7, (regioes_n, 1))
    entradas["regiao"] = np.tile(np.arange(regioes_n)[:, None], (1, n_dias))
    entradas.update(regioes.vespera_e_acumulados(entradas))
    entradas.update(regioes.resumo_gfs(gfs, peso))

    diario = {
        "rajada": tabela["rajada"].reshape(forma).max(axis=2),
        "chuva": tabela["chuva"].reshape(forma).sum(axis=2),
    }
    return entradas, diario


def faltas_recentes(treinado: np.ndarray) -> dict[str, np.ndarray]:
    """Entradas de faltas de cada região, calculadas com os últimos dias de `treinado`."""
    # Duas colunas a mais fazem a janela da última coluna terminar no último dia com dado.
    estendido = np.pad(treinado.astype(float), ((0, 0), (0, 2)))
    ano = regioes.media_anterior(estendido, 365, 2)[:, -1]
    saida = {"normal_365d": ano}
    for n in (1, 7, 30):
        recentes = regioes.media_anterior(estendido, n, 2)[:, -1]
        saida[f"faltas_{n}d_sobre_normal"] = recentes / np.maximum(ano, 0.5)
    return saida


def habitual(observado: np.ndarray, dias: np.ndarray, ano: int) -> np.ndarray:
    """Média diária de cada região no ano anterior a `ano`."""
    anterior = dias.astype("datetime64[Y]").astype(int) + 1970 == ano - 1
    if not anterior.any():
        raise ValueError(f"Sem faltas de {ano - 1} para o habitual de {ano}")
    return observado[:, anterior].mean(axis=1)


def _arredondar(valor: float, casas: int = 1) -> float | None:
    return None if not np.isfinite(valor) else round(float(valor), casas)


def prever(base_dir: Path, hoje: date | None = None, tabelas: dict | None = None) -> dict:
    """Calcula a previsão de hoje até `DIAS_A_FRENTE` dias e grava `previsao.json`.

    `tabelas` permite informar o clima já lido; sem ele, a previsão atual é baixada.
    """
    import lightgbm as lgb

    pasta_modelo = base_dir / "gold" / "serving" / "cenario"
    if not (pasta_modelo / "meta.json").is_file():
        raise FileNotFoundError("Modelo ausente; rode `cenario-modelo`.")
    meta = json.loads((pasta_modelo / "meta.json").read_text(encoding="utf-8"))
    ano_modelo = max(cenario.ANOS)
    modelo = lgb.Booster(model_file=str(pasta_modelo / f"modelo_{ano_modelo}.txt"))
    peso = np.array(meta["peso"])

    silver_dir, raw_dir = base_dir / "silver", base_dir / "raw"
    _, codigos, dias_base, faltas = regioes.carregar_base(base_dir / "gold" / "ml")
    enderecos = regioes.ler_enderecos(silver_dir, raw_dir)
    _, contagem, _ = regioes.pesos(
        regioes.unidades_finas(enderecos), "municipios", codigos, fracao_minima=0
    )
    treinado = contagem @ faltas

    pontos = pq.read_table(silver_dir / "clima_pontos" / "part-0.parquet")
    ponto_por_conjunto = {r["CodConjunto"]: r["PontoId"] for r in pontos.to_pylist()}
    emitida = datetime.now(FUSO)
    hoje = hoje or emitida.date()
    dias = np.arange(
        np.datetime64(hoje) - DIAS_ANTERIORES, np.datetime64(hoje) + DIAS_A_FRENTE + 1
    )
    if tabelas is None:
        tabelas = baixar(clima.pontos_distintos(pontos), raw_dir / "openmeteo")
    entradas, diario = entradas_do_clima(
        tabelas, [ponto_por_conjunto[c] for c in codigos], peso, dias
    )
    for nome, valores in faltas_recentes(treinado).items():
        entradas[nome] = np.tile(valores[:, None], (1, len(dias)))

    previstos = slice(DIAS_ANTERIORES, None)
    datas = dias[previstos]
    x = np.stack([entradas[n][:, previstos].ravel() for n in meta["entradas"]], axis=1)
    base = np.log(np.maximum(entradas["normal_365d"][:, previstos], 0.5)).ravel()
    por_unidade = np.exp(modelo.predict(x, raw_score=True) + base).reshape(len(peso), -1)

    divisoes = {}
    for nivel, info in meta["niveis"].items():
        soma = np.array(info["soma"])
        nomes = info["regioes"]
        previsto, observado = soma @ por_unidade, soma @ treinado
        todos, _, peso_nivel = regioes.pesos(enderecos, nivel, codigos, fracao_minima=0)
        linhas = [todos.index(n) for n in nomes]
        do_clima = {k: peso_nivel[linhas] @ v[:, previstos] for k, v in diario.items()}
        coeficientes = info["coeficientes"]
        dias_da_divisao = []
        for j, data in enumerate(datas.tolist()):
            normal = habitual(observado, dias_base, data.year)
            coef = coeficientes.get(str(data.year)) or coeficientes[max(coeficientes)]
            with np.errstate(divide="ignore", invalid="ignore"):
                chance = regioes.chance_de_dia_ruim(np.array(coef), previsto[:, j], normal)
            avisos = serving.avisos(chance)
            dias_da_divisao.append(
                {
                    "data": data.isoformat(),
                    "regioes": [
                        {
                            "regiao": nome,
                            "previsto": _arredondar(previsto[i, j]),
                            "normal": _arredondar(normal[i]),
                            "chance": _arredondar(chance[i], 3),
                            "aviso": avisos[i],
                            "rajada": _arredondar(do_clima["rajada"][i, j]),
                            "chuva": _arredondar(do_clima["chuva"][i, j]),
                        }
                        for i, nome in enumerate(nomes)
                    ],
                }
            )
        divisoes[nivel] = dias_da_divisao

    saida = {
        "emitida_em": emitida.isoformat(timespec="minutes"),
        "faltas_ate": str(dias_base[-1]),
        "divisoes": divisoes,
    }
    destino = base_dir / "gold" / "serving" / "previsao.json"
    parcial = destino.with_suffix(".json.tmp")
    parcial.write_text(json.dumps(saida, ensure_ascii=False), encoding="utf-8")
    parcial.replace(destino)
    return saida


def repetir(
    executar: Callable[[], None],
    intervalo_h: float,
    dormir: Callable[[float], None] = time.sleep,
    informar: Callable[[str], None] = print,
) -> None:
    """Executa a cada `intervalo_h` horas até o processo ser encerrado.

    Uma falha é informada e não interrompe o agendamento.
    """
    while True:
        inicio = time.monotonic()
        try:
            executar()
        except Exception as erro:  # noqa: BLE001
            informar(f"Falha na execução: {erro}")
        dormir(max(intervalo_h * 3600 - (time.monotonic() - inicio), 0))
