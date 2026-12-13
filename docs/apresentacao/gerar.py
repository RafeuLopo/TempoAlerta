"""Gera a apresentação em PDF e as imagens usadas no README.

Os gráficos são calculados a partir de `data/gold`. As telas do site são capturadas da API em
execução quando se usa `--telas`; sem a opção, valem as imagens já gravadas em `docs/imagens`.

Requer os grupos `apresentacao` e `consulta`, o Google Chrome, `npm --prefix web install` (fonte
Inter) e, para `--telas`, o site compilado e `python -m tempo_alerta api` rodando.

    python docs/apresentacao/gerar.py [--telas]

Saídas: `docs/TempoAlerta.pdf` e `docs/imagens/*.png`.
"""

from __future__ import annotations

import argparse
import base64
import re
from pathlib import Path

import duckdb
import numpy as np

RAIZ = Path(__file__).resolve().parents[2]
GOLD = RAIZ / "data" / "gold"
IMAGENS = RAIZ / "docs" / "imagens"
PDF = RAIZ / "docs" / "TempoAlerta.pdf"
LOGO = RAIZ / "web" / "src" / "imagens" / "logo.png"
FONTE = RAIZ / "web" / "node_modules" / "@fontsource-variable" / "inter" / "files" / "inter-latin-wght-normal.woff2"
SITE = "http://127.0.0.1:8000"

MARINHO, AZUL, AMARELO, CINZA = "#071a57", "#103fd5", "#f9db6d", "#e4e5ef"
MODELO, RAJADA, ACASO = "#2566c4", "#d55e1c", "#8a93a3"
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


# ---------------------------------------------------------------------------- dados

def _ler(sql: str) -> list[tuple]:
    return duckdb.sql(sql.replace("GOLD", GOLD.as_posix())).fetchall()


def dados() -> dict:
    metricas = {
        (n, a): (m, r, f, k)
        for n, a, m, r, f, k in _ler(
            "SELECT nivel, ano_teste, acerto_modelo, acerto_rajada, frequencia_dias_ruins, dias_ruins "
            "FROM 'GOLD/serving/metricas.parquet'"
        )
    }
    faltas_dia = _ler(
        "SELECT year(dia), avg(n) FROM (SELECT Hora::DATE dia, sum(ocorrencias) n "
        "FROM 'GOLD/ml/rotulos/*.parquet' GROUP BY 1) GROUP BY 1 ORDER BY 1"
    )
    por_rajada = _ler(
        "SELECT least(greatest(floor(f.rajada / 10)::INT, 1), 7) faixa, 100 * avg((r.ocorrencias > 0)::INT) "
        "FROM 'GOLD/ml/features/*.parquet' f JOIN 'GOLD/ml/rotulos/*.parquet' r USING (CodConjunto, Hora) "
        "GROUP BY 1 ORDER BY 1"
    )
    causas = _ler(
        "SELECT c.GrupoCausa, count(*) / sum(count(*)) OVER () registros, "
        "sum(f.ConsumidoresHora) / sum(sum(f.ConsumidoresHora)) OVER () impacto "
        "FROM 'GOLD/analytics/fato_interrupcao/**/*.parquet' f "
        "JOIN 'GOLD/analytics/dim_causa/**/*.parquet' c USING (IdCausa) "
        "WHERE c.GrupoCausa <> 'PROGRAMADA' AND f.HoraInicio >= '2020-01-01' "
        "GROUP BY 1 ORDER BY impacto DESC"
    )

    # Nas zonas, a cada ano há tantos alertas quantos dias ruins, pela razão previsto/habitual.
    linhas = _ler(
        "SELECT Regiao, Data::DATE, Previsto / Normal, (Observado >= 1.5 * Normal AND Observado >= 5) "
        "FROM 'GOLD/serving/previsoes.parquet' WHERE Divisao = 'zonas' AND Normal > 0 "
        "AND year(Data) BETWEEN 2023 AND 2026 ORDER BY Data, Regiao"
    )
    datas = np.array([np.datetime64(l[1], "D") for l in linhas])
    razao = np.array([l[2] for l in linhas])
    ruim = np.array([l[3] for l in linhas])
    anos = datas.astype("datetime64[Y]").astype(int) + 1970
    alerta = np.zeros(len(linhas), bool)
    for a in np.unique(anos):
        no_ano = np.flatnonzero(anos == a)
        alerta[no_ano[np.argsort(razao[no_ano], kind="stable")[-ruim[no_ano].sum():]]] = True
    mes = datas.astype("datetime64[M]").astype(int) % 12
    _, dia = np.unique(datas, return_inverse=True)
    ruins_no_dia = np.bincount(dia, weights=ruim)[dia]

    def detectados(mascara) -> float:
        return float(alerta[mascara & ruim].mean())

    return {
        "metricas": metricas,
        "faltas_dia": faltas_dia,
        "por_rajada": [v for _, v in por_rajada],
        "causas": causas,
        "por_mes": [detectados(mes == m) for m in range(12)],
        "por_alcance": [
            ("Uma região", detectados(ruins_no_dia == 1)),
            ("2 ou 3", detectados((ruins_no_dia >= 2) & (ruins_no_dia <= 3))),
            ("4 a 6", detectados((ruins_no_dia >= 4) & (ruins_no_dia <= 6))),
            ("7 ou mais", detectados(ruins_no_dia >= 7)),
        ],
        "avisos": _ler(
            "SELECT count(*) FILTER (Aviso = 'alerta'), "
            "count(*) FILTER (Aviso = 'alerta' AND ruim), count(*) FILTER (ruim) FROM ("
            "SELECT Aviso, (Observado >= 1.5 * Normal AND Observado >= 5) ruim "
            "FROM 'GOLD/serving/previsoes.parquet' WHERE Divisao = 'zonas' AND Chance IS NOT NULL "
            "AND NOT isnan(Chance))"
        )[0],
    }


