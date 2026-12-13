"""Modelo por região salvo em disco e recálculo de um dia com rajada e chuva alteradas.

`salvar_modelo` treina o mesmo modelo de `avaliar-regioes` para as divisões somadas
(`regioes.NIVEIS_SOMADOS`), um por ano avaliado, e grava em `gold/serving/cenario`:

- `modelo_AAAA.txt`: o LightGBM treinado com os anos anteriores a `AAAA`;
- `entradas.npz`: entradas do modelo por distrito e dia;
- `horas.npz`: rajada, vento, chuva e CAPE por conjunto, dia e hora, do ECMWF e do GFS;
- `meta.json`: datas, nomes das entradas, pesos das unidades, regiões de cada divisão e os
  coeficientes da chance.

`Cenario.simular` multiplica a rajada e o vento horários do dia escolhido, ajusta a chuva,
recalcula as entradas que dependem deles e aplica o modelo do ano do dia. Pressão, temperatura,
umidade, CAPE e as faltas recentes permanecem as do dia. Sem alteração, o resultado é igual à
previsão gravada.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from tempo_alerta import regioes

ANOS = (2023, 2024, 2025, 2026)
ATRASO_DIAS = 2
JANELA = 30  # dias de clima que alimentam as entradas de um dia (chuva acumulada em 30 dias)
CHUVA_MINIMA_PARA_ESCALAR = 1.0  # mm na média dos conjuntos
HORAS_DE_CHUVA = slice(14, 20)  # onde entra a chuva acrescentada a um dia seco
COLUNAS_ECMWF = ("rajada", "vento", "chuva", "chuva_72h")
COLUNAS_NEUTRAS = ("pressao", "pressao_var_3h", "temperatura", "umidade", "feriado")


def depende_do_cenario(nome: str) -> bool:
    """Se a entrada é calculada a partir de rajada, vento ou chuva."""
    return any(t in nome for t in ("rajada", "vento", "chuva"))


def ajustar_chuva(chuva: np.ndarray, atual: float, alvo: float) -> np.ndarray:
    """Chuva por conjunto e hora de um dia cuja média nos conjuntos passa a ser `alvo` mm.

    Com chuva relevante, as horas são multiplicadas. Num dia quase seco não há distribuição a
    ampliar: o que falta é repartido entre as horas de `HORAS_DE_CHUVA`.
    """
    if alvo == atual:
        return chuva
    if alvo < atual or atual >= CHUVA_MINIMA_PARA_ESCALAR:
        return chuva * (alvo / atual)
    saida = chuva.copy()
    horas = range(24)[HORAS_DE_CHUVA]
    saida[:, HORAS_DE_CHUVA] += (alvo - atual) / len(horas)
    return saida


def soma_72h(horas: np.ndarray) -> np.ndarray:
    """Soma móvel de 72 horas ao longo do último eixo."""
    acumulado = np.cumsum(horas, axis=-1)
    saida = acumulado.copy()
    saida[..., 72:] -= acumulado[..., :-72]
    return saida


def salvar_modelo(gold_dir: Path, silver_dir: Path, raw_dir: Path) -> dict[str, float]:
    """Treina, grava em `gold/serving/cenario` e devolve a maior diferença para as previsões."""
    import lightgbm as lgb

    features, codigos, dias, por_conjunto = regioes.carregar_base(gold_dir / "ml")
    ano = dias.astype("datetime64[Y]").astype(int) + 1970
    enderecos = regioes.ler_enderecos(silver_dir, raw_dir)
    finas, contagem, peso = regioes.pesos(
        regioes.unidades_finas(enderecos), "municipios", codigos, fracao_minima=0
    )
    treinado = contagem @ por_conjunto
    gfs = regioes.ler_gfs(silver_dir, codigos, dias)
    entradas = regioes.montar_entradas(features, gfs, treinado, peso, dias, ATRASO_DIAS)
    nomes = list(entradas)
    cubo = np.stack([entradas[n] for n in nomes])
    base = np.log(np.maximum(entradas["normal_365d"], 0.5))
    com_historia = ~np.isnan(entradas["normal_365d"][0])

    saida = gold_dir / "serving" / "cenario"
    saida.mkdir(parents=True, exist_ok=True)
    previsto = np.full(treinado.shape, np.nan)
    for a in ANOS:
        treino, teste = (ano < a) & com_historia, ano == a
        x = cubo[:, :, treino].reshape(len(nomes), -1).T
        dados = lgb.Dataset(x, treinado[:, treino].ravel(), init_score=base[:, treino].ravel())
        modelo = lgb.train(regioes.PARAMETROS, dados, regioes.RODADAS)
        modelo.save_model(str(saida / f"modelo_{a}.txt"))
        x = cubo[:, :, teste].reshape(len(nomes), -1).T
        p = np.exp(modelo.predict(x, raw_score=True) + base[:, teste].ravel())
        previsto[:, teste] = p.reshape(len(finas), -1)

    niveis, diferenca = {}, {}
    for nivel in regioes.NIVEIS_SOMADOS:
        pasta = gold_dir / "ml" / "avaliacao" / "regioes" / nivel
        t = pq.read_table(pasta / "previsoes.parquet")
        nomes_regioes = list(dict.fromkeys(t["Regiao"].to_pylist()))
        matriz = lambda c: t[c].to_numpy().reshape(len(nomes_regioes), -1)  # noqa: B023
        datas = matriz("Data")[0].astype("datetime64[D]")
        colunas = np.searchsorted(dias, datas)
        soma = regioes.matriz_de_soma(enderecos, nivel, nomes_regioes, finas)
        diferenca[nivel] = float(np.abs(soma @ previsto[:, colunas] - matriz("Previsto")).max())
        niveis[nivel] = {
            "regioes": nomes_regioes,
            "soma": soma.tolist(),
            "coeficientes": _coeficientes(t, nomes_regioes),
        }

    np.savez_compressed(saida / "entradas.npz", entradas=cubo.astype(np.float64))
    forma = (len(codigos), len(dias), 24)
    horas = {
        f"ecmwf_{c}": np.nan_to_num(
            features[c].to_numpy(zero_copy_only=False).astype(np.float32)
        ).reshape(len(codigos), -1)[:, : len(dias) * 24].reshape(forma)
        for c in COLUNAS_ECMWF
    }
    horas |= {f"gfs_{c}": v for c, v in gfs.items()}
    np.savez_compressed(saida / "horas.npz", **horas)
    meta = {
        "datas": [str(d) for d in dias],
        "entradas": nomes,
        "peso": peso.tolist(),
        "niveis": niveis,
    }
    (saida / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return diferenca


def _coeficientes(previsoes: pa.Table, nomes: list[str]) -> dict[str, list]:
    """Coeficientes da chance de cada ano, ajustados nas previsões do ano anterior."""
    matriz = lambda c: previsoes[c].to_numpy().reshape(len(nomes), -1)
    datas = matriz("Data")[0].astype("datetime64[D]")
    ano = datas.astype("datetime64[Y]").astype(int) + 1970
    observado, normal, previsto = matriz("Observado"), matriz("Normal"), matriz("Previsto")
    _, coeficientes = regioes.chances_por_ano(observado, normal, previsto, ano, ANOS)
    return {str(a): coef.tolist() for a, coef in coeficientes.items()}


class Cenario:
    """Modelo salvo, pronto para recalcular um dia."""

    def __init__(self, pasta: Path):
        import lightgbm as lgb

        meta = json.loads((pasta / "meta.json").read_text(encoding="utf-8"))
        self.datas = meta["datas"]
        self.nomes = meta["entradas"]
        self.peso = np.array(meta["peso"])
        self.niveis = meta["niveis"]
        with np.load(pasta / "entradas.npz") as z:
            self.entradas = z["entradas"]
        with np.load(pasta / "horas.npz") as z:
            self.horas = {k: z[k] for k in z.files}
        self.modelos = {a: lgb.Booster(model_file=str(pasta / f"modelo_{a}.txt")) for a in ANOS}

    def _indice(self, data: str) -> int:
        if data not in self.datas or int(data[:4]) not in self.modelos:
            raise KeyError(data)
        return self.datas.index(data)

    def clima_do_dia(self, data: str) -> dict[str, float]:
        """Rajada máxima (km/h) e chuva (mm) do dia, na média dos conjuntos (ECMWF)."""
        d = self._indice(data)
        return {
            "rajada": float(self.horas["ecmwf_rajada"][:, d].max(axis=1).mean()),
            "chuva": float(self.horas["ecmwf_chuva"][:, d].sum(axis=1).mean()),
        }

    def prever(self, data: str, rajada: float | None = None, chuva: float | None = None):
        """Faltas previstas por distrito com a rajada máxima e a chuva do dia informadas."""
        d = self._indice(data)
        atual = self.clima_do_dia(data)
        rajada = atual["rajada"] if rajada is None else rajada
        chuva = atual["chuva"] if chuva is None else chuva
        x = self.entradas[:, :, d].copy()
        mudou = not (np.isclose(rajada, atual["rajada"]) and np.isclose(chuva, atual["chuva"]))
        if mudou:
            for nome, valores in self._entradas_alteradas(d, atual, rajada, chuva).items():
                x[self.nomes.index(nome)] = valores
        base = np.log(np.maximum(self.entradas[self.nomes.index("normal_365d"), :, d], 0.5))
        modelo = self.modelos[int(data[:4])]
        return np.exp(modelo.predict(x.T, raw_score=True) + base)

    def _entradas_alteradas(
        self, d: int, atual: dict, rajada: float, chuva: float
    ) -> dict[str, np.ndarray]:
        """Entradas de clima do dia `d`, recalculadas a partir das horas alteradas."""
        ini = max(d - JANELA + 1, 0)
        janela = {k: v[:, ini : d + 1].copy() for k, v in self.horas.items()}
        fator = rajada / atual["rajada"]
        for modelo in ("ecmwf", "gfs"):
            janela[f"{modelo}_rajada"][:, -1] *= fator
            janela[f"{modelo}_vento"][:, -1] *= fator
        antes = janela["ecmwf_chuva"].copy()
        for modelo in ("ecmwf", "gfs"):
            dia = janela[f"{modelo}_chuva"][:, -1]
            media = float(np.nan_to_num(dia).sum(axis=1).mean())
            alvo = chuva if modelo == "ecmwf" else _alvo_gfs(media, atual["chuva"], chuva)
            janela[f"{modelo}_chuva"][:, -1] = ajustar_chuva(dia, media, alvo)
        conjuntos, n = janela["ecmwf_chuva"].shape[:2]
        delta = (janela["ecmwf_chuva"] - antes).reshape(conjuntos, -1)
        janela["ecmwf_chuva_72h"] += soma_72h(delta).reshape(conjuntos, n, 24)

        tabela = {c: janela[f"ecmwf_{c}"].ravel() for c in COLUNAS_ECMWF}
        tabela |= {c: np.zeros(conjuntos * n * 24, np.float32) for c in COLUNAS_NEUTRAS}
        ecmwf = regioes._clima_diario(pa.table(tabela), (conjuntos, n), self.peso)
        ecmwf |= regioes.vespera_e_acumulados(ecmwf)
        gfs = {c: janela[f"gfs_{c}"] for c in regioes.VARIAVEIS_GFS}
        ecmwf |= regioes.resumo_gfs(gfs, self.peso)
        return {
            nome: valores[:, -1]
            for nome, valores in ecmwf.items()
            if nome in self.nomes and depende_do_cenario(nome)
        }

    def simular(
        self, data: str, nivel: str, rajada: float | None = None, chuva: float | None = None
    ) -> dict:
        """Previsto por região do `nivel` com o dia original e o alterado, e os coeficientes."""
        info = self.niveis[nivel]
        soma = np.array(info["soma"])
        return {
            "regioes": info["regioes"],
            "original": soma @ self.prever(data),
            "cenario": soma @ self.prever(data, rajada, chuva),
            "coeficientes": info["coeficientes"].get(data[:4]),
        }


def _alvo_gfs(media_gfs: float, atual: float, alvo: float) -> float:
    """Chuva do GFS que acompanha a mudança pedida para o ECMWF."""
    if alvo == atual:
        return media_gfs
    if atual >= CHUVA_MINIMA_PARA_ESCALAR:
        return media_gfs * alvo / atual
    return media_gfs + (alvo - atual) if alvo > atual else media_gfs * alvo / max(atual, 1e-9)
