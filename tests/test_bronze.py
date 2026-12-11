import datetime as dt

import pyarrow as pa
import pyarrow.parquet as pq

from tempo_alerta import bronze


def tabela_antiga(linhas: int = 2, **sobrescritas) -> pa.Table:
    base = {
        "DatGeracaoConjuntoDados": [dt.date(2026, 11, 12)] * linhas,
        "IdeConjuntoUnidadeConsumidora": [12922] * linhas,
        "DscConjuntoUnidadeConsumidora": ["ITAQUERA", "BUTANTÃ"][:linhas],
        "DscAlimentadorSubestacao": ["ITR 0108"] * linhas,
        "DscSubestacaoDistribuicao": ["ITAQUERA"] * linhas,
        "NumOrdemInterrupcao": ["13865053-1", "13865053-2"][:linhas],
        "DscTipoInterrupcao": ["Não Programada"] * linhas,
        "IdeMotivoInterrupcao": [0] * linhas,
        "DatInicioInterrupcao": [dt.datetime(2025, 1, 2, 8, 42, 53)] * linhas,
        "DatFimInterrupcao": [dt.datetime(2025, 1, 2, 14, 37, 27)] * linhas,
        "DscFatoGeradorInterrupcao": [
            "INTERNA;NAO PROGRAMADA;MEIO AMBIENTE;ARVORE OU VEGETACAO",
            "INTERNA;NAO PROGRAMADA;NAO CLASSIFICADA;",
        ][:linhas],
        "NumNivelTensao": [13800] * linhas,
        "NumUnidadeConsumidora": [3, 19432][:linhas],
        "NumConsumidorConjunto": [103142] * linhas,
        "NumAno": ["2025"] * linhas,
        "NomAgenteRegulado": ["ELETROPAULO METROPOLITANA ELETRICIDADE DE SAO PAULO S.A."] * linhas,
        "SigAgente": ["ELETROPAULO         "] * linhas,
        "NumCPFCNPJ": [61695227000193] * linhas,
    }
    base.update(sobrescritas)
    return pa.table(base)


def tabela_nova() -> pa.Table:
    return pa.table(
        {
            "DatGeracaoConjuntoDados": ["2026-11-12", "2026-11-12"],
            "NumCNPJDistribuidora": ["61695227000193"] * 2,
            "NomAgente": ["ELETROPAULO METROPOLITANA ELETRICIDADE DE SAO PAULO S.A."] * 2,
            "SigAgente": ["ELETROPAULO         "] * 2,
            "CodMunicipioIBGE": ["3550308", "3550308"],
            "CodInterrupcao": ["40934165-3", "40934165-4"],
            "CodEvento": ["NA", "NA"],
            "CodOcorrencia": ["M", "M"],
            "CodConjUnidadeConsumidora": ["12922", "12922"],
            "DscConjuntoUnidadeConsumidora": ["ITAQUERA", "ITAQUERA"],
            "CodAlimentador": ["ITR  0108", "ITR  0110"],
            "CodSubestacao": ["", ""],
            "AnoCompetencia": ["2026", "2026"],
            "MesCompetencia": ["1", "1"],
            "DscLocalizacaoInterrupcao": ["Área Urbana", "Área Urbana"],
            "DscMotivoExpurgo": ["Interrupção de origem externa ao sistema de distribuição", ""],
            "DatInicioInterrupcao": ["2026-01-01 18:09:00", ""],
            "DatFimInterrupcao": ["2026-01-01 18:19:17", "2026-01-01 18:30:00"],
            "DscFatoGeradorOrigem": ["Interna", "Interna"],
            "DscFatoGeradorTipo": ["Não Programada", "Não Programada"],
            "DscFatoGeradorCausa": ["Meio Ambiente", "Próprias do Sistema"],
            "DscFatoGeradorDetalhe": ["Árvore ou vegetação", "Falha de material ou equipamento"],
            "NumNivelTensao": ["88000", ""],
            "QtdConsumidoresAfetados": ["3807", "11"],
            "QtdConsumidoresAtivos": ["103142", "103142"],
            "DscTipoElementoInterrompido": ["Outro", "Ramal"],
        }
    )


def test_schema_antigo_e_novo_resultam_no_mesmo_schema():
    antigo = bronze.harmonize(tabela_antiga(), 2025)
    novo = bronze.harmonize(tabela_nova(), 2026)
    assert antigo.schema == bronze.BRONZE_SCHEMA
    assert novo.schema == bronze.BRONZE_SCHEMA


def test_fato_gerador_antigo_e_dividido_em_quatro_niveis():
    t = bronze.harmonize(tabela_antiga(), 2025).to_pylist()
    assert t[0]["DscFatoGeradorOrigem"] == "INTERNA"
    assert t[0]["DscFatoGeradorTipo"] == "NAO PROGRAMADA"
    assert t[0]["DscFatoGeradorCausa"] == "MEIO AMBIENTE"
    assert t[0]["DscFatoGeradorDetalhe"] == "ARVORE OU VEGETACAO"
    assert t[1]["DscFatoGeradorCausa"] == "NAO CLASSIFICADA"
    assert t[1]["DscFatoGeradorDetalhe"] == bronze.SEM_DETALHAMENTO


