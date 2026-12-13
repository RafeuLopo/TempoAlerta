"""Comparação rápida de conjuntos de features.

Cada experimento treina só o modelo com clima, nas dobras de `ANOS_SELECAO`, com menos rodadas e
taxa de aprendizado maior que a avaliação completa. Os anos de `ANOS_TESTE` que ficam fora de
`ANOS_SELECAO` não entram na escolha de features.

Os resultados se acumulam em `gold/ml/experimentos/resultados.parquet`, uma linha por
experimento e ano; repetir um experimento substitui as linhas dele.
"""

from __future__ import annotations

from pathlib import Path

from tempo_alerta import avaliacao

ANOS_SELECAO = (2023, 2024)
# Grupos de features avaliados em separado sobre a base.
GRUPOS_DE_FEATURES = {
    "sinais": (
        "pressao_var_1h",
        "pressao_var_6h",
        "temperatura_var_1h",
        "rajada_var_3h",
        "razao_rajada_vento",
        "depressao_orvalho",
    ),
    "janela": ("rajada_janela", "chuva_janela"),
    "area": ("rajada_area_max", "rajada_area_media", "chuva_area_max", "chuva_area_media"),
}
RODADAS = 300
PARAMETROS = {"learning_rate": 0.04}


def rodar(
    ml_dir: Path,
    nome: str,
    excluir: tuple[str, ...] = (),
    alvo: str = "ocorrencias_vv",
    parametros: dict | None = None,
    extras=None,
    grupos: int | None = None,
    sensibilidade: bool = False,
) -> list[dict]:
    """Executa um experimento e devolve as linhas do modelo com clima."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    pasta = ml_dir / "experimentos"
    linhas = avaliacao.avaliar(
        ml_dir,
        alvo,
        anos_teste=ANOS_SELECAO,
        rodadas=RODADAS,
        parametros={**PARAMETROS, **(parametros or {})},
        extras=extras,
        grupos=grupos,
        sensibilidade=sensibilidade,
        estimadores=("com_clima",),
        excluir=excluir,
        saida=pasta / nome,
        salvar_previsoes=True,
    )
    novas = [
        {"experimento": nome, "excluidas": ",".join(excluir), **linha}
        for linha in linhas
        if linha["estimador"] == "com_clima"
    ]
    arquivo = pasta / "resultados.parquet"
    antigas = pq.read_table(arquivo).to_pylist() if arquivo.exists() else []
    antigas = [r for r in antigas if not (r["experimento"] == nome and r["alvo"] == alvo)]
    pq.write_table(pa.Table.from_pylist(antigas + novas), arquivo)
    return novas


def somar(ml_dir: Path, partes: tuple[str, ...], alvo: str) -> list[dict]:
    """Soma as previsões dos experimentos em `partes` e avalia o resultado contra `alvo`.

    Devolve uma linha por ano e janela.
    """
    import numpy as np
    import pyarrow.parquet as pq

    tabela = pq.read_table(ml_dir / "rotulos" / "part-0.parquet", columns=["CodConjunto", "Hora", alvo])
    hora = tabela["Hora"].to_numpy()
    ano = hora.astype("datetime64[Y]").astype(int) + 1970
    _, conjunto = np.unique(tabela["CodConjunto"].to_numpy(zero_copy_only=False), return_inverse=True)
    y = tabela[alvo].to_numpy().astype(np.float64)
    linhas = []
    for a in ANOS_SELECAO:
        previsto = sum(
            np.load(ml_dir / "experimentos" / p / f"previsto_com_clima_{a}.npy").astype(np.float64)
            for p in partes
        )
        m = ano == a
        for horas in avaliacao.JANELAS_H:
            obs_j, prev_j = avaliacao.somar_janelas(conjunto[m], hora[m], horas, y[m], previsto)
            linhas.append({"ano_teste": a, "janela_h": horas, **avaliacao.metricas(obs_j, prev_j)})
    return linhas
