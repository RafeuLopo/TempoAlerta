"""Treino e avaliação em janelas deslizantes das contagens de interrupção por conjunto e hora.

Cada dobra testa um ano e treina com os anteriores. Três estimadores são comparados sobre as
mesmas linhas:

- `climatologia`: taxa do conjunto no treino, multiplicada pelo fator do mês e da hora do dia.
- `sem_clima`: LightGBM Poisson só com calendário e atributos do conjunto.
- `com_clima`: LightGBM Poisson com todas as features.

A taxa histórica do conjunto usada como feature é calculada apenas com o treino da dobra. Os
hiperparâmetros são fixos; nenhum é ajustado nos anos de teste.

As três previsões passam por um ajuste de nível: são multiplicadas pela razão entre o
observado e o previsto nos últimos `MESES_NIVEL` meses do treino, o que acompanha a mudança
da frequência de interrupções ao longo dos anos. O fator não usa o ano de teste e é gravado em
`fator_nivel`; `total_sem_ajuste` é a razão entre previsto e observado antes dele.

As mesmas previsões também são avaliadas em janelas de `JANELAS_H` horas, somando observado e
previsto por conjunto e janela (`janelas.parquet`). `taxa_base` é a fração de janelas com
ocorrência; como ela cresce com a janela, o PR-AUC de janelas diferentes não é comparável
direto.

A saída fica em `gold/ml/avaliacao`: `metricas.parquet` (uma linha por alvo, dobra e
estimador), `dias.parquet` (soma diária observada e prevista) e `calibracao.parquet`
(observado e previsto por faixa de risco). As três são regravadas ao fim de cada dobra, e as
métricas da dobra são impressas. Uma barra mostra as rodadas de boosting feitas e o tempo
restante estimado.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

ANOS_TESTE = (2023, 2024, 2025, 2026)
CALENDARIO_E_CONJUNTO = (
    "hora_do_dia",
    "mes",
    "dia_semana",
    "feriado",
    "area_km2",
    "populacao",
    "enderecos",
    "consumidores",
    "latitude",
    "longitude",
    "taxa_historica",
)
PARAMETROS = {
    "objective": "poisson",
    "learning_rate": 0.02,
    "num_leaves": 31,
    "min_data_in_leaf": 2000,
    "feature_fraction": 0.8,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "lambda_l2": 10.0,
    "max_bin": 127,
    "seed": 42,
    "verbosity": -1,
}
RODADAS = 600
MESES_NIVEL = 12
JANELAS_H = (1, 3, 6, 24)
FAIXAS_RISCO = (0.0, 0.5, 0.8, 0.9, 0.95, 0.99, 0.999, 1.0)


def desvio_poisson(y: np.ndarray, previsto: np.ndarray) -> float:
    """Desvio médio de Poisson; `previsto` deve ser positivo."""
    termo = np.where(y > 0, y * np.log(np.where(y > 0, y, 1.0) / previsto), 0.0)
    return float(2.0 * np.mean(termo - (y - previsto)))


def captura_no_topo(y: np.ndarray, previsto: np.ndarray, fracao: float) -> float:
    """Fração das ocorrências nas linhas de maior previsão, que somam `fracao` do total."""
    total = y.sum()
    if total == 0:
        return float("nan")
    n = max(1, int(round(len(y) * fracao)))
    topo = np.argpartition(previsto, -n)[-n:]
    return float(y[topo].sum() / total)


def fator_nivel(y: np.ndarray, previsto: np.ndarray) -> float:
    """Razão entre o total observado e o previsto; 1 quando não há o que comparar."""
    if y.sum() == 0 or previsto.sum() == 0:
        return 1.0
    return float(y.sum() / previsto.sum())


def somar_janelas(
    conjunto: np.ndarray, hora: np.ndarray, horas: int, *valores: np.ndarray
) -> list[np.ndarray]:
    """Soma cada vetor por conjunto e janela de `horas`, com janelas alinhadas à meia-noite."""
    janela = hora.astype("datetime64[h]").astype(np.int64) // horas
    chave = conjunto.astype(np.int64) * (janela.max() + 1) + janela
    _, indice = np.unique(chave, return_inverse=True)
    return [np.bincount(indice, weights=v) for v in valores]


def condicao_do_tempo(rajada_6h: np.ndarray, chuva_24h: np.ndarray) -> np.ndarray:
    """Classe de 0 a 11: quatro faixas de rajada máxima em 6 h por três de chuva em 24 h."""
    return np.digitize(rajada_6h, (30.0, 40.0, 50.0)) * 3 + np.digitize(chuva_24h, (1.0, 10.0))


def taxa_por_condicao(
    conjunto: np.ndarray, condicao: np.ndarray, y: np.ndarray, treino: np.ndarray, peso: float = 500.0
) -> np.ndarray:
    """Taxa de cada linha conforme o par (conjunto, condição), estimada nas linhas de `treino`.

    A taxa de um par com poucas horas é puxada para o produto da taxa do conjunto pelo efeito
    geral da condição, com a força de `peso` horas.
    """
    n = int(conjunto.max()) + 1
    classes = int(condicao.max()) + 1
    par = conjunto * classes + condicao
    soma = np.bincount(par[treino], weights=y[treino], minlength=n * classes)
    horas = np.bincount(par[treino], minlength=n * classes)
    geral = y[treino].mean()
    por_conjunto = np.bincount(conjunto[treino], weights=y[treino], minlength=n) / np.maximum(
        np.bincount(conjunto[treino], minlength=n), 1
    )
    efeito = np.bincount(condicao[treino], weights=y[treino], minlength=classes) / np.maximum(
        np.bincount(condicao[treino], minlength=classes), 1
    ) / geral
    base = np.repeat(por_conjunto, classes) * np.tile(efeito, n)
    return ((soma + peso * base) / (horas + peso))[par]


def climatologia(
    conjunto: np.ndarray, mes: np.ndarray, hora: np.ndarray, y: np.ndarray, treino: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Taxa por conjunto e previsão por linha, estimadas nas linhas de `treino`.

    `conjunto` são índices de 0 a n-1. A previsão é a taxa do conjunto vezes a razão entre a
    taxa do par (mês, hora) e a taxa geral. Conjunto sem treino recebe a taxa geral.
    """
    geral = y[treino].mean()
    n = int(conjunto.max()) + 1
    soma = np.bincount(conjunto[treino], weights=y[treino], minlength=n)
    linhas = np.bincount(conjunto[treino], minlength=n)
    taxa = np.where(linhas > 0, soma / np.maximum(linhas, 1), geral)
    chave = (mes.astype(int) - 1) * 24 + hora.astype(int)
    soma_t = np.bincount(chave[treino], weights=y[treino], minlength=288)
    linhas_t = np.bincount(chave[treino], minlength=288)
    fator = np.where(linhas_t > 0, soma_t / np.maximum(linhas_t, 1), geral) / geral
    previsto = np.maximum(taxa[conjunto] * fator[chave], 1e-9)
    return taxa, previsto


