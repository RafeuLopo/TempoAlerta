"""Camada bronze: interrupções da ANEEL com schema único e sem duplicatas.

Os arquivos anuais até 2025 têm 18 colunas e o de 2026 tem 26. Este módulo
converte ambos para o mesmo schema (`BRONZE_SCHEMA`), normaliza o texto,
remove linhas idênticas e grava um Parquet por ano do arquivo de origem.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

BRONZE_SCHEMA = pa.schema(
    [
        ("DatGeracaoConjuntoDados", pa.date32()),
        ("SigAgente", pa.string()),
        ("NomAgente", pa.string()),
        ("NumCNPJDistribuidora", pa.string()),
        ("CodMunicipioIBGE", pa.string()),
        ("CodInterrupcao", pa.string()),
        ("CodEvento", pa.string()),
        ("CodOcorrencia", pa.string()),
        ("CodConjUnidadeConsumidora", pa.string()),
        ("DscConjuntoUnidadeConsumidora", pa.string()),
        ("DscAlimentador", pa.string()),
        ("DscSubestacao", pa.string()),
        ("CodAlimentador", pa.string()),
        ("CodSubestacao", pa.string()),
        ("AnoCompetencia", pa.int16()),
        ("MesCompetencia", pa.int8()),
        ("DscLocalizacaoInterrupcao", pa.string()),
        ("DscMotivoExpurgo", pa.string()),
        ("DatInicioInterrupcao", pa.timestamp("ms")),
        ("DatFimInterrupcao", pa.timestamp("ms")),
        ("DscFatoGeradorOrigem", pa.string()),
        ("DscFatoGeradorTipo", pa.string()),
        ("DscFatoGeradorCausa", pa.string()),
        ("DscFatoGeradorDetalhe", pa.string()),
        ("NumNivelTensao", pa.int32()),
        ("QtdConsumidoresAfetados", pa.int64()),
        ("QtdConsumidoresAtivos", pa.int64()),
        ("DscTipoElementoInterrompido", pa.string()),
        ("AnoArquivo", pa.int16()),
    ]
)

SEM_DETALHAMENTO = "SEM DETALHAMENTO"
FORMATO_DATA_HORA = "%Y-%m-%d %H:%M:%S"
_ARQUIVO_ANO = re.compile(r"(\d{4})\.parquet$")


def fold_text(arr: pa.ChunkedArray | pa.Array) -> pa.Array:
    """Maiúsculas, sem acentos e sem espaços nas pontas; vazio vira nulo."""
    return _map_unique(arr, _fold_value, pa.string())


def _fold_value(value: str | None) -> str | None:
    if value is None:
        return None
    sem_acento = unicodedata.normalize("NFD", value).encode("ascii", "ignore").decode()
    texto = sem_acento.upper().strip()
    return texto or None


def _map_unique(arr, func, out_type: pa.DataType) -> pa.Array:
    """Aplica `func` apenas aos valores distintos e reconstrói a coluna."""
    arr = _combine(arr)
    unicos = pc.unique(arr)
    mapeados = pa.array([func(v) for v in unicos.to_pylist()], type=out_type)
    posicoes = pc.index_in(arr, value_set=unicos)
    return pc.take(mapeados, posicoes)


def _combine(arr) -> pa.Array:
    return arr.combine_chunks() if isinstance(arr, pa.ChunkedArray) else arr


_SEPARADOR_FATO_GERADOR = re.compile(r"\s*;\s*|\s+-\s+")


def _partes_fato_gerador(valor: str | None) -> list[str | None]:
    """Quatro níveis de um fato gerador, ou nulos se o formato não for reconhecido.

    Aceita `A;B;C;D` (arquivos mais recentes) e `A - B - C - D` (arquivos
    antigos). Valores com três partes têm o detalhe ausente.
    """
    if valor is None:
        return [None] * 4
    partes = _SEPARADOR_FATO_GERADOR.split(valor)
    if len(partes) == 3:
        partes.append("")
    if len(partes) != 4:
        return [None] * 4
    return [_fold_value(p) for p in partes]


def split_fato_gerador(arr: pa.ChunkedArray | pa.Array) -> list[pa.Array]:
    """Divide o fato gerador antigo nas quatro colunas do schema novo."""
    arr = _combine(arr)
    unicos = pc.unique(arr)
    partes_por_valor = [_partes_fato_gerador(v) for v in unicos.to_pylist()]
    posicoes = pc.index_in(arr, value_set=unicos)
    colunas = []
    for i in range(4):
        valores = pa.array([p[i] for p in partes_por_valor], type=pa.string())
        colunas.append(pc.take(valores, posicoes))
    return colunas


def _vazio_para_nulo(arr) -> pa.Array:
    arr = _combine(arr)
    return pc.if_else(pc.equal(pc.utf8_trim_whitespace(arr), ""), pa.scalar(None, arr.type), arr)


def _texto_para_inteiro(arr, tipo: pa.DataType) -> pa.Array:
    arr = _combine(arr)
    if not pa.types.is_string(arr.type):
        return arr.cast(tipo)
    return _vazio_para_nulo(arr).cast(tipo)


def _codigo(arr) -> pa.Array:
    """Código textual sem espaços; vazio vira nulo."""
    arr = _combine(arr)
    if not pa.types.is_string(arr.type):
        arr = arr.cast(pa.string())
    return _vazio_para_nulo(pc.utf8_trim_whitespace(arr))


def _data_hora(arr) -> pa.Array:
    arr = _combine(arr)
    if pa.types.is_timestamp(arr.type):
        return arr.cast(pa.timestamp("ms"))
    parsed = pc.strptime(_vazio_para_nulo(arr), format=FORMATO_DATA_HORA, unit="ms", error_is_null=True)
    return parsed


def _nulos(n: int, tipo: pa.DataType) -> pa.Array:
    return pa.nulls(n, type=tipo)


def is_schema_novo(tabela: pa.Table) -> bool:
    return "CodInterrupcao" in tabela.column_names


def harmonize(tabela: pa.Table, ano_arquivo: int) -> pa.Table:
    """Converte uma tabela de qualquer das duas versões para `BRONZE_SCHEMA`."""
    n = tabela.num_rows
    c = tabela.column
    if is_schema_novo(tabela):
        origem, tipo, causa, detalhe = (
            fold_text(c("DscFatoGeradorOrigem")),
            fold_text(c("DscFatoGeradorTipo")),
            fold_text(c("DscFatoGeradorCausa")),
            fold_text(c("DscFatoGeradorDetalhe")),
        )
        colunas = {
            "DatGeracaoConjuntoDados": _combine(c("DatGeracaoConjuntoDados")).cast(pa.date32()),
            "SigAgente": _codigo(c("SigAgente")),
            "NomAgente": fold_text(c("NomAgente")),
            "NumCNPJDistribuidora": _codigo(c("NumCNPJDistribuidora")),
            "CodMunicipioIBGE": _codigo(c("CodMunicipioIBGE")),
            "CodInterrupcao": _codigo(c("CodInterrupcao")),
            "CodEvento": _codigo(c("CodEvento")),
            "CodOcorrencia": _codigo(c("CodOcorrencia")),
            "CodConjUnidadeConsumidora": _codigo(c("CodConjUnidadeConsumidora")),
            "DscConjuntoUnidadeConsumidora": fold_text(c("DscConjuntoUnidadeConsumidora")),
            "DscAlimentador": _nulos(n, pa.string()),
            "DscSubestacao": _nulos(n, pa.string()),
            "CodAlimentador": _codigo(c("CodAlimentador")),
            "CodSubestacao": _codigo(c("CodSubestacao")),
            "AnoCompetencia": _texto_para_inteiro(c("AnoCompetencia"), pa.int16()),
            "MesCompetencia": _texto_para_inteiro(c("MesCompetencia"), pa.int8()),
            "DscLocalizacaoInterrupcao": fold_text(c("DscLocalizacaoInterrupcao")),
            "DscMotivoExpurgo": fold_text(c("DscMotivoExpurgo")),
            "DatInicioInterrupcao": _data_hora(c("DatInicioInterrupcao")),
            "DatFimInterrupcao": _data_hora(c("DatFimInterrupcao")),
            "DscFatoGeradorOrigem": origem,
            "DscFatoGeradorTipo": tipo,
            "DscFatoGeradorCausa": causa,
            "DscFatoGeradorDetalhe": detalhe,
            "NumNivelTensao": _texto_para_inteiro(c("NumNivelTensao"), pa.int32()),
            "QtdConsumidoresAfetados": _texto_para_inteiro(c("QtdConsumidoresAfetados"), pa.int64()),
            "QtdConsumidoresAtivos": _texto_para_inteiro(c("QtdConsumidoresAtivos"), pa.int64()),
            "DscTipoElementoInterrompido": fold_text(c("DscTipoElementoInterrompido")),
        }
    else:
        origem, tipo, causa, detalhe = split_fato_gerador(c("DscFatoGeradorInterrupcao"))
        cnpj = _combine(c("NumCPFCNPJ")).cast(pa.string())
        colunas = {
            "DatGeracaoConjuntoDados": _combine(c("DatGeracaoConjuntoDados")).cast(pa.date32()),
            "SigAgente": _codigo(c("SigAgente")),
            "NomAgente": fold_text(c("NomAgenteRegulado")),
            "NumCNPJDistribuidora": pc.utf8_lpad(cnpj, width=14, padding="0"),
            "CodMunicipioIBGE": _nulos(n, pa.string()),
            "CodInterrupcao": _codigo(c("NumOrdemInterrupcao")),
            "CodEvento": _nulos(n, pa.string()),
            "CodOcorrencia": _nulos(n, pa.string()),
            "CodConjUnidadeConsumidora": _codigo(c("IdeConjuntoUnidadeConsumidora")),
            "DscConjuntoUnidadeConsumidora": fold_text(c("DscConjuntoUnidadeConsumidora")),
            "DscAlimentador": fold_text(c("DscAlimentadorSubestacao")),
            "DscSubestacao": fold_text(c("DscSubestacaoDistribuicao")),
            "CodAlimentador": _nulos(n, pa.string()),
            "CodSubestacao": _nulos(n, pa.string()),
            "AnoCompetencia": _texto_para_inteiro(c("NumAno"), pa.int16()),
            "MesCompetencia": _nulos(n, pa.int8()),
            "DscLocalizacaoInterrupcao": _nulos(n, pa.string()),
            "DscMotivoExpurgo": _nulos(n, pa.string()),
            "DatInicioInterrupcao": _data_hora(c("DatInicioInterrupcao")),
            "DatFimInterrupcao": _data_hora(c("DatFimInterrupcao")),
            "DscFatoGeradorOrigem": origem,
            "DscFatoGeradorTipo": tipo,
            "DscFatoGeradorCausa": causa,
            "DscFatoGeradorDetalhe": detalhe,
            "NumNivelTensao": _combine(c("NumNivelTensao")).cast(pa.int32()),
            "QtdConsumidoresAfetados": _combine(c("NumUnidadeConsumidora")).cast(pa.int64()),
            "QtdConsumidoresAtivos": _combine(c("NumConsumidorConjunto")).cast(pa.int64()),
            "DscTipoElementoInterrompido": _nulos(n, pa.string()),
        }
    colunas["DscFatoGeradorDetalhe"] = pc.fill_null(colunas["DscFatoGeradorDetalhe"], SEM_DETALHAMENTO)
    colunas["AnoArquivo"] = pa.array([ano_arquivo] * n, type=pa.int16())
    arrays = [colunas[campo.name].cast(campo.type) for campo in BRONZE_SCHEMA]
    return pa.Table.from_arrays(arrays, schema=BRONZE_SCHEMA)


def deduplicate(tabela: pa.Table) -> pa.Table:
    """Remove linhas idênticas em todas as colunas e ordena o resultado.

    O agrupamento é feito por agente para limitar o uso de memória.
    """
    if tabela.num_rows == 0:
        return tabela
    agentes = pc.unique(pc.fill_null(tabela["SigAgente"], ""))
    sigla = pc.fill_null(tabela["SigAgente"], "")
    partes = []
    for agente in agentes:
        sub = tabela.filter(pc.equal(sigla, agente))
        unicas = sub.group_by(sub.column_names, use_threads=False).aggregate([])
        partes.append(unicas.select(tabela.column_names))
    resultado = pa.concat_tables(partes)
    return resultado.sort_by(
        [("SigAgente", "ascending"), ("DatInicioInterrupcao", "ascending"), ("CodInterrupcao", "ascending")]
    )


def ano_do_arquivo(caminho: Path) -> int:
    achado = _ARQUIVO_ANO.search(caminho.name)
    if not achado:
        raise ValueError(f"Nome de arquivo sem ano: {caminho.name}")
    return int(achado.group(1))


def build_year(origem: Path, destino: Path) -> dict[str, int]:
    """Gera `destino/ano_arquivo=AAAA/part-0.parquet` a partir de um Parquet da ANEEL."""
    ano = ano_do_arquivo(origem)
    bruta = pq.read_table(origem)
    harmonizada = harmonize(bruta, ano)
    del bruta
    limpa = deduplicate(harmonizada)
    pasta = destino / f"ano_arquivo={ano}"
    pasta.mkdir(parents=True, exist_ok=True)
    pq.write_table(limpa, pasta / "part-0.parquet", compression="zstd")
    return {
        "ano": ano,
        "linhas_entrada": harmonizada.num_rows,
        "linhas_saida": limpa.num_rows,
        "duplicadas_removidas": harmonizada.num_rows - limpa.num_rows,
        "inicio_nulo": pc.sum(pc.is_null(limpa["DatInicioInterrupcao"]).cast(pa.int64())).as_py(),
    }


def run(raw_dir: Path, bronze_dir: Path, anos: list[int] | None = None) -> list[dict[str, int]]:
    """Processa todos os arquivos anuais de `raw_dir` (ou apenas `anos`)."""
    arquivos = sorted(raw_dir.glob("interrupcoes-energia-eletrica-*.parquet"))
    resultados = []
    for arquivo in arquivos:
        if anos and ano_do_arquivo(arquivo) not in anos:
            continue
        resultados.append(build_year(arquivo, bronze_dir))
    return resultados