# ---------------------------------------------------------------------------- gráficos

def num(v: float, casas: int = 0) -> str:
    return f"{v:,.{casas}f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def pct(v: float) -> str:
    return f"{100 * v:.0f}%"


def barras(rotulos, series, largura=640, altura=300, formato=pct, teto=None) -> str:
    """Barras verticais; `series` é uma lista de (nome, cor, valores), com legenda se houver duas ou mais."""
    topo, base = (40 if len(series) > 1 else 22), 26
    teto = teto or max(max(v) for _, _, v in series)
    grupo = largura / len(rotulos)
    vao = 2
    larg = min((grupo * 0.74 - vao * (len(series) - 1)) / len(series), 54)
    chao = altura - base
    s = [f'<svg viewBox="0 0 {largura} {altura}" width="{largura}" height="{altura}" class="grafico">']
    if len(series) > 1:
        x = 0
        for nome, cor, _ in series:
            s.append(f'<rect x="{x}" y="4" width="11" height="11" rx="2" fill="{cor}"/>'
                     f'<text x="{x + 16}" y="14" class="eixo">{nome}</text>')
            x += 34 + 7.2 * len(nome)
    for i, rotulo in enumerate(rotulos):
        inicio = i * grupo + (grupo - len(series) * larg - vao * (len(series) - 1)) / 2
        for j, (nome, cor, valores) in enumerate(series):
            h = (chao - topo) * valores[i] / teto
            x, y, r = inicio + j * (larg + vao), chao - h, min(4, h)
            s.append(f'<path d="M{x},{chao} V{y + r} Q{x},{y} {x + r},{y} H{x + larg - r} '
                     f'Q{x + larg},{y} {x + larg},{y + r} V{chao} Z" fill="{cor}"><title>{nome} {rotulo}</title></path>'
                     f'<text x="{x + larg / 2}" y="{y - 5}" class="valor">{formato(valores[i])}</text>')
        s.append(f'<text x="{i * grupo + grupo / 2}" y="{altura - 8}" class="eixo" text-anchor="middle">{rotulo}</text>')
    s.append(f'<line x1="0" x2="{largura}" y1="{chao}" y2="{chao}" stroke="#c5cbd6"/></svg>')
    return "".join(s)


def grafico_resultados(d, largura=640, altura=380) -> str:
    anos = (2023, 2024, 2025, 2026)
    m = [d["metricas"]["zonas", a] for a in anos]
    return barras(
        ["2023", "2024", "2025", "2026 (jan. a set.)"],
        [("Modelo", MODELO, [x[0] for x in m]), ("Só a rajada", RAJADA, [x[1] for x in m]),
         ("Ao acaso", ACASO, [x[2] for x in m])],
        largura, altura,
    )


def graficos(d) -> dict[str, str]:
    nomes_causa = {"VENTO": "Vento", "VEGETACAO": "Vegetação", "EQUIPAMENTO": "Equipamento",
                   "TERCEIROS": "Terceiros", "SOBRECARGA": "Sobrecarga"}
    causas = [(nomes_causa[g], n, i) for g, n, i in d["causas"] if g in nomes_causa]
    return {
        "resultados": grafico_resultados(d),
        "faltas": barras([str(a) if a < 2026 else "2026*" for a, _ in d["faltas_dia"]],
                         [("Faltas por dia", MARINHO, [v for _, v in d["faltas_dia"]])],
                         540, 370, formato=num),
        "rajada": barras(["< 20", "20–30", "30–40", "40–50", "50–60", "60–70", "70 +"],
                         [("Horas com interrupção, km/h", AZUL, [v / 100 for v in d["por_rajada"]])], 540, 370),
        "causas": barras([c[0] for c in causas],
                         [("Parte dos registros", ACASO, [c[1] for c in causas]),
                          ("Parte dos consumidores-hora", MARINHO, [c[2] for c in causas])], 640, 360),
        "meses": barras(MESES, [("Detectados", MODELO, d["por_mes"])], 640, 330, teto=1),
        "alcance": barras([r for r, _ in d["por_alcance"]],
                          [("Detectados", MODELO, [v for _, v in d["por_alcance"]])], 460, 330, teto=1),
    }


