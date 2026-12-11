"""Camada silver: eventos de interrupção de uma distribuidora.

Lê a camada bronze, filtra uma distribuidora e acrescenta colunas derivadas
(identificadores, duração, consumidores-hora, hora de início e grupo de
causa). Não agrega nem escolhe alvo de modelagem: cada linha continua sendo
um registro de interrupção.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.dataset as ds
import pyarrow.parquet as pq

SEM_MOTIVO_EXPURGO = "NAO HOUVE EXPURGO"

COLUNAS_BRONZE = [
    "SigAgente",
    "CodMunicipioIBGE",
    "CodInterrupcao",
    "CodConjUnidadeConsumidora",
    "DscConjuntoUnidadeConsumidora",
    "DscAlimentador",
    "DscSubestacao",
    "CodAlimentador",
    "CodSubestacao",
    "DscMotivoExpurgo",
    "DatInicioInterrupcao",
    "DatFimInterrupcao",
    "DscFatoGeradorOrigem",
    "DscFatoGeradorTipo",
    "DscFatoGeradorCausa",
    "DscFatoGeradorDetalhe",
    "NumNivelTensao",
    "QtdConsumidoresAfetados",
    "QtdConsumidoresAtivos",
    "AnoArquivo",
]

CHAVE_REGISTRO = [
    "CodInterrupcao",
    "CodConjUnidadeConsumidora",
    "DscAlimentador",
    "DscSubestacao",
    "CodAlimentador",
    "DatInicioInterrupcao",
    "DatFimInterrupcao",
    "DscFatoGeradorDetalhe",
    "NumNivelTensao",
    "QtdConsumidoresAfetados",
]


def grupo_causa(
    origem: str | None, tipo: str | None, causa: str | None, detalhe: str | None
) -> str:
    """Agrupa os quatro níveis do fato gerador em categorias de análise."""
    if origem is None and tipo is None and causa is None:
        return "DESCONHECIDA"
    if tipo == "PROGRAMADA":
        return "PROGRAMADA"
    if origem == "EXTERNA":
        return "EXTERNA"
    if causa == "MEIO AMBIENTE":
        return {
            "ARVORE OU VEGETACAO": "VEGETACAO",
            "VENTO": "VENTO",
            "DESCARGA ATMOSFERICA": "DESCARGA_ATMOSFERICA",
        }.get(detalhe or "", "OUTRO_MEIO_AMBIENTE")
    if causa == "PROPRIAS DO SISTEMA":
        return {
            "FALHA DE MATERIAL OU EQUIPAMENTO": "EQUIPAMENTO",
            "SOBRECARGA": "SOBRECARGA",
        }.get(detalhe or "", "OUTRA_DO_SISTEMA")
    if causa == "TERCEIROS":
        return "TERCEIROS"
    if causa == "FALHA OPERACIONAL":
        return "FALHA_OPERACIONAL"
    return "NAO_CLASSIFICADA"


def _grupo_causa_coluna(tabela: pa.Table) -> pa.Array:
    colunas = [
        "DscFatoGeradorOrigem",
        "DscFatoGeradorTipo",
        "DscFatoGeradorCausa",
        "DscFatoGeradorDetalhe",
    ]
    combinacoes = tabela.select(colunas).group_by(colunas).aggregate([])
    chaves = combinacoes.to_pylist()
    rotulos = {tuple(c[k] for k in colunas): grupo_causa(*(c[k] for k in colunas)) for c in chaves}
    return pa.array(
        [rotulos[tuple(r[k] for k in colunas)] for r in tabela.select(colunas).to_pylist()],
        type=pa.string(),
    )


def _id_registro(tabela: pa.Table) -> pa.Array:
    """Identificador estável de 16 caracteres hexadecimais por registro."""
    texto = [
        pc.fill_null(pc.cast(tabela[c], pa.string()), "").to_pylist() for c in CHAVE_REGISTRO
    ]
    ids = [
        hashlib.blake2b("\x1f".join(partes).encode(), digest_size=8).hexdigest()
        for partes in zip(*texto)
    ]
    return pa.array(ids, type=pa.string())


def construir_eventos(bronze: pa.Table) -> pa.Table:
    """Acrescenta as colunas derivadas a uma tabela bronze de uma distribuidora."""
    inicio = bronze["DatInicioInterrupcao"]
    duracao_ms = pc.subtract(bronze["DatFimInterrupcao"], inicio).cast(pa.int64())
    duracao_min = pc.divide(duracao_ms.cast(pa.float64()), 60000.0)
    afetados = bronze["QtdConsumidoresAfetados"].cast(pa.float64())
    ocorrencia = pc.list_element(pc.split_pattern(bronze["CodInterrupcao"], pattern="-"), 0)
    expurgo = pc.if_else(
        pc.is_null(bronze["DscMotivoExpurgo"]),
        pa.scalar(None, pa.bool_()),
        pc.not_equal(bronze["DscMotivoExpurgo"], SEM_MOTIVO_EXPURGO),
    )
    derivadas = {
        "IdRegistro": _id_registro(bronze),
        "IdOcorrencia": ocorrencia,
        "GrupoCausa": _grupo_causa_coluna(bronze),
        "DuracaoMin": duracao_min,
        "ConsumidoresHora": pc.multiply(afetados, pc.divide(duracao_min, 60.0)),
        "HoraInicio": pc.floor_temporal(inicio, unit="hour"),
        "AnoInicio": pc.year(inicio).cast(pa.int16()),
        "ExpurgoInformado": expurgo,
    }
    resultado = bronze
    for nome, coluna in derivadas.items():
        resultado = resultado.append_column(nome, coluna)
    return resultado


def verificar_unicidade(eventos: pa.Table) -> None:
    unicos = len(pc.unique(eventos["IdRegistro"]))
    if unicos != eventos.num_rows:
        raise ValueError(
            f"IdRegistro não é único: {eventos.num_rows - unicos} colisões em {eventos.num_rows} linhas"
        )


def ler_bronze(bronze_dir: Path, agente: str) -> pa.Table:
    dataset = ds.dataset(bronze_dir, format="parquet", partitioning="hive")
    filtro = pc.field("SigAgente") == agente
    return dataset.to_table(columns=COLUNAS_BRONZE, filter=filtro)


def build_eventos(bronze_dir: Path, silver_dir: Path, agente: str) -> dict[str, int]:
    """Gera `silver_dir/eventos/AnoInicio=AAAA/` para a distribuidora informada."""
    bronze = ler_bronze(bronze_dir, agente)
    sem_inicio = pc.sum(pc.is_null(bronze["DatInicioInterrupcao"]).cast(pa.int64())).as_py() or 0
    bronze = bronze.filter(pc.is_valid(bronze["DatInicioInterrupcao"]))
    eventos = construir_eventos(bronze)
    verificar_unicidade(eventos)
    destino = silver_dir / "eventos"
    pq.write_to_dataset(
        eventos.sort_by([("HoraInicio", "ascending"), ("IdRegistro", "ascending")]),
        destino,
        partition_cols=["AnoInicio"],
        compression="zstd",
        existing_data_behavior="delete_matching",
    )
    return {
        "linhas": eventos.num_rows,
        "sem_inicio_descartadas": sem_inicio,
        "ocorrencias": len(pc.unique(eventos["IdOcorrencia"])),
    }
