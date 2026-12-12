"""Pontos de clima e download do histórico do Open-Meteo.

Cada conjunto com polígono é ligado ao ponto de uma grade regular de 0,1° que contém o
`representative_point` do seu polígono. Os pontos distintos são consultados na API de
histórico de previsões com o modelo `ecmwf_ifs` (HRES, 9 km), um arquivo bruto por ponto e
período, gravado exatamente como a API devolveu.

Os modelos de `MODELOS_ALTERNATIVOS` são baixados nos mesmos pontos, com menos variáveis e a
partir do primeiro ano com dados. Todos dividem o mesmo orçamento de chamadas.

O estado do download é o próprio conjunto de arquivos em disco: um ano fechado é um
arquivo `AAAA.json`; o ano em curso é completado em arquivos `AAAA_FIM.json`, em que FIM é
a última data contida. Reexecutar só pede o que falta.

Limites do plano gratuito (por chamada ponderada): 600 por minuto, 5.000 por hora e 10.000
por dia. Uma requisição de um ano com 14 variáveis pesa cerca de 36,6 chamadas.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import requests
import shapely

MODELO = "ecmwf_ifs"
URL = "https://historical-forecast-api.open-meteo.com/v1/forecast"
PASSO_GRAUS = 0.1
ANO_INICIAL = 2020
VARIAVEIS = (
    "wind_speed_10m",
    "wind_gusts_10m",
    "wind_direction_10m",
    "precipitation",
    "rain",
    "temperature_2m",
    "relative_humidity_2m",
    "dew_point_2m",
    "surface_pressure",
    "pressure_msl",
    "cloud_cover",
    "cloud_cover_low",
    "cape",
    "weather_code",
)
# Modelo -> primeiro ano com dados no histórico de previsões.
MODELOS_ALTERNATIVOS = {"gfs_seamless": 2021, "icon_seamless": 2022}
VARIAVEIS_ALTERNATIVAS = ("wind_speed_10m", "wind_gusts_10m", "precipitation", "cape")
LIMITE_MINUTO = 600.0
LIMITE_HORA = 5000.0
LIMITE_DIA = 10000.0
# Margem sobre os limites da API, para que outras requisições não os estourem.
FOLGA = 0.9
CUSTO_PADRAO = 40.0
ESPERA_ERRO_S = 60.0
MAX_TENTATIVAS = 5


class LimiteDiario(RuntimeError):
    """O orçamento diário de chamadas acabou; a execução seguinte retoma o download."""


def id_ponto(lat: float, lon: float) -> str:
    return f"{lat:+.1f}_{lon:+.1f}"


def ponto_da_geometria(geom: shapely.Geometry) -> tuple[float, float]:
    """Latitude e longitude do ponto da grade que contém o ponto interior da geometria."""
    p = geom.representative_point()
    return round(round(p.y / PASSO_GRAUS) * PASSO_GRAUS, 1), round(
        round(p.x / PASSO_GRAUS) * PASSO_GRAUS, 1
    )


def construir_pontos(conjuntos: pa.Table, municipio: str | None = None) -> pa.Table:
    """Tabela `CodConjunto -> ponto` para os conjuntos com polígono.

    `municipio` restringe aos conjuntos cujo município predominante tem o código IBGE dado.
    """
    linhas = conjuntos.to_pylist()
    saida = []
    for r in linhas:
        if not r["TemPoligono"]:
            continue
        if municipio is not None and r["CodMunicipioPredominante"] != municipio:
            continue
        lat, lon = ponto_da_geometria(shapely.from_wkb(r["GeometriaWkb"]))
        saida.append(
            {
                "CodConjunto": r["CodConjunto"],
                "PontoId": id_ponto(lat, lon),
                "Latitude": lat,
                "Longitude": lon,
            }
        )
    saida.sort(key=lambda r: r["CodConjunto"])
    esquema = pa.schema(
        [
            ("CodConjunto", pa.string()),
            ("PontoId", pa.string()),
            ("Latitude", pa.float64()),
            ("Longitude", pa.float64()),
        ]
    )
    return pa.Table.from_pylist(saida, schema=esquema)


def gravar_pontos(conjuntos_parquet: Path, silver_dir: Path, municipio: str | None = None) -> dict:
    pontos = construir_pontos(pq.read_table(conjuntos_parquet), municipio)
    destino = silver_dir / "clima_pontos"
    destino.mkdir(parents=True, exist_ok=True)
    pq.write_table(pontos, destino / "part-0.parquet")
    return {"conjuntos": pontos.num_rows, "pontos": len(set(pontos["PontoId"].to_pylist()))}


def pontos_distintos(pontos: pa.Table) -> list[tuple[str, float, float]]:
    vistos = {
        (r["PontoId"], r["Latitude"], r["Longitude"]) for r in pontos.to_pylist()
    }
    return sorted(vistos)


@dataclass
class Tarefa:
    ponto: str
    lat: float
    lon: float
    inicio: date
    fim: date
    arquivo: Path
    modelo: str = MODELO
    variaveis: tuple[str, ...] = VARIAVEIS


def plano_do_modelo(modelo: str) -> tuple[int, tuple[str, ...]]:
    """Ano inicial e variáveis pedidas para o modelo."""
    if modelo == MODELO:
        return ANO_INICIAL, VARIAVEIS
    return MODELOS_ALTERNATIVOS[modelo], VARIAVEIS_ALTERNATIVAS


def custo_estimado(tarefa: Tarefa) -> float:
    """Peso da requisição: dias / 14, multiplicado por variáveis / 10 quando passam de dez."""
    dias = (tarefa.fim - tarefa.inicio).days + 1
    return max(1.0, dias / 14) * max(1.0, len(tarefa.variaveis) / 10)


def _fim_do_arquivo(nome: str) -> date | None:
    """Última data contida num arquivo `AAAA.json` ou `AAAA_AAAA-MM-DD.json`."""
    base = nome.removesuffix(".json")
    if "_" in base:
        return date.fromisoformat(base.split("_", 1)[1])
    return date(int(base), 12, 31)


def planejar(
    pontos: list[tuple[str, float, float]],
    raw_dir: Path,
    ate: date,
    ano_inicial: int | None = None,
    modelo: str = MODELO,
) -> list[Tarefa]:
    """Tarefas pendentes: o que falta entre o início do período e a data `ate`."""
    primeiro_ano, variaveis = plano_do_modelo(modelo)
    ano_inicial = ano_inicial or primeiro_ano
    tarefas: list[Tarefa] = []
    for ponto, lat, lon in pontos:
        pasta = raw_dir / ponto
        cobertos: dict[int, date] = {}
        if pasta.exists():
            for f in pasta.glob("*.json"):
                fim = _fim_do_arquivo(f.name)
                ano = int(f.name[:4])
                if fim is not None and fim > cobertos.get(ano, date.min):
                    cobertos[ano] = fim
        for ano in range(ano_inicial, ate.year + 1):
            inicio = date(ano, 1, 1)
            if ano in cobertos:
                inicio = cobertos[ano] + timedelta(days=1)
            fim = min(date(ano, 12, 31), ate)
            if inicio > fim:
                continue
            nome = f"{ano}.json" if fim == date(ano, 12, 31) else f"{ano}_{fim.isoformat()}.json"
            tarefas.append(Tarefa(ponto, lat, lon, inicio, fim, pasta / nome, modelo, variaveis))
    return tarefas


@dataclass
class Orcamento:
    """Contabiliza as chamadas ponderadas na hora e no dia, persistidas entre execuções."""

    arquivo: Path
    agora: Callable[[], float] = time.time
    registros: list[tuple[float, float]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.arquivo.exists():
            for linha in self.arquivo.read_text().splitlines():
                t, c = linha.split()
                self.registros.append((float(t), float(c)))

    def gasto(self, janela_s: float) -> float:
        corte = self.agora() - janela_s
        return sum(c for t, c in self.registros if t >= corte)

    def registrar(self, custo: float) -> None:
        self.registros.append((self.agora(), custo))
        self.arquivo.parent.mkdir(parents=True, exist_ok=True)
        with self.arquivo.open("a") as f:
            f.write(f"{self.agora():.0f} {custo}\n")

    def espera_hora_s(self, custo: float) -> float:
        """Segundos até que caibam `custo` chamadas na janela de uma hora."""
        if self.gasto(3600) + custo <= LIMITE_HORA * FOLGA:
            return 0.0
        agora = self.agora()
        acumulado = self.gasto(3600) + custo
        for t, c in sorted(self.registros):
            if t < agora - 3600:
                continue
            acumulado -= c
            if acumulado <= LIMITE_HORA * FOLGA:
                return t + 3600 - agora + 1
        return 3600.0

    def cabe_no_dia(self, custo: float) -> bool:
        return self.gasto(86400) + custo <= LIMITE_DIA * FOLGA


def _requisitar(
    sessao: requests.Session, tarefa: Tarefa, dormir: Callable[[float], None]
) -> requests.Response:
    params = {
        "latitude": tarefa.lat,
        "longitude": tarefa.lon,
        "start_date": tarefa.inicio.isoformat(),
        "end_date": tarefa.fim.isoformat(),
        "hourly": ",".join(tarefa.variaveis),
        "models": tarefa.modelo,
        "timezone": "UTC",
    }
    for tentativa in range(1, MAX_TENTATIVAS + 1):
        try:
            resposta = sessao.get(URL, params=params, timeout=120)
        except requests.RequestException:
            if tentativa == MAX_TENTATIVAS:
                raise
            dormir(ESPERA_ERRO_S)
            continue
        if resposta.status_code == 200:
            return resposta
        motivo = _motivo(resposta)
        if resposta.status_code == 429:
            if "daily" in motivo:
                raise LimiteDiario(motivo)
            dormir(3600.0 if "hourly" in motivo else ESPERA_ERRO_S)
            continue
        if resposta.status_code >= 500 and tentativa < MAX_TENTATIVAS:
            dormir(ESPERA_ERRO_S)
            continue
        resposta.raise_for_status()
    raise RuntimeError(f"Sem resposta válida da API para {tarefa.ponto} {tarefa.inicio}")


def _motivo(resposta: requests.Response) -> str:
    try:
        return str(resposta.json().get("reason", "")).lower()
    except ValueError:
        return resposta.text.lower()


def baixar(
    tarefas: list[Tarefa],
    uso_arquivo: Path,
    sessao: requests.Session | None = None,
    dormir: Callable[[float], None] = time.sleep,
    agora: Callable[[], float] = time.time,
    limite: int | None = None,
) -> dict[str, float]:
    """Executa as tarefas respeitando os limites. Interrompe ao esgotar o orçamento diário.

    O arquivo só aparece em disco após a resposta completa, então uma interrupção nunca
    deixa um arquivo parcial.
    """
    sessao = sessao or requests.Session()
    orcamento = Orcamento(uso_arquivo, agora)
    custo_estimado = CUSTO_PADRAO
    feitas = 0
    custo_total = 0.0
    parou_por_limite = False
    for tarefa in tarefas:
        if limite is not None and feitas >= limite:
            break
        if not orcamento.cabe_no_dia(custo_estimado):
            parou_por_limite = True
            break
        espera = orcamento.espera_hora_s(custo_estimado)
        if espera:
            dormir(espera)
        try:
            resposta = _requisitar(sessao, tarefa, dormir)
        except LimiteDiario:
            parou_por_limite = True
            break
        custo = float(resposta.headers.get("X-RateLimit-Cost", custo_estimado))
        restante = float(resposta.headers.get("X-RateLimit-Remaining", LIMITE_MINUTO))
        custo_estimado = custo
        orcamento.registrar(custo)
        custo_total += custo
        tarefa.arquivo.parent.mkdir(parents=True, exist_ok=True)
        parcial = tarefa.arquivo.with_suffix(".json.tmp")
        parcial.write_bytes(resposta.content)
        parcial.replace(tarefa.arquivo)
        feitas += 1
        if restante < custo * 2:
            dormir(float(resposta.headers.get("X-RateLimit-Window", 60)))
    return {
        "baixadas": feitas,
        "pendentes": len(tarefas) - feitas,
        "chamadas": round(custo_total, 1),
        "parou_por_limite_diario": parou_por_limite,
    }


def ultimo_dia_disponivel(agora: datetime | None = None) -> date:
    """Dia anterior ao atual em UTC, o último com as 24 horas disponíveis."""
    return ((agora or datetime.now(timezone.utc)).date()) - timedelta(days=1)


def carregar_bruto(arquivo: Path) -> dict:
    return json.loads(arquivo.read_text(encoding="utf-8"))