# ---------------------------------------------------------------------------- páginas

def embutir(caminho: Path, tipo: str) -> str:
    return f"data:{tipo};base64,{base64.b64encode(caminho.read_bytes()).decode()}"


def imagem(nome: str, classe: str = "tela") -> str:
    return f'<img class="{classe}" src="{embutir(IMAGENS / f"{nome}.png", "image/png")}" alt="">'


def estilo() -> str:
    return f"""
@font-face {{ font-family: Inter; src: url({embutir(FONTE, "font/woff2")}) format("woff2"); font-weight: 100 900; }}
@page {{ size: 1280px 720px; margin: 0; }}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{ font: 17px/1.55 Inter, sans-serif; color: #17202b; -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
.pagina {{ width: 1280px; height: 720px; position: relative; overflow: hidden; background: #fff; padding: 52px 64px 48px; page-break-after: always; }}
.pagina::before {{ content: ""; position: absolute; left: 0; top: 52px; width: 10px; height: 62px; background: {AZUL}; }}
h1 {{ font-size: 38px; line-height: 1.15; color: {MARINHO}; letter-spacing: -0.02em; }}
h2 {{ font-size: 19px; color: {MARINHO}; margin-bottom: 6px; }}
.chamada {{ color: #5b6573; font-size: 19px; margin: 8px 0 26px; max-width: 900px; }}
.numero-pagina {{ position: absolute; right: 64px; bottom: 22px; font-size: 12px; color: #8a93a3; }}
.marca {{ position: absolute; left: 64px; bottom: 22px; font-size: 12px; color: #8a93a3; }}
.marca b {{ color: {MARINHO}; }}
.colunas {{ display: flex; gap: 36px; align-items: flex-start; }}
.colunas > * {{ flex: 1; min-width: 0; }}
.cartoes {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; }}
.cartao {{ background: #f3f5f8; border-top: 4px solid {MARINHO}; border-radius: 6px; padding: 22px 24px; }}
.cartao .grande {{ font-size: 54px; font-weight: 750; color: {MARINHO}; line-height: 1.1; }}
.cartao.destaque {{ background: {MARINHO}; color: #fff; border-top-color: {AMARELO}; }}
.cartao.destaque .grande, .cartao.destaque h2 {{ color: #fff; }}
.nota {{ border-left: 4px solid {AMARELO}; background: #fdf8e4; padding: 12px 18px; border-radius: 0 6px 6px 0; }}
ul {{ padding-left: 18px; }} li {{ margin-bottom: 9px; }} li::marker {{ color: {AZUL}; }}
table {{ width: 100%; border-collapse: collapse; font-size: 16px; }}
th {{ text-align: left; font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; color: #5b6573; border-bottom: 2px solid {MARINHO}; padding: 7px 10px; }}
td {{ padding: 10px 10px; border-bottom: 1px solid #dde2e9; vertical-align: top; }}
td.n, th.n {{ text-align: right; font-variant-numeric: tabular-nums; }}
code, pre {{ font: 13px/1.7 Consolas, monospace; }}
pre {{ background: {MARINHO}; color: #dbe4ff; padding: 18px 22px; border-radius: 8px; }}
.tela {{ width: 100%; border: 1px solid #dde2e9; border-radius: 8px; box-shadow: 0 10px 30px rgba(7, 26, 87, 0.12); display: block; }}
.legenda-tela {{ margin-top: 14px; font-size: 15px; color: #5b6573; }}
.grafico {{ display: block; width: 100%; height: auto; overflow: visible; }}
.grafico .eixo {{ font: 12px Inter, sans-serif; fill: #5b6573; }}
.grafico .valor {{ font: 600 12px Inter, sans-serif; fill: #17202b; text-anchor: middle; }}
.fluxo {{ display: flex; align-items: stretch; gap: 8px; }}
.fluxo div {{ flex: 1; background: #f3f5f8; border-radius: 8px; padding: 22px 18px; border-top: 4px solid {AZUL}; }}
.fluxo span {{ align-self: center; color: {AZUL}; font-size: 22px; }}
.fluxo small {{ display: block; color: #5b6573; font-size: 15px; line-height: 1.5; }}
.escura {{ background: {MARINHO}; color: #fff; }}
.escura::before {{ display: none; }}
.escura h1 {{ color: #fff; font-size: 58px; }}
.bola {{ position: absolute; border-radius: 50%; }}
.faixa {{ position: absolute; border-radius: 40px; background: {AZUL}; }}
"""


