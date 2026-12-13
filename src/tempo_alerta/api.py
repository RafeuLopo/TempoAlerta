"""API FastAPI sobre `gold/serving`, que também entrega o site compilado.

As tabelas são lidas uma vez, na criação da aplicação. O modelo de `gold/serving/cenario` é
carregado no primeiro pedido a `/api/cenario`; sem ele, o restante da API funciona.
"""

from __future__ import annotations

import datetime as dt
import json
from functools import cached_property
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from tempo_alerta import cenario, regioes, serving

# Períodos de até este número de dias têm a série do histórico por dia; os maiores, por mês.
DIAS_DA_SERIE_DIARIA = 62

DIVISOES = {
    "zonas": "Zonas e sub-regiões",
    "municipios": "Municípios",
    "distritos": "Distritos",
    "sub_regioes": "Sub-regiões",
    "area": "Área inteira",
}


def _numero(valor: float, casas: int = 1) -> float | None:
    return None if not np.isfinite(valor) else round(float(valor), casas)


def _somar(tabela: pa.Table, chaves: list[str], campos: tuple[str, ...]) -> list[dict]:
    """Soma de `campos` por combinação de `chaves`, na ordem das chaves."""
    somada = tabela.group_by(chaves).aggregate([(c, "sum") for c in campos])
    somada = somada.sort_by([(c, "ascending") for c in chaves])
    return [
        {
            **{k: linha[k] for k in chaves},
            **{c: _numero(linha[f"{c}_sum"]) for c in campos},
        }
        for linha in somada.to_pylist()
    ]


def _matriz(tabela, coluna: str, regioes_na_tabela: int) -> np.ndarray:
    return tabela[coluna].to_numpy(zero_copy_only=False).reshape(regioes_na_tabela, -1)


def superiores(distritos: list[str], municipios: list[str]) -> dict[str, dict[str, str]]:
    """Zona ou sub-região que contém cada distrito ("município / distrito") e cada município.

    O município de São Paulo não entra: ele se divide entre as zonas.
    """
    pais: dict[str, dict[str, str]] = {"distritos": {}, "municipios": {}}
    for nome in distritos:
        municipio, distrito = nome.split(" / ", 1)
        pais["distritos"][nome] = regioes.nome_da_regiao("zonas", municipio, distrito, "")
    for municipio in municipios:
        if municipio != regioes.CAPITAL:
            pais["municipios"][municipio] = regioes.nome_da_regiao("zonas", municipio, None, "")
    return pais


def _aviso(chances: np.ndarray) -> list[str | None]:
    return serving.avisos(np.asarray(chances, dtype=float)).tolist()


