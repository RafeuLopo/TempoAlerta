import pytest
import requests

from tempo_alerta import brutos


class Resposta:
    def __init__(self, conteudo=b"", corpo=None, tamanho=None):
        self.content = conteudo
        self.text = conteudo.decode("utf-8", errors="ignore")
        self.headers = {"Content-Length": str(len(conteudo) if tamanho is None else tamanho)}
        self._corpo = corpo

    def raise_for_status(self):
        pass

    def json(self):
        return self._corpo

    def iter_content(self, _):
        yield self.content

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class Sessao:
    """Responde a cada URL com a próxima resposta da sua fila; a última se repete."""

    def __init__(self, respostas):
        self.respostas = {url: list(fila) for url, fila in respostas.items()}
        self.gets = []

    def _proxima(self, url):
        fila = self.respostas[url]
        item = fila.pop(0) if len(fila) > 1 else fila[0]
        if isinstance(item, Exception):
            raise item
        return item

    def get(self, url, **_):
        self.gets.append(url)
        return self._proxima(url)

    def head(self, url, **_):
        return self._proxima(url)


def pacote_aneel():
    def recurso(formato, nome, url, tamanho):
        return {"format": formato, "name": nome, "url": url, "size": tamanho}

    base = "https://aneel/interrupcoes-energia-eletrica-"
    recursos = [
        recurso("ZIP", "2025", base + "2025.zip", 9),
        recurso("PARQUET", "2025", base + "2025.parquet", 3),
        recurso("PARQUET", "2026", base + "2026.parquet", 4),
        recurso("PDF", "Dicionário de dados (dados até dez/2025)", "https://aneel/dm.pdf", 5),
    ]
    return Resposta(corpo={"result": {"resources": recursos}})


def test_interrupcoes_seleciona_parquets_e_dicionarios():
    sessao = Sessao({brutos.ANEEL_PACOTE: [pacote_aneel()]})

    arquivos = brutos.interrupcoes(sessao, anos=[2026])

    assert [(a.destino, a.tamanho) for a in arquivos] == [
        ("aneel/interrupcoes/interrupcoes-energia-eletrica-2026.parquet", 4),
        ("aneel/dicionarios/dicionario_ate_2025.pdf", 5),
    ]


def test_interrupcoes_recusa_ano_inexistente():
    sessao = Sessao({brutos.ANEEL_PACOTE: [pacote_aneel()]})

    with pytest.raises(ValueError, match="2030"):
        brutos.interrupcoes(sessao, anos=[2030])


def test_consulta_tenta_de_novo_quando_a_conexao_falha():
    resposta = Resposta(b"ok")
    sessao = Sessao({"u": [requests.ConnectionError(), resposta]})
    esperas = []

    assert brutos._consultar(sessao.get, "u", dormir=esperas.append) is resposta
    assert esperas == [brutos.ESPERA_ERRO_S]


def test_geodatabase_usa_a_publicacao_mais_recente():
    versao = "Enel_SP_390_2025-12-31_V11"
    itens = [
        {"id": "antigo", "title": f"{versao}_20260101-0000"},
        {"id": "novo", "title": f"{versao}_20260827-0135"},
        {"id": "outro", "title": "Enel_SP_390_2024-12-31_V11_20270101-0000"},
    ]
    sessao = Sessao(
        {
            f"{brutos.ARCGIS}/search": [Resposta(corpo={"results": itens})],
            f"{brutos.ARCGIS}/content/items/novo/data": [Resposta(tamanho=10)],
        }
    )

    arquivo = brutos.geodatabase(sessao, versao)

    assert arquivo.destino == f"aneel/bdgd/{versao}.gdb.zip"
    assert arquivo.tamanho == 10


def test_transferir_tenta_de_novo_e_grava_so_o_arquivo_completo(tmp_path):
    arquivo = brutos.Arquivo("u", "a/b.bin", 4)
    sessao = Sessao({"u": [requests.ConnectionError(), Resposta(b"ab"), Resposta(b"abcd")]})

    brutos.transferir(sessao, arquivo, tmp_path, dormir=lambda _: None)

    assert (tmp_path / "a" / "b.bin").read_bytes() == b"abcd"
    assert list((tmp_path / "a").iterdir()) == [tmp_path / "a" / "b.bin"]


def test_transferir_preserva_o_arquivo_anterior_quando_falha(tmp_path):
    (tmp_path / "b.bin").write_bytes(b"velho")
    sessao = Sessao({"u": [Resposta(b"ab")]})

    with pytest.raises(requests.RequestException):
        brutos.transferir(sessao, brutos.Arquivo("u", "b.bin", 4), tmp_path, dormir=lambda _: None)

    assert (tmp_path / "b.bin").read_bytes() == b"velho"
    assert list(tmp_path.iterdir()) == [tmp_path / "b.bin"]


def test_baixar_pula_o_que_ja_tem_o_mesmo_tamanho(tmp_path, monkeypatch):
    arquivos = [brutos.Arquivo("u1", "x/1", 2), brutos.Arquivo("u2", "x/2", 3)]
    monkeypatch.setattr(brutos, "interrupcoes", lambda *_: arquivos)
    monkeypatch.setattr(brutos, "geodatabase", lambda *_: arquivos[0])
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "1").write_bytes(b"ok")
    sessao = Sessao({"u2": [Resposta(b"abc")]})

    simulado = brutos.baixar(tmp_path, ["aneel"], simular=True, sessao=sessao, informar=str)
    resumo = brutos.baixar(tmp_path, ["aneel"], sessao=sessao, informar=str)

    assert (simulado["pendentes"], simulado["baixados"]) == (1, 0)
    assert (resumo["baixados"], resumo["mantidos"]) == (1, 2)
    assert sessao.gets == ["u2"]