def decoracao() -> str:
    bolas = [(1130, 70, 46, AZUL), (1205, 160, 18, AMARELO), (1040, 40, 16, "#3d6aff"), (980, 610, 30, AZUL),
             (1180, 560, 90, "#3d6aff"), (1090, 500, 14, AMARELO), (700, 660, 12, AMARELO), (860, 90, 9, "#fff")]
    s = "".join(f'<i class="bola" style="left:{x}px;top:{y}px;width:{t}px;height:{t}px;background:{c}"></i>'
                for x, y, t, c in bolas)
    return s + ('<i class="faixa" style="left:-30px;top:430px;width:60px;height:230px"></i>'
                '<i class="faixa" style="left:1250px;top:250px;width:60px;height:200px"></i>')


def capa() -> str:
    return f"""<section class="pagina escura">{decoracao()}
<div style="position:absolute;left:96px;top:150px;width:860px">
  <img src="{embutir(LOGO, "image/png")}" style="width:250px" alt="Tempo &amp; Alerta">
  <h1 style="margin-top:46px">Onde vai faltar luz quando o tempo virar?</h1>
  <p style="font-size:20px;color:#c9d3f5;margin-top:20px;max-width:700px">Previsão, por região, dos dias com muitas interrupções
  de energia na área da Enel SP, a partir da previsão do tempo e de dados públicos.</p>
  <p style="margin-top:56px;color:{AMARELO};font-weight:650">Versão 2 · 2026</p>
</div></section>"""


def pagina(titulo: str, chamada: str, corpo: str) -> str:
    return f'<section class="pagina"><h1>{titulo}</h1><p class="chamada">{chamada}</p>{corpo}</section>'


def tabela(cabecalho, linhas, numericas=()) -> str:
    def celula(tag, i, v):
        return f'<{tag}{" class=n" if i in numericas else ""}>{v}</{tag}>'

    return ("<table><tr>" + "".join(celula("th", i, v) for i, v in enumerate(cabecalho)) + "</tr>"
            + "".join("<tr>" + "".join(celula("td", i, v) for i, v in enumerate(l)) + "</tr>" for l in linhas)
            + "</table>")


