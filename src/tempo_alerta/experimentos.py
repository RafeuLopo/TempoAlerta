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
RODADAS = 300
PARAMETROS = {"learning_rate": 0.04}


def rodar(ml_dir: Path, nome: str, excluir: tuple[str, ...] = (), alvo: str = "ocorrencias_vv") -> list[dict]:
    """Executa um experimento e devolve as linhas do modelo com clima."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    pasta = ml_dir / "experimentos"
    linhas = avaliacao.avaliar(
        ml_dir,
        alvo,
        anos_teste=ANOS_SELECAO,
        rodadas=RODADAS,
        parametros=PARAMETROS,
        estimadores=("com_clima",),
        excluir=excluir,
        saida=pasta / nome,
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