class Dados:
    """Tabelas de `gold/serving` organizadas em matrizes região × dia."""

    def __init__(self, pasta: Path):
        self.pasta = pasta
        previsoes = pq.read_table(pasta / "previsoes.parquet")
        self.divisoes = {}
        for chave in DIVISOES:
            t = previsoes.filter(pc.equal(previsoes["Divisao"], chave))
            if not t.num_rows:
                continue
            nomes = list(dict.fromkeys(t["Regiao"].to_pylist()))
            matriz = lambda c: _matriz(t, c, len(nomes))  # noqa: B023
            self.divisoes[chave] = {
                "regioes": nomes,
                "previsto": matriz("Previsto"),
                "observado": matriz("Observado"),
                "normal": matriz("Normal"),
                "chance": matriz("Chance").astype(float),
            }
            self.datas = [str(d) for d in matriz("Data")[0].astype("datetime64[D]")]
        self.indice = {d: i for i, d in enumerate(self.datas)}
        self.poligonos = pq.read_table(pasta / "regioes.parquet").to_pylist()
        self.metricas = pq.read_table(pasta / "metricas.parquet").to_pylist()
        clima = pq.read_table(pasta / "clima.parquet").to_pylist()
        self.clima = {str(r["Data"]): r for r in clima}
        datas = pq.read_table(pasta / "historico.parquet", columns=["Data"])["Data"]
        extremos = pc.min_max(datas).as_py()
        self.periodo = {"de": str(extremos["min"]), "ate": str(extremos["max"])}
        self._historico: dict[str, pa.Table] = {}
        consumidores = pasta / "consumidores.parquet"
        self.consumidores = pq.read_table(consumidores).to_pylist() if consumidores.is_file() else []
        self._clima_das_regioes()

    def _clima_das_regioes(self) -> None:
        """Acrescenta a cada divisão as matrizes região × dia de rajada e chuva."""
        t = pq.read_table(self.pasta / "clima_regioes.parquet")
        for chave, v in self.divisoes.items():
            parte = t.filter(pc.equal(t["Divisao"], chave))
            nomes = list(dict.fromkeys(parte["Regiao"].to_pylist()))
            datas = [str(x) for x in parte["Data"].to_pylist()[: parte.num_rows // len(nomes)]]
            linhas = [nomes.index(n) for n in v["regioes"]]
            colunas = [datas.index(x) for x in self.datas]
            for coluna in ("Rajada", "Chuva"):
                v[coluna.lower()] = _matriz(parte, coluna, len(nomes))[np.ix_(linhas, colunas)]

    def historico(self, divisao: str) -> pa.Table:
        """Histórico diário das regiões da divisão, lido no primeiro pedido e sem as programadas."""
        if divisao not in self._historico:
            t = pq.read_table(self.pasta / "historico.parquet", filters=[("Divisao", "=", divisao)])
            self._historico[divisao] = t.filter(pc.not_equal(t["GrupoCausa"], "PROGRAMADA"))
        return self._historico[divisao]

    def no_periodo(self, tabela: pa.Table, de: dt.date | None, ate: dt.date | None) -> pa.Table:
        de = de or dt.date.fromisoformat(self.periodo["de"])
        ate = ate or dt.date.fromisoformat(self.periodo["ate"])
        return tabela.filter(
            pc.and_(
                pc.greater_equal(tabela["Data"], pa.scalar(de, pa.date32())),
                pc.less_equal(tabela["Data"], pa.scalar(ate, pa.date32())),
            )
        )

    @cached_property
    def cenario(self) -> cenario.Cenario:
        return cenario.Cenario(self.pasta / "cenario")

    def divisao(self, chave: str) -> dict:
        if chave not in self.divisoes:
            raise HTTPException(404, f"Divisão desconhecida: {chave}")
        return self.divisoes[chave]

    def dia(self, data: str) -> int:
        if data not in self.indice:
            raise HTTPException(404, f"Sem previsão para {data}")
        return self.indice[data]

    def regiao(self, divisao: str, nome: str) -> int:
        nomes = self.divisao(divisao)["regioes"]
        if nome not in nomes:
            raise HTTPException(404, f"Região desconhecida: {nome}")
        return nomes.index(nome)

    def clima_do_dia(self, data: str) -> dict:
        r = self.clima[data]
        return {"rajada": _numero(r["Rajada"]), "chuva": _numero(r["Chuva"])}


def criar_app(base: Path, site: Path | None = None) -> FastAPI:
    """Aplicação que lê `base/gold/serving` e, se existir, entrega o site de `site`."""
    d = Dados(base / "gold" / "serving")
    app = FastAPI(title="Tempo & Alerta", version="2.0.0")

    @app.get("/api/meta")
    def meta():
        return {
            "divisoes": [
                {"id": k, "nome": DIVISOES[k], "regioes": v["regioes"]}
                for k, v in d.divisoes.items()
            ],
            "datas": d.datas,
            "historico": d.periodo,
            "superiores": superiores(
                *(d.divisoes.get(n, {}).get("regioes", []) for n in ("distritos", "municipios"))
            ),
            "limites": {
                "atencao": regioes.CHANCE_ATENCAO,
                "alerta": regioes.CHANCE_ALERTA,
                "fator_ruim": regioes.FATOR_RUIM,
                "minimo_ruim": regioes.MINIMO_RUIM,
            },
        }

    @app.get("/api/regioes/{divisao}")
    def poligonos(divisao: str):
        d.divisao(divisao)
        return {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"nome": p["Regiao"]},
                    "geometry": json.loads(p["GeoJson"]),
                }
                for p in d.poligonos
                if p["Divisao"] == divisao
            ],
        }

    @app.get("/api/dias/{data}")
    def dia(data: str, divisao: str = "zonas"):
        v, i = d.divisao(divisao), d.dia(data)
        avisos = _aviso(v["chance"][:, i])
        semana_inicio = min(max(i - 3, 0), max(len(d.datas) - 7, 0))
        semana = []
        for j in range(semana_inicio, min(semana_inicio + 7, len(d.datas))):
            do_dia = _aviso(v["chance"][:, j])
            semana.append(
                {
                    "data": d.datas[j],
                    "calculado": any(a is not None for a in do_dia),
                    "alertas": do_dia.count("alerta"),
                    "atencoes": do_dia.count("atencao"),
                    **d.clima_do_dia(d.datas[j]),
                }
            )
        return {
            "data": data,
            "clima": d.clima_do_dia(data),
            "semana": semana,
            "regioes": [
                {
                    "regiao": nome,
                    "previsto": _numero(v["previsto"][k, i]),
                    "observado": _numero(v["observado"][k, i], 0),
                    "normal": _numero(v["normal"][k, i]),
                    "chance": _numero(v["chance"][k, i], 3),
                    "aviso": avisos[k],
                    "rajada": _numero(v["rajada"][k, i]),
                    "chuva": _numero(v["chuva"][k, i]),
                }
                for k, nome in enumerate(v["regioes"])
            ],
        }

    @app.get("/api/previsao")
    def previsao(divisao: str = "zonas"):
        """Previsão de hoje e dos próximos dias, lida a cada pedido para refletir a atualização."""
        d.divisao(divisao)
        arquivo = d.pasta / "previsao.json"
        if not arquivo.is_file():
            raise HTTPException(503, "Previsão ausente; rode `prever`.")
        r = json.loads(arquivo.read_text(encoding="utf-8"))
        if divisao not in r["divisoes"]:
            raise HTTPException(404, f"Sem previsão para a divisão {divisao}")
        return {
            "emitida_em": r["emitida_em"],
            "faltas_ate": r["faltas_ate"],
            "dias": r["divisoes"][divisao],
        }

    @app.get("/api/series/{divisao}")
    def serie(divisao: str, regiao: str, de: str | None = None, ate: str | None = None):
        v, k = d.divisao(divisao), d.regiao(divisao, regiao)
        i = d.dia(de) if de else 0
        j = d.dia(ate) if ate else len(d.datas) - 1
        faixa = slice(i, j + 1)
        return {
            "datas": d.datas[faixa],
            "previsto": [_numero(x) for x in v["previsto"][k, faixa]],
            "observado": [_numero(x, 0) for x in v["observado"][k, faixa]],
            "normal": [_numero(x) for x in v["normal"][k, faixa]],
            "chance": [_numero(x, 3) for x in v["chance"][k, faixa]],
            "aviso": _aviso(v["chance"][k, faixa]),
        }

    @app.get("/api/destaques")
    def destaques(quantos: int = Query(10, ge=1, le=50)):
        """Dias com mais faltas em relação à média do ano anterior, na área inteira."""
        v = d.divisao("area")
        razao = np.nan_to_num(v["observado"][0] / v["normal"][0])
        return [
            {
                "data": d.datas[i],
                "observado": _numero(v["observado"][0, i], 0),
                "previsto": _numero(v["previsto"][0, i]),
                "normal": _numero(v["normal"][0, i]),
                "chance": _numero(v["chance"][0, i], 3),
                **d.clima_do_dia(d.datas[i]),
            }
            for i in np.argsort(-razao, kind="stable")[:quantos]
        ]

    @app.get("/api/metricas")
    def metricas():
        return [
            {k: (_numero(x, 4) if isinstance(x, float) else x) for k, x in m.items()}
            for m in d.metricas
            if m["nivel"] in DIVISOES
        ]

    @app.get("/api/alertas")
    def alertas():
        """Alertas emitidos e dias ruins de cada divisão, nos dias que têm chance calculada."""
        saida = []
        for chave, v in d.divisoes.items():
            com_chance = np.isfinite(v["chance"])
            if chave == "area" or not com_chance.any():
                continue
            ruim = (v["observado"] >= regioes.FATOR_RUIM * v["normal"]) & (
                v["observado"] >= regioes.MINIMO_RUIM
            )
            ruim &= com_chance
            alerta = np.nan_to_num(v["chance"]) >= regioes.CHANCE_ALERTA
            anos = sorted({d.datas[i][:4] for i in np.flatnonzero(com_chance.any(axis=0))})
            saida.append(
                {
                    "divisao": chave,
                    "nome": DIVISOES[chave],
                    "de": anos[0],
                    "ate": anos[-1],
                    "alertas": int(alerta.sum()),
                    "confirmados": int((alerta & ruim).sum()),
                    "dias_ruins": int(ruim.sum()),
                }
            )
        return saida

    @app.get("/api/historico/{divisao}")
    def historico(divisao: str, regiao: str, de: dt.date | None = None, ate: dt.date | None = None):
        """Causas e evolução das interrupções da região no período, e o total de cada ano."""
        d.regiao(divisao, regiao)
        t = d.historico(divisao)
        t = t.filter(pc.equal(t["Regiao"], regiao))
        datas = pc.cast(t["Data"], pa.string())
        t = t.append_column("Ano", pc.utf8_slice_codeunits(datas, 0, 4))
        periodo = d.no_periodo(t, de, ate)
        inicio = de or dt.date.fromisoformat(d.periodo["de"])
        fim = ate or dt.date.fromisoformat(d.periodo["ate"])
        unidade = "dia" if (fim - inicio).days <= DIAS_DA_SERIE_DIARIA else "mes"
        datas = pc.cast(periodo["Data"], pa.string())
        quando = pc.utf8_slice_codeunits(datas, 0, 10 if unidade == "dia" else 7)
        return {
            "causas": _somar(periodo, ["GrupoCausa"], serving.CAMPOS_HISTORICO),
            "unidade": unidade,
            "serie": _somar(periodo.append_column("Quando", quando), ["Quando"], ("Ocorrencias",)),
            "anos": _somar(t, ["Ano"], ("Ocorrencias",)),
        }

    @app.get("/api/panorama/{divisao}")
    def panorama(divisao: str, de: dt.date | None = None, ate: dt.date | None = None):
        """Somas do período em cada região da divisão, sem as interrupções programadas."""
        d.divisao(divisao)
        ativos = {c["Regiao"]: c["Consumidores"] for c in d.consumidores if c["Divisao"] == divisao}
        if not ativos:
            raise HTTPException(503, "Consumidores por região ausentes; rode `gold-serving`.")
        t = d.no_periodo(d.historico(divisao), de, ate)
        somas = {r.pop("Regiao"): r for r in _somar(t, ["Regiao"], serving.CAMPOS_HISTORICO)}
        causas: dict[str, dict] = {nome: {} for nome in somas}
        for r in _somar(t, ["Regiao", "GrupoCausa"], ("Ocorrencias", "ConsumidoresHora")):
            causas[r["Regiao"]][r["GrupoCausa"]] = {
                "ocorrencias": r["Ocorrencias"],
                "consumidores_hora": r["ConsumidoresHora"],
            }
        return [
            {
                "regiao": nome,
                "consumidores": _numero(ativos[nome], 0),
                **somas[nome],
                "causas": causas[nome],
            }
            for nome in ativos
            if nome in somas
        ]

    @app.get("/api/cenario/{data}")
    def simular(
        data: str,
        divisao: str = "zonas",
        rajada: float | None = Query(None, ge=5, le=150),
        chuva: float | None = Query(None, ge=0, le=150),
    ):
        v, i = d.divisao(divisao), d.dia(data)
        if not (d.pasta / "cenario" / "meta.json").is_file():
            raise HTTPException(503, "Modelo do cenário ausente; rode `cenario-modelo`.")
        if divisao not in d.cenario.niveis:
            raise HTTPException(404, f"Sem cenário para a divisão {divisao}")
        r = d.cenario.simular(data, divisao, rajada, chuva)
        coef = r["coeficientes"]
        normal = np.array([v["normal"][v["regioes"].index(n), i] for n in r["regioes"]])
        lados = {}
        for lado in ("original", "cenario"):
            chance = (
                np.full(len(normal), np.nan)
                if coef is None
                else regioes.chance_de_dia_ruim(np.array(coef), r[lado], normal)
            )
            lados[lado] = (r[lado], chance, _aviso(chance))
        base = d.cenario.clima_do_dia(data)
        return {
            "data": data,
            "clima": {k: _numero(x) for k, x in base.items()},
            "usado": {
                "rajada": _numero(base["rajada"] if rajada is None else rajada),
                "chuva": _numero(base["chuva"] if chuva is None else chuva),
            },
            "regioes": [
                {
                    "regiao": nome,
                    "normal": _numero(normal[k]),
                    **{
                        lado: {
                            "previsto": _numero(previsto[k]),
                            "chance": _numero(chance[k], 3),
                            "aviso": aviso[k],
                        }
                        for lado, (previsto, chance, aviso) in lados.items()
                    },
                }
                for k, nome in enumerate(r["regioes"])
            ],
        }

    if site and (site / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=site / "assets"), name="assets")

        @app.get("/{caminho:path}", include_in_schema=False)
        def pagina(caminho: str):
            if caminho.startswith("api/"):
                raise HTTPException(404)
            return FileResponse(site / "index.html")

    return app