def paginas(d) -> list[str]:
    g = graficos(d)
    m = d["metricas"]
    acerto, rajada, acaso, _ = m["zonas", 2026]
    alertas, confirmados, dias_ruins = d["avisos"]
    divisoes = [("zonas", "Zonas e sub-regiões"), ("sub_regioes", "Sub-regiões"), ("municipios", "Municípios"),
                ("distritos", "Distritos"), ("conjuntos", "Conjuntos")]
    por_divisao = tabela(["Divisão", "2023", "2024", "2025", "2026"],
                         [[nome] + [pct(m[n, a][0]) for a in (2023, 2024, 2025, 2026)] for n, nome in divisoes],
                         (1, 2, 3, 4))
    return [
        capa(),
        pagina("O projeto em uma página", "Um modelo indica com antecedência onde o dia tende a ter muito mais faltas de energia que o habitual.",
               f"""<div class="cartoes">
<div class="cartao destaque"><p class="grande">{pct(acerto)}</p><h2>dos alertas do modelo se confirmam</h2>Zonas e sub-regiões, janeiro a setembro de 2026.</div>
<div class="cartao"><p class="grande">{pct(rajada)}</p><h2>olhando só a rajada de vento</h2>A regra simples mais forte.</div>
<div class="cartao"><p class="grande">{pct(acaso)}</p><h2>escolhendo os dias ao acaso</h2>É a frequência dos dias ruins.</div></div>
<div class="colunas" style="margin-top:28px">
<div><h2>O que entrega</h2><ul><li>Chance de dia ruim por região</li><li>Mapa do dia, boletim e cenário hipotético</li><li>Previsão de hoje e dos próximos 3 dias</li></ul></div>
<div><h2>Para quem</h2><ul><li>Concessionárias e manutenção</li><li>Órgãos públicos e seguradoras</li><li>Consumidores</li></ul></div>
<div><h2>Área</h2><ul><li>Concessão da Enel SP</li><li>24 municípios e 143 conjuntos de unidades consumidoras</li></ul></div></div>
<p class="nota" style="margin-top:14px">Projeto demonstrativo com dados públicos. Não é uma ferramenta operacional.</p>"""),
        pagina("Para quem serve", "O mesmo aviso e o mesmo histórico por região respondem a perguntas diferentes.",
               tabela(["Público", "O que o projeto oferece", "Uso possível"], [
                   ["<b>Concessionárias de energia</b>", "Chance de dia ruim por região, até 3 dias antes", "Escalar e posicionar equipes"],
                   ["<b>Empresas de manutenção</b>", "Regiões com aviso e histórico por causa", "Organizar plantões e priorizar onde atuar"],
                   ["<b>Órgãos municipais</b>", "Avisos por distrito e faltas por vegetação e vento", "Preparar a Defesa Civil e planejar podas"],
                   ["<b>Agências de energia</b>", "Histórico de interrupções por região, causa e duração", "Acompanhar a continuidade do fornecimento"],
                   ["<b>Seguradoras</b>", "Dias ruins por região ao longo dos anos", "Estudar a exposição e preparar o atendimento"],
                   ["<b>Consumidores</b>, inclusive hospitais, escolas e indústrias", "Mapa e boletim do dia", "Se preparar para uma possível falta de energia"],
               ]) + '<p class="nota" style="margin-top:24px">São usos possíveis, ainda não validados com esses públicos. O modelo indica regiões e dias, e não qual equipamento precisa de manutenção. O uso comercial exigiria outra licença de dados do tempo.</p>'),
        pagina("O vento e a chuva derrubam a rede", "Quanto mais forte a rajada prevista, mais frequente é a interrupção.",
               f"""<div class="colunas"><div><h2>Horas com interrupção por faixa de rajada prevista (km/h)</h2>{g["rajada"]}
<p class="legenda-tela">Cada conjunto e hora de 2020 a setembro de 2026.</p></div>
<div><h2>Média de faltas por dia na área</h2>{g["faltas"]}
<p class="legenda-tela">* Janeiro a setembro. Como o volume cresce, cada ano é comparado com o anterior.</p></div></div>"""),
        pagina("Nem toda causa pesa igual", "Vento e vegetação são uma parte pequena dos registros e a maior parte do tempo que os consumidores ficam sem luz.",
               f"""<div class="colunas"><div style="flex:2">{g["causas"]}</div>
<div><p class="nota"><b>Consumidores-hora</b> é o número de consumidores afetados vezes a duração da interrupção.</p>
<p style="margin-top:18px">Interrupções programadas ficam de fora. Período: 2020 a setembro de 2026.</p></div></div>"""),
        pagina("Da versão 1 à versão 2", "O projeto nasceu em 2024 no Enterprise Challenge da FIAP com a Minsait e foi reconstruído do zero.",
               tabela(["Aspecto", "Versão 1 (2024)", "Versão 2 (2026)"], [
                   ["Período de treino", "2023 a meados de 2024", "2020 em diante"],
                   ["Área", "Três distritos", "24 municípios, 143 conjuntos"],
                   ["Clima", "Medições de três estações", "Previsões ECMWF e GFS em toda a área"],
                   ["Modelo", "RandomForest, faixas de interrupções", "LightGBM, faltas por dia e região"],
                   ["Avaliação", "Dias sorteados", "Cada ano previsto só com os anteriores"],
                   ["Interface", "Streamlit, PowerBI e Flask", "React e FastAPI"],
                   ["Armazenamento", "Azure Blob Storage", "Parquet locais e DuckDB"],
               ]) + '<p class="nota" style="margin-top:24px">O acerto de cerca de 70% da versão 1 não se compara com os números atuais: o alvo era outro, e o sorteio dos dias deixava o modelo treinar com datas posteriores às que previa.</p>'),
        pagina("Só dados públicos", "Quatro fontes, todas obtidas pelo próprio pipeline ou por download direto.",
               tabela(["Fonte", "O que fornece", "Licença ou condição"], [
                   ["ANEEL, Interrupções de energia elétrica (2017 a 2026)", "Registros de interrupção de todas as distribuidoras", "ODbL"],
                   ["ANEEL, geodatabase da Enel SP", "Polígonos dos conjuntos de unidades consumidoras", "Dados abertos"],
                   ["IBGE, CNEFE 2022 e Censo 2022", "Endereços, setores censitários e população", "Dados abertos"],
                   ["Open-Meteo, ECMWF IFS 9 km e GFS", "Clima histórico e previsão do tempo", "CC BY 4.0; grátis só para uso não comercial"],
               ]) + """<div class="cartoes" style="margin-top:30px">
<div class="cartao"><p class="grande">8,5 mi</p>endereços do CNEFE na área, ligados aos conjuntos</div>
<div class="cartao"><p class="grande">59 mil</p>horas de clima por conjunto, de 2020 a setembro de 2026</div>
<div class="cartao"><p class="grande">2,7 mi</p>ocorrências na área, de 2018 a setembro de 2026</div></div>"""),
        pagina("Da fonte ao mapa", "Cada camada tem uma função, e tudo roda localmente.",
               """<div class="fluxo">
<div><h2>raw</h2><small>Arquivos como baixados, com cobertura nacional</small></div><span>→</span>
<div><h2>bronze</h2><small>Esquema único e tipos corretos</small></div><span>→</span>
<div><h2>silver</h2><small>Recorte da distribuidora: interrupções, conjuntos, clima, endereços e calendário</small></div><span>→</span>
<div><h2>gold</h2><small>Análise em esquema estrela, entradas e rótulos do modelo, arquivos do site</small></div><span>→</span>
<div><h2>API e site</h2><small>FastAPI e React: mapa, boletim, cenário e dashboard</small></div></div>
<div class="colunas" style="margin-top:40px">
<div><h2>Ferramentas</h2><ul><li>Python, pyarrow, DuckDB e NumPy</li><li>LightGBM</li><li>FastAPI, React e Vite</li></ul></div>
<div><h2>Espaço</h2><ul><li>Hexágonos H3 ligam endereços, população e conjuntos</li><li>Divisões que cortam conjuntos usam a parcela de endereços</li></ul></div>
<div><h2>Operação</h2><ul><li>Comando único de previsão</li><li>Execução agendada opcional a cada 24 horas</li></ul></div></div>"""),
        pagina("Como o modelo decide", "Um LightGBM prevê as faltas de cada distrito; as divisões maiores são a soma dos distritos.",
               """<div class="fluxo">
<div><h2>Entradas</h2><small>Clima previsto para o dia (ECMWF e GFS) e para a véspera · chuva em 7 e 30 dias · calendário · faltas até a antevéspera</small></div><span>→</span>
<div><h2>Previsão</h2><small>Número de faltas do dia em cada distrito, como desvio da média dos 365 dias anteriores</small></div><span>→</span>
<div><h2>Chance</h2><small>Regressão logística ajustada nas previsões do ano anterior</small></div><span>→</span>
<div><h2>Aviso</h2><small>Atenção a partir de 25% e alerta a partir de 50%</small></div></div>
<div class="colunas" style="margin-top:36px">
<div class="nota"><h2>O que é um dia ruim</h2>A região tem ao menos <b>1,5 vez</b> a sua média diária do ano anterior e ao menos <b>5 faltas</b>. Cada região é comparada com ela mesma.</div>
<div class="nota"><h2>Como se mede o acerto</h2>Cada ano é previsto por um modelo treinado só com os anteriores. Conta-se a fração dos alertas confirmados quando há tantos alertas quantos dias ruins.</div></div>"""),
        pagina("Resultados", "Em cada um dos quatro anos avaliados, o modelo confirma ao menos três vezes mais alertas que o acaso.",
               f"""<div class="colunas"><div style="flex:1.25"><h2>Alertas confirmados em zonas e sub-regiões</h2>{g["resultados"]}</div>
<div><h2>Por divisão</h2>{por_divisao}<p class="legenda-tela">2026 vai de janeiro a setembro. Um ano isolado tem margem de 9 a 14 pontos para cada lado (2023 a 2025).</p></div></div>"""),
        pagina("Antecedência e dados recentes", "O acerto cai pouco com até três dias de antecedência e depende de conhecer as faltas recentes.",
               """<div class="colunas"><div><h2>Com o clima previsto de 1 a 3 dias antes (2026)</h2>""" + tabela(
                   ["Divisão", "1 dia", "2 dias", "3 dias"],
                   [["Zonas e sub-regiões", "42%", "40%", "38%"], ["Sub-regiões", "43%", "32%", "30%"],
                    ["Municípios", "37%", "35%", "34%"], ["Distritos", "38%", "37%", "36%"]], (1, 2, 3))
               + """</div><div><h2>Conforme as faltas conhecidas (zonas)</h2>""" + tabela(
                   ["Faltas recentes", "2023", "2024", "2025", "2026"],
                   [["Até a antevéspera", "50%", "58%", "52%", "42%"], ["De 74 dias antes", "35%", "50%", "43%", "28%"],
                    ["Treino com 62 dias de atraso", "37%", "52%", "42%", "38%"], ["Sem faltas recentes", "39%", "53%", "38%", "36%"]],
                   (1, 2, 3, 4))
               + """<p class="legenda-tela">A ANEEL publica com meses de atraso. Uma distribuidora teria as próprias faltas na hora.</p></div></div>"""),
        pagina("Um temporal real: 10 de dezembro de 2025", "Rajadas de 91 km/h e 5.053 faltas registradas, 4,7 vezes o habitual.",
               f"""<div class="colunas"><div style="flex:1.7">{imagem("temporal")}</div>
<div><ul><li>As <b>8 regiões</b> estavam em alerta, com o modelo conhecendo as faltas só até a antevéspera.</li>
<li>Os alertas começaram no dia 9 e seguiram até o dia 13.</li>
<li>O volume foi <b>subestimado</b>: o modelo indicou um dia ruim, mas não o tamanho dele.</li></ul>
<p class="nota" style="margin-top:18px">É o limite mais importante a ter em mente: o aviso diz onde se preparar, não quantas equipes bastam.</p></div></div>"""),
        pagina("O site: mapa do dia", "Aviso por região, clima do dia e comparação com o que foi registrado.",
               f'<div style="width:800px;margin:-14px auto 0">{imagem("mapa")}</div>'),
        pagina("O site: cenário hipotético", "E se a rajada e a chuva daquele dia tivessem sido outras?",
               f'<div style="width:800px;margin:-14px auto 0">{imagem("cenario")}</div>'),
        pagina("O site: dashboard", "Onde a falta de luz pesa mais em cada região, em qualquer período.",
               f'<div style="width:800px;margin:-14px auto 0">{imagem("dashboard")}</div>'),
        pagina("Onde o modelo erra", "Ele reconhece melhor a primavera e os episódios amplos que o verão e os eventos localizados.",
               f"""<div class="colunas"><div style="flex:1.4"><h2>Dias ruins detectados por mês</h2>{g["meses"]}</div>
<div><h2>Por número de regiões ruins no dia</h2>{g["alcance"]}</div></div>
<p class="nota" style="margin-top:26px">Zonas e sub-regiões, 2023 a setembro de 2026. Nos dias ruins não detectados, a rajada prevista é mais fraca (mediana de 44 km/h, contra 50 nos detectados). Temporais pequenos e rápidos são difíceis de prever na véspera, uma explicação provável para o verão.</p>"""),
        pagina("O que foi testado e não entrou", "Ideias medidas do mesmo jeito que o modelo atual e descartadas por não melhorá-lo.",
               tabela(["Teste", "Resultado"], [
                   ["XGBoost, CatBoost, HistGradientBoosting, Random Forest, Extra Trees, regressão de Poisson e rede neural", "Nenhum superou o LightGBM de forma clara"],
                   ["Previsão do ICON como terceira fonte", "Sem ganho"],
                   ["Rajada corrigida pelas estações do INMET", "O modelo de faltas não mudou"],
                   ["Chance calibrada com todos os anos anteriores", "Sem melhora"],
                   ["Média com os objetivos Tweedie e binomial negativa", "Sem melhora"],
                   ["Treino conjunto das divisões", "Sem melhora"],
                   ["Mais entradas derivadas do mesmo clima", "Diferença dentro da variação do acerto"],
               ]) + '<p class="legenda-tela" style="margin-top:20px">Ainda não testados: índices de instabilidade, vento em altitude, umidade do solo, previsão por conjunto de cenários e características da vegetação e da rede.</p>'),
        pagina("Limites e uso responsável", "O aviso ajuda a se preparar. A falta dele não garante um dia tranquilo.",
               f"""<div class="cartoes">
<div class="cartao"><p class="grande">{pct(confirmados / alertas)}</p>dos alertas do site (chance de 50% ou mais) se confirmaram nas zonas, de 2024 a setembro de 2026</div>
<div class="cartao"><p class="grande">{pct(confirmados / dias_ruins)}</p>dos dias ruins do mesmo período receberam alerta</div>
<div class="cartao"><p class="grande">75–85%</p>do volume observado é o que o modelo prevê nos dias ruins</div></div>
<ul style="margin-top:28px"><li>As entradas foram escolhidas olhando 2023 a 2026. O teste sem essa influência são os meses posteriores a setembro de 2026.</li>
<li>O histórico de previsões do tempo usado é mais próximo do que ocorreu que uma previsão feita na véspera.</li>
<li>Nas divisões que cortam conjuntos, as faltas observadas por região são uma estimativa.</li>
<li>Regiões pequenas quase não recebem alerta, o que as deixaria em desvantagem numa decisão sobre equipes.</li>
<li>O cenário não extrapola: rajadas acima de cerca de 80 km/h quase não mudam a previsão.</li></ul>"""),
        pagina("Para reproduzir", "Python 3.11 ou superior e Node 20.19 ou superior.",
               """<div class="colunas"><pre style="flex:1.35">pip install -e ".[dev,ml,servico,consulta]"
npm --prefix web install
python -m tempo_alerta brutos-baixar
python -m tempo_alerta bronze
python -m tempo_alerta silver --agente ELETROPAULO
python -m tempo_alerta silver-geo
python -m tempo_alerta silver-censo
python -m tempo_alerta silver-calendario
python -m tempo_alerta clima-pontos
python -m tempo_alerta clima-baixar
python -m tempo_alerta silver-clima
python -m tempo_alerta clima-baixar --modelo gfs_seamless
python -m tempo_alerta silver-clima --modelo gfs_seamless
python -m tempo_alerta gold-analytics
python -m tempo_alerta gold-ml
python -m tempo_alerta avaliar-regioes --nivel zonas</pre>
<div><pre>python -m tempo_alerta gold-serving
python -m tempo_alerta cenario-modelo
npm --prefix web run build
python -m tempo_alerta api</pre>
<p class="legenda-tela"><code>gold-serving</code> requer <code>avaliar-regioes</code> em todos os níveis.</p>
<h2 style="margin-top:22px">Fontes e créditos</h2><ul>
<li><a href="https://dadosabertos.aneel.gov.br/dataset/interrupcoes-de-energia-eletrica-nas-redes-de-distribuicao">ANEEL, dados abertos</a></li>
<li><a href="https://ftp.ibge.gov.br">IBGE, CNEFE e Censo 2022</a></li>
<li><a href="https://open-meteo.com">Previsões do tempo por Open-Meteo.com</a></li>
<li><a href="https://github.com/RafeuLopo/TempoAlerta_2024">github.com/RafeuLopo/TempoAlerta_2024</a></li></ul></div></div>"""),
    ]