def test_texto_do_schema_novo_usa_o_mesmo_vocabulario_do_antigo():
    t = bronze.harmonize(tabela_nova(), 2026).to_pylist()
    assert t[0]["DscFatoGeradorTipo"] == "NAO PROGRAMADA"
    assert t[0]["DscFatoGeradorDetalhe"] == "ARVORE OU VEGETACAO"
    assert t[1]["DscFatoGeradorCausa"] == "PROPRIAS DO SISTEMA"


def test_colunas_de_consumidores_do_schema_antigo():
    t = bronze.harmonize(tabela_antiga(), 2025).to_pylist()
    assert t[1]["QtdConsumidoresAfetados"] == 19432
    assert t[0]["QtdConsumidoresAtivos"] == 103142


def test_cnpj_e_sigla_normalizados():
    t = bronze.harmonize(tabela_antiga(NumCPFCNPJ=[1234567000190, 61695227000193]), 2025).to_pylist()
    assert t[0]["NumCNPJDistribuidora"] == "01234567000190"
    assert t[0]["SigAgente"] == "ELETROPAULO"


def test_datas_vazias_e_codigos_vazios_viram_nulo():
    t = bronze.harmonize(tabela_nova(), 2026).to_pylist()
    assert t[0]["DatInicioInterrupcao"] == dt.datetime(2026, 1, 1, 18, 9, 0)
    assert t[1]["DatInicioInterrupcao"] is None
    assert t[0]["CodSubestacao"] is None
    assert t[1]["NumNivelTensao"] is None
    assert t[1]["DscMotivoExpurgo"] is None


def test_colunas_inexistentes_no_schema_antigo_ficam_nulas():
    t = bronze.harmonize(tabela_antiga(), 2025).to_pylist()
    assert t[0]["CodMunicipioIBGE"] is None
    assert t[0]["DscMotivoExpurgo"] is None


def test_deduplicacao_remove_linhas_identicas():
    original = bronze.harmonize(tabela_antiga(), 2025)
    duplicada = pa.concat_tables([original, original])
    resultado = bronze.deduplicate(duplicada)
    assert resultado.num_rows == original.num_rows


def test_deduplicacao_preserva_linhas_diferentes():
    a = bronze.harmonize(tabela_antiga(), 2025)
    b = bronze.harmonize(tabela_antiga(NumUnidadeConsumidora=[4, 5]), 2025)
    assert bronze.deduplicate(pa.concat_tables([a, b])).num_rows == 4


def test_build_year_grava_particao_e_conta_duplicatas(tmp_path):
    origem = tmp_path / "interrupcoes-energia-eletrica-2025.parquet"
    antigo = tabela_antiga()
    pq.write_table(pa.concat_tables([antigo, antigo]), origem)
    destino = tmp_path / "bronze"
    resumo = bronze.build_year(origem, destino)
    assert resumo["linhas_entrada"] == 4
    assert resumo["linhas_saida"] == 2
    assert resumo["duplicadas_removidas"] == 2
    lida = pq.read_table(destino / "ano_arquivo=2025" / "part-0.parquet")
    assert lida.schema.remove_metadata() == bronze.BRONZE_SCHEMA
    assert set(lida["AnoArquivo"].to_pylist()) == {2025}


def test_ano_de_competencia_inteiro_no_schema_antigo():
    t = bronze.harmonize(tabela_antiga(NumAno=[2025, 2025]), 2025).to_pylist()
    assert t[0]["AnoCompetencia"] == 2025


def test_ano_do_arquivo_vem_do_nome():
    from pathlib import Path

    assert bronze.ano_do_arquivo(Path("interrupcoes-energia-eletrica-2019.parquet")) == 2019


def test_fato_gerador_com_separador_hifen():
    tabela = tabela_antiga(
        DscFatoGeradorInterrupcao=[
            "Interna - Nao Programada - Meio ambiente - Arvore ou Vegetacao",
            "Interna - Nao Programada - Nao classificada",
        ]
    )
    t = bronze.harmonize(tabela, 2018).to_pylist()
    assert t[0]["DscFatoGeradorCausa"] == "MEIO AMBIENTE"
    assert t[0]["DscFatoGeradorDetalhe"] == "ARVORE OU VEGETACAO"
    assert t[1]["DscFatoGeradorCausa"] == "NAO CLASSIFICADA"
    assert t[1]["DscFatoGeradorDetalhe"] == bronze.SEM_DETALHAMENTO


def test_fato_gerador_nao_reconhecido_gera_nulos():
    tabela = tabela_antiga(DscFatoGeradorInterrupcao=["texto livre", None])
    t = bronze.harmonize(tabela, 2018).to_pylist()
    assert t[0]["DscFatoGeradorOrigem"] is None
    assert t[1]["DscFatoGeradorOrigem"] is None
