"""Download dos arquivos brutos da ANEEL e do IBGE para `data/raw/`.

Os endereços e os tamanhos vêm dos catálogos públicos: a API do portal de dados
abertos da ANEEL, a busca do ArcGIS Online (geodatabases) e a listagem de
diretórios do IBGE. Um arquivo que já existe com o mesmo tamanho publicado na
fonte é mantido. O download é gravado em um arquivo `.part` e renomeado ao
terminar, depois de conferido o tamanho.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

import requests

from tempo_alerta import silver_geo

FONTES = ("aneel", "ibge")

ANEEL_PACOTE = "https://dadosabertos.aneel.gov.br/api/3/action/package_show"
ANEEL_CONJUNTO_DADOS = "interrupcoes-de-energia-eletrica-nas-redes-de-distribuicao"
DICIONARIOS = {
    "a partir de jan/2026": "dicionario_2026_em_diante.pdf",
    "até dez/2025": "dicionario_ate_2025.pdf",
}

ARCGIS = "https://www.arcgis.com/sharing/rest"
GEODATABASE_ATUAL = "Enel_SP_390_2025-12-31_V11"
GEODATABASES_ANTERIORES = (
    "Enel_SP_390_2019-12-31_M10",
    "Enel_SP_390_2020-12-31_M10",
    "Enel_SP_390_2021-12-31_V10",
    "Enel_SP_390_2022-12-31_V11",
    "Enel_SP_390_2023-12-31_V11",
    "Enel_SP_390_2024-12-31_V11",
)

_CENSO = "Censo_Demografico_2022"
IBGE_CNEFE = (
    "https://ftp.ibge.gov.br/Cadastro_Nacional_de_Enderecos_para_Fins_Estatisticos/"
    f"{_CENSO}/Arquivos_CNEFE/CSV/Municipio/35_SP/"
)
IBGE_SETORES = (
    "https://geoftp.ibge.gov.br/organizacao_do_territorio/malhas_territoriais/"
    "malhas_de_setores_censitarios__divisoes_intramunicipais/censo_2022/setores/gpkg/UF/SP/"
    "SP_setores_CD2022.gpkg"
)
IBGE_AGREGADOS = (
    f"https://ftp.ibge.gov.br/Censos/{_CENSO}/Agregados_por_Setores_Censitarios/"
    "Agregados_por_Setor_csv/"
)

TEMPO_LIMITE_S = 120
MAX_TENTATIVAS = 3
ESPERA_ERRO_S = 10.0
BLOCO = 1024 * 1024


@dataclass(frozen=True)
class Arquivo:
    """Um arquivo publicado: origem, destino relativo a `data/raw/` e tamanho em bytes."""

    url: str
    destino: str
    tamanho: int


def _tamanho(sessao: requests.Session, url: str) -> int:
    resposta = sessao.head(
        url, headers={"Accept-Encoding": "identity"}, allow_redirects=True, timeout=TEMPO_LIMITE_S
    )
    resposta.raise_for_status()
    return int(resposta.headers["Content-Length"])


def _listagem(sessao: requests.Session, url: str) -> list[str]:
    """Nomes dos arquivos `.zip` de uma listagem de diretório."""
    resposta = sessao.get(url, timeout=TEMPO_LIMITE_S)
    resposta.raise_for_status()
    return re.findall(r'href="([^"/?]+\.zip)"', resposta.text)


def interrupcoes(sessao: requests.Session, anos: list[int] | None = None) -> list[Arquivo]:
    """Parquets anuais de interrupções e os dicionários de dados."""
    resposta = sessao.get(
        ANEEL_PACOTE, params={"id": ANEEL_CONJUNTO_DADOS}, timeout=TEMPO_LIMITE_S
    )
    resposta.raise_for_status()
    arquivos = []
    for recurso in resposta.json()["result"]["resources"]:
        url = recurso["url"]
        if recurso["format"] == "PARQUET":
            nome = url.rsplit("/", 1)[-1]
            ano = int(re.search(r"(\d{4})\.parquet$", nome).group(1))
            if anos and ano not in anos:
                continue
            destino = f"aneel/interrupcoes/{nome}"
        elif recurso["format"] == "PDF":
            nome = next((n for t, n in DICIONARIOS.items() if t in recurso["name"]), None)
            if nome is None:
                continue
            destino = f"aneel/dicionarios/{nome}"
        else:
            continue
        tamanho = recurso.get("size") or _tamanho(sessao, url)
        arquivos.append(Arquivo(url, destino, int(tamanho)))
    faltando = set(anos or []) - {
        int(a.destino[-12:-8]) for a in arquivos if a.destino.endswith(".parquet")
    }
    if faltando:
        raise ValueError(f"Anos sem arquivo de interrupções na ANEEL: {sorted(faltando)}")
    return arquivos


def geodatabase(sessao: requests.Session, versao: str, pasta: str = "aneel/bdgd") -> Arquivo:
    """Geodatabase de uma versão, a publicação mais recente se houver mais de uma.

    O título no catálogo é a versão seguida da data de publicação; o arquivo é
    gravado só com o nome da versão.
    """
    resposta = sessao.get(
        f"{ARCGIS}/search",
        params={"f": "json", "num": 100, "q": f"owner:aneel_aneel AND title:{versao}"},
        timeout=TEMPO_LIMITE_S,
    )
    resposta.raise_for_status()
    itens = [
        item
        for item in resposta.json()["results"]
        if item["title"].lower().startswith(f"{versao.lower()}_")
    ]
    if not itens:
        raise ValueError(f"Geodatabase não encontrado no ArcGIS Online: {versao}")
    item = max(itens, key=lambda i: i["title"].rsplit("_", 1)[-1])
    url = f"{ARCGIS}/content/items/{item['id']}/data"
    return Arquivo(url, f"{pasta}/{versao}.gdb.zip", _tamanho(sessao, url))


def censo(sessao: requests.Session, raw_dir: Path) -> list[Arquivo]:
    """Malha de setores de SP e agregados básicos por setor.

    Se já houver um arquivo de agregados em `raw_dir`, ele é mantido, porque a
    camada silver espera um único arquivo e o IBGE põe a data no nome.
    """
    arquivos = [
        Arquivo(
            IBGE_SETORES, "ibge/setores/SP_setores_CD2022.gpkg", _tamanho(sessao, IBGE_SETORES)
        )
    ]
    nomes = sorted(
        n for n in _listagem(sessao, IBGE_AGREGADOS) if n.startswith("Agregados_por_setores_basico")
    )
    if not nomes:
        raise ValueError(f"Agregados básicos não encontrados em {IBGE_AGREGADOS}")
    existentes = sorted((raw_dir / "ibge" / "agregados").glob("Agregados_por_setores_basico*.zip"))
    nome = existentes[0].name if existentes else nomes[-1]
    if nome in nomes:
        url = IBGE_AGREGADOS + nome
        arquivos.append(Arquivo(url, f"ibge/agregados/{nome}", _tamanho(sessao, url)))
    return arquivos


def municipios_necessarios(raw_dir: Path) -> list[str]:
    """Municípios com setores dentro dos conjuntos, a partir do geodatabase e da malha."""
    gdb = next((raw_dir / "aneel" / "bdgd").glob("*.gdb.zip"), None)
    malha = next((raw_dir / "ibge" / "setores").glob("*.gpkg"), None)
    if gdb is None or malha is None:
        raise FileNotFoundError(
            "O CNEFE exige o geodatabase em raw/aneel/bdgd e a malha em raw/ibge/setores"
        )
    _, _, poligonos = silver_geo.ler_poligonos_conjuntos(gdb)
    return sorted(silver_geo.municipios_da_area(malha, poligonos))


def cnefe(sessao: requests.Session, municipios: Iterable[str]) -> list[Arquivo]:
    """Um arquivo do CNEFE por município."""
    por_codigo = {nome.split("_")[0]: nome for nome in _listagem(sessao, IBGE_CNEFE)}
    faltando = sorted(set(municipios) - set(por_codigo))
    if faltando:
        raise ValueError(f"Municípios sem arquivo do CNEFE de SP: {faltando}")
    arquivos = []
    for codigo in sorted(municipios):
        url = IBGE_CNEFE + por_codigo[codigo]
        arquivos.append(Arquivo(url, f"ibge/cnefe/{por_codigo[codigo]}", _tamanho(sessao, url)))
    return arquivos


def atualizado(arquivo: Arquivo, raw_dir: Path) -> bool:
    destino = raw_dir / arquivo.destino
    return destino.exists() and destino.stat().st_size == arquivo.tamanho


def _transferir(sessao: requests.Session, arquivo: Arquivo, parcial: Path) -> None:
    with sessao.get(
        arquivo.url,
        headers={"Accept-Encoding": "identity"},
        stream=True,
        timeout=TEMPO_LIMITE_S,
    ) as resposta:
        resposta.raise_for_status()
        with parcial.open("wb") as saida:
            for bloco in resposta.iter_content(BLOCO):
                saida.write(bloco)
    recebido = parcial.stat().st_size
    if recebido != arquivo.tamanho:
        raise requests.RequestException(
            f"{arquivo.destino}: recebidos {recebido} de {arquivo.tamanho} bytes"
        )


def transferir(
    sessao: requests.Session,
    arquivo: Arquivo,
    raw_dir: Path,
    dormir: Callable[[float], None] = time.sleep,
) -> None:
    """Grava o arquivo no destino, tentando de novo em caso de falha de rede."""
    destino = raw_dir / arquivo.destino
    destino.parent.mkdir(parents=True, exist_ok=True)
    parcial = destino.with_name(destino.name + ".part")
    try:
        for tentativa in range(1, MAX_TENTATIVAS + 1):
            try:
                _transferir(sessao, arquivo, parcial)
                break
            except requests.RequestException:
                if tentativa == MAX_TENTATIVAS:
                    raise
                dormir(ESPERA_ERRO_S)
        parcial.replace(destino)
    finally:
        parcial.unlink(missing_ok=True)


def baixar(
    raw_dir: Path,
    fontes: Iterable[str] = FONTES,
    anos: list[int] | None = None,
    historico: bool = False,
    simular: bool = False,
    sessao: requests.Session | None = None,
    informar: Callable[[str], None] = print,
) -> dict[str, float]:
    """Baixa o que falta ou mudou de tamanho; com `simular`, só lista.

    `anos` restringe os arquivos de interrupções e `historico` inclui os
    geodatabases de anos anteriores, usados por `silver-rede`.
    """
    sessao = sessao or requests.Session()
    total = {"baixados": 0, "mantidos": 0, "pendentes": 0}
    volume = 0

    def processar(arquivos: list[Arquivo]) -> None:
        nonlocal volume
        for arquivo in arquivos:
            if atualizado(arquivo, raw_dir):
                total["mantidos"] += 1
                continue
            informar(f"{arquivo.destino} ({arquivo.tamanho / 1e6:.1f} MB)")
            volume += arquivo.tamanho
            if simular:
                total["pendentes"] += 1
            else:
                transferir(sessao, arquivo, raw_dir)
                total["baixados"] += 1

    if "aneel" in fontes:
        processar(interrupcoes(sessao, anos))
        processar([geodatabase(sessao, GEODATABASE_ATUAL)])
        if historico:
            processar(
                [geodatabase(sessao, v, "aneel/bdgd/historico") for v in GEODATABASES_ANTERIORES]
            )
    if "ibge" in fontes:
        processar(censo(sessao, raw_dir))
        try:
            municipios = municipios_necessarios(raw_dir)
        except FileNotFoundError as erro:
            if not simular:
                raise
            informar(f"CNEFE não listado: {erro}")
        else:
            processar(cnefe(sessao, municipios))
    return {**total, "megabytes": round(volume / 1e6, 1)}