def numerar(secoes: list[str]) -> list[str]:
    total = len(secoes)
    return [s if i == 0 else s.replace(
        "</section>", f'<p class="marca"><b>Tempo &amp; Alerta</b> · área da Enel SP</p>'
        f'<p class="numero-pagina">{i + 1} / {total}</p></section>') for i, s in enumerate(secoes)]


def documento(corpo: str) -> str:
    return f'<!doctype html><html lang="pt-BR"><meta charset="utf-8"><style>{estilo()}</style><body>{corpo}</body></html>'


# ---------------------------------------------------------------------------- capturas

def capturar_telas(navegador) -> None:
    pg = navegador.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=1.5)

    def abrir(rota: str) -> None:
        pg.goto(SITE + rota, wait_until="networkidle")
        pg.wait_for_timeout(1200)

    def gravar(nome: str, **opcoes) -> None:
        pg.screenshot(path=IMAGENS / f"{nome}.png", scale="css", **opcoes)

    abrir("/")
    gravar("inicio")
    pg.locator(".par").first.screenshot(path=IMAGENS / "temporal.png", scale="css")
    abrir("/mapa?data=2025-12-10")
    gravar("mapa")
    abrir("/cenario?data=2024-10-11")
    pg.get_by_role("button", name=re.compile("Vento fraco")).click()
    pg.wait_for_timeout(2500)
    gravar("cenario")
    abrir("/dashboard")
    gravar("dashboard")
    pg.close()