def metricas(y: np.ndarray, previsto: np.ndarray) -> dict[str, float]:
    from sklearn.metrics import average_precision_score

    return {
        "desvio_poisson": desvio_poisson(y, previsto),
        "pr_auc": float(average_precision_score(y > 0, previsto)),
        "captura_1pct": captura_no_topo(y, previsto, 0.01),
        "captura_5pct": captura_no_topo(y, previsto, 0.05),
        "total_previsto_sobre_observado": float(previsto.sum() / y.sum()),
    }


def formatar(linha: dict) -> str:
    return " ".join(f"{k}={v:.4f}" if isinstance(v, float) else f"{k}={v}" for k, v in linha.items())


def avaliar(
    ml_dir: Path,
    alvo: str = "ocorrencias_vv",
    anos_teste: tuple[int, ...] = ANOS_TESTE,
    rodadas: int = RODADAS,
    parametros: dict | None = None,
    estimadores: tuple[str, ...] = ("sem_clima", "com_clima"),
    excluir: tuple[str, ...] = (),
    saida: Path | None = None,
    salvar_previsoes: bool = False,
    extras=None,
    grupos: int | None = None,
    sensibilidade: bool = False,
) -> list[dict]:
    """Roda as dobras para `alvo` e grava as tabelas em `saida` (padrão: `ml_dir/avaliacao/alvo`).

    A climatologia é sempre calculada; `estimadores` escolhe os modelos LightGBM e `excluir`
    retira features pelo nome. Os modelos treinados só são salvos quando `saida` não é informada.
    Com `salvar_previsoes`, grava `previsto_<estimador>_<ano>.npy`, já com o ajuste de nível, na
    ordem das linhas do ano em `gold/ml/features`.

    `extras` é uma tabela com `CodConjunto` e colunas numéricas, acrescentadas como features a
    todas as horas do conjunto. Com `grupos`, os conjuntos são divididos nesse número de partes
    e cada parte é prevista por um modelo treinado sem ela e sem a taxa histórica, o que mede a
    previsão de conjuntos não vistos; a climatologia não é afetada. Com `sensibilidade`, entra a
    taxa do conjunto em cada condição de tempo, estimada no treino (ver `taxa_por_condicao`).
    """
    import lightgbm as lgb
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    from tqdm import tqdm

    features = pq.read_table(ml_dir / "features" / "part-0.parquet")
    rotulos = pq.read_table(ml_dir / "rotulos" / "part-0.parquet", columns=["CodConjunto", "Hora", alvo])
    for chave in ("CodConjunto", "Hora"):
        if not features[chave].equals(rotulos[chave]):
            raise ValueError("features e rotulos não estão alinhados pela chave")

    y = rotulos[alvo].to_numpy().astype(np.float64)
    hora = features["Hora"].to_numpy()
    ano = hora.astype("datetime64[Y]").astype(int) + 1970
    dia = hora.astype("datetime64[D]")
    codigos, conjunto = np.unique(features["CodConjunto"].to_numpy(zero_copy_only=False), return_inverse=True)
    fora = {"CodConjunto", "Hora", *excluir}
    do_conjunto = [c for c in features.column_names if c not in fora]
    nomes_extras = [] if extras is None else [c for c in extras.column_names if c != "CodConjunto"]
    nomes = do_conjunto + nomes_extras + ["taxa_historica"]
    if sensibilidade:
        nomes += ["taxa_na_condicao", "razao_da_condicao"]
    X = np.empty((len(y), len(nomes)), dtype=np.float32)
    for i, nome in enumerate(do_conjunto):
        X[:, i] = pc.cast(features[nome], pa.float32()).to_numpy(zero_copy_only=False)
    if nomes_extras:
        linha_do_conjunto = {c: i for i, c in enumerate(extras["CodConjunto"].to_pylist())}
        sem_dado = [c for c in codigos.tolist() if c not in linha_do_conjunto]
        if sem_dado:
            raise ValueError(f"Conjuntos sem linha em extras: {sem_dado[:5]}")
        posicao = np.array([linha_do_conjunto[c] for c in codigos.tolist()])[conjunto]
        for i, nome in enumerate(nomes_extras, start=len(do_conjunto)):
            coluna = pc.cast(extras[nome], pa.float32()).to_numpy(zero_copy_only=False)
            X[:, i] = coluna[posicao]
    parte = None
    if grupos:
        sorteio = np.random.default_rng(0).permutation(len(codigos)) % grupos
        parte = sorteio[conjunto]
    if sensibilidade:
        condicao = condicao_do_tempo(X[:, nomes.index("rajada_6h")], X[:, nomes.index("chuva_24h")])
    mes = X[:, nomes.index("mes")]
    hora_do_dia = X[:, nomes.index("hora_do_dia")]
    del features, rotulos

    conjuntos_de_features = {
        "sem_clima": [nomes.index(c) for c in CALENDARIO_E_CONJUNTO if c in nomes],
        "com_clima": list(range(len(nomes))),
    }
    conjuntos_de_features = {k: v for k, v in conjuntos_de_features.items() if k in estimadores}
    if grupos:
        do_historico = {
            nomes.index(n)
            for n in ("taxa_historica", "taxa_na_condicao", "razao_da_condicao")
            if n in nomes
        }
        conjuntos_de_features = {
            k: [i for i in v if i not in do_historico] for k, v in conjuntos_de_features.items()
        }
    params = {**PARAMETROS, **(parametros or {})}
    linhas_metricas, linhas_dias, linhas_calibracao, linhas_janelas = [], [], [], []
    salvar_modelos = saida is None
    saida = saida or ml_dir / "avaliacao" / alvo
    saida.mkdir(parents=True, exist_ok=True)
    dobras = [a for a in anos_teste if (ano < a).any() and (ano == a).any()]
    barra = tqdm(total=len(dobras) * len(conjuntos_de_features) * rodadas * (grupos or 1), unit="rodada")

    def avancar(_env) -> None:
        barra.update(1)

    for ano_teste in dobras:
        treino, teste = ano < ano_teste, ano == ano_teste
        taxa, prev_clim = climatologia(conjunto, mes, hora_do_dia, y, treino)
        X[:, nomes.index("taxa_historica")] = taxa[conjunto]
        if sensibilidade:
            na_condicao = taxa_por_condicao(conjunto, condicao, y, treino)
            X[:, nomes.index("taxa_na_condicao")] = na_condicao
            X[:, nomes.index("razao_da_condicao")] = na_condicao / np.maximum(taxa[conjunto], 1e-9)
        fim_treino = hora[treino].max()
        recentes = treino & (hora > fim_treino - np.timedelta64(round(MESES_NIVEL * 30.4375), "D"))
        fatores = {"climatologia": fator_nivel(y[recentes], prev_clim[recentes])}
        previsoes = {"climatologia": prev_clim[teste]}
        ajustadas = {"climatologia": prev_clim[teste] * fatores["climatologia"]}
        for estimador, colunas in conjuntos_de_features.items():
            previsto_teste = np.zeros(len(y))
            previsto_ajustado = np.zeros(len(y))
            for g in range(grupos or 1):
                fora_do_treino = np.zeros(len(y), bool) if parte is None else parte == g
                treino_g = treino & ~fora_do_treino
                teste_g = teste if parte is None else teste & fora_do_treino
                recentes_g = recentes & ~fora_do_treino
                dados = lgb.Dataset(
                    X[np.ix_(treino_g, colunas)],
                    label=y[treino_g],
                    feature_name=[nomes[i] for i in colunas],
                    free_raw_data=True,
                )
                barra.set_description(f"{ano_teste} {estimador}")
                modelo = lgb.train(params, dados, num_boost_round=rodadas, callbacks=[avancar])
                fator = fator_nivel(y[recentes_g], modelo.predict(X[np.ix_(recentes_g, colunas)]))
                previsto_teste[teste_g] = modelo.predict(X[np.ix_(teste_g, colunas)])
                previsto_ajustado[teste_g] = previsto_teste[teste_g] * fator
                if estimador == "com_clima" and salvar_modelos and parte is None:
                    destino = ml_dir / "modelos"
                    destino.mkdir(parents=True, exist_ok=True)
                    modelo.save_model(str(destino / f"{alvo}_{ano_teste}.txt"))
            previsoes[estimador] = previsto_teste[teste]
            # Fator efetivo: igual ao do modelo quando há um só.
            fatores[estimador] = float(previsto_ajustado[teste].sum() / previsto_teste[teste].sum())
            ajustadas[estimador] = previsto_ajustado[teste]

        y_teste = y[teste]
        dias_unicos, indice_dia = np.unique(dia[teste], return_inverse=True)
        observado_dia = np.bincount(indice_dia, weights=y_teste)
        for estimador, sem_ajuste in previsoes.items():
            previsto = ajustadas[estimador]
            if salvar_previsoes:
                np.save(saida / f"previsto_{estimador}_{ano_teste}.npy", previsto.astype(np.float32))
            previsto_dia = np.bincount(indice_dia, weights=previsto)
            linhas_metricas.append(
                {
                    "alvo": alvo,
                    "ano_teste": ano_teste,
                    "estimador": estimador,
                    **metricas(y_teste, previsto),
                    "fator_nivel": fatores[estimador],
                    "total_sem_ajuste": float(sem_ajuste.sum() / y_teste.sum()),
                    "correlacao_diaria": float(np.corrcoef(observado_dia, previsto_dia)[0, 1]),
                }
            )
            barra.write(formatar(linhas_metricas[-1]))
            for horas in JANELAS_H:
                obs_j, prev_j = somar_janelas(conjunto[teste], hora[teste], horas, y_teste, previsto)
                m_j = metricas(obs_j, prev_j)
                linhas_janelas.append(
                    {
                        "alvo": alvo,
                        "ano_teste": ano_teste,
                        "estimador": estimador,
                        "janela_h": horas,
                        "desvio_poisson": m_j["desvio_poisson"],
                        "taxa_base": float((obs_j > 0).mean()),
                        "pr_auc": m_j["pr_auc"],
                        "captura_5pct": m_j["captura_5pct"],
                        "acerto_no_topo_5pct": float(
                            (obs_j[np.argsort(prev_j)[-max(1, len(obs_j) // 20):]] > 0).mean()
                        ),
                    }
                )
            linhas_dias += [
                {"alvo": alvo, "estimador": estimador, "data": d, "observado": o, "previsto": p}
                for d, o, p in zip(dias_unicos.tolist(), observado_dia.tolist(), previsto_dia.tolist())
            ]
            cortes = np.quantile(previsto, FAIXAS_RISCO)
            faixa = np.clip(np.searchsorted(cortes, previsto, side="right") - 1, 0, len(cortes) - 2)
            for i in range(len(FAIXAS_RISCO) - 1):
                m = faixa == i
                if m.any():
                    linhas_calibracao.append(
                        {
                            "alvo": alvo,
                            "ano_teste": ano_teste,
                            "estimador": estimador,
                            "quantil_inicial": FAIXAS_RISCO[i],
                            "linhas": int(m.sum()),
                            "previsto_medio": float(previsto[m].mean()),
                            "observado_medio": float(y_teste[m].mean()),
                            "pct_com_ocorrencia": float(100 * (y_teste[m] > 0).mean()),
                        }
                    )

        for nome, linhas in (
            ("metricas", linhas_metricas),
            ("dias", linhas_dias),
            ("calibracao", linhas_calibracao),
            ("janelas", linhas_janelas),
        ):
            pq.write_table(pa.Table.from_pylist(linhas), saida / f"{nome}.parquet")
    barra.close()
    return linhas_metricas