def imagens_do_readme(navegador, d) -> None:
    pg = navegador.new_page(viewport={"width": 1280, "height": 720}, device_scale_factor=2)
    banner = capa().replace("top:150px", "top:48px").replace("margin-top:56px", "display:none;margin-top:0")
    pg.set_content(documento(f'<div id="alvo" style="height:460px;overflow:hidden">{banner}</div>'))
    pg.locator("#alvo").screenshot(path=IMAGENS / "banner.png", scale="css")
    for nome, titulo, svg in [
        ("resultados", "Alertas confirmados em zonas e sub-regiões", grafico_resultados(d, 860, 340)),
        ("erros", "Dias ruins detectados por mês, 2023 a 2026", graficos(d)["meses"]),
        ("rajada", "Horas com interrupção por faixa de rajada prevista (km/h)", graficos(d)["rajada"]),
    ]:
        pg.set_content(documento(f'<div id="alvo" style="display:inline-block;padding:20px 24px;background:#fff"><h2 style="margin-bottom:12px">{titulo}</h2>{svg}</div>'))
        pg.locator("#alvo").screenshot(path=IMAGENS / f"{nome}.png")
    pg.close()


def main() -> None:
    from playwright.sync_api import sync_playwright

    argumentos = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    argumentos.add_argument("--telas", action="store_true", help="captura as telas do site em execução")
    opcoes = argumentos.parse_args()
    IMAGENS.mkdir(parents=True, exist_ok=True)
    d = dados()
    with sync_playwright() as p:
        navegador = p.chromium.launch(channel="chrome")
        if opcoes.telas:
            capturar_telas(navegador)
        imagens_do_readme(navegador, d)
        pg = navegador.new_page(viewport={"width": 1280, "height": 720})
        pg.set_content(documento("".join(numerar(paginas(d)))), wait_until="load")
        pg.evaluate("document.fonts.ready")
        estouros = pg.evaluate(
            "[...document.querySelectorAll('.pagina:not(.escura)')].flatMap((p, i) => {"
            " const limite = p.getBoundingClientRect().bottom - 40;"
            " const fim = Math.max(...[...p.children].filter(c => !c.matches('.marca, .numero-pagina'))"
            "   .map(c => c.getBoundingClientRect().bottom));"
            " return fim > limite ? [[i + 2, Math.round(fim - limite)]] : []; })"
        )
        pg.pdf(path=PDF, width="1280px", height="720px", print_background=True)
        navegador.close()
    print(f"{PDF.relative_to(RAIZ)} gravado; páginas com conteúdo além da margem (página, px): {estouros}")


if __name__ == "__main__":
    main()
