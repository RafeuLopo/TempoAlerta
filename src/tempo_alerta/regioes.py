"""Previsão diária de faltas de luz por região (zonas da capital, sub-regiões, municípios etc.).

Cada região é uma soma ponderada de conjuntos: o peso é a parcela dos endereços do conjunto
que fica na região, segundo o setor censitário de cada endereço. Nas divisões que cortam
conjuntos, o observado por região é portanto uma estimativa.

O modelo prevê o número de faltas da região no dia a partir do clima previsto para o dia (ECMWF
e GFS) e para a véspera, da chuva acumulada em 7 e 30 dias, do calendário e das faltas recentes,
como desvio em relação à média dos 365 dias anteriores. Nas divisões formadas por distritos
inteiros (`NIVEIS_SOMADOS`), o modelo é treinado por distrito, ou município fora dos distritos, e
as previsões são somadas na região; nas demais, é treinado nas próprias regiões. O GFS é lido de
`silver/clima_gfs`; antes do início dos seus dados, as entradas dele ficam ausentes.
As faltas usadas como entrada terminam `atraso_dias` antes do dia previsto: com 2, a previsão
de um dia só depende do que já estava fechado na antevéspera.

A chance de dia ruim de um ano vem de uma regressão logística com duas entradas: a razão entre o
previsto e o normal e a probabilidade de uma contagem de Poisson com média igual ao previsto
chegar ao número de faltas de um dia ruim. A segunda entrada considera o mínimo de faltas, que
pesa nas regiões pequenas. A regressão é ajustada nas previsões do ano anterior, que o modelo
daquele ano não usou no treino.

Um dia é "ruim" quando a região tem ao menos 1,5 vez a sua média diária do ano anterior e ao
menos 5 faltas. Os níveis `atuacao_N` dividem os conjuntos em N grupos de vizinhos.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

# Distritos da capital por zona; os não listados são da Zona Leste.
ZONAS_CAPITAL = {
    "Centro": "Bela Vista|Bom Retiro|Cambuci|Consolação|Liberdade|República|Santa Cecília|Sé",
    "Zona Oeste": "Alto de Pinheiros|Barra Funda|Butantã|Itaim Bibi|Jaguara|Jaguaré|Jardim Paulista|"
    "Lapa|Morumbi|Perdizes|Pinheiros|Raposo Tavares|Rio Pequeno|Vila Leopoldina|Vila Sônia",
    "Zona Norte": "Anhanguera|Brasilândia|Cachoeirinha|Casa Verde|Freguesia do Ó|Jaraguá|Jaçanã|"
    "Limão|Mandaqui|Perus|Pirituba|Santana|São Domingos|Tremembé|Tucuruvi|Vila Guilherme|"
    "Vila Maria|Vila Medeiros",
    "Zona Sul": "Campo Belo|Campo Grande|Campo Limpo|Capão Redondo|Cidade Ademar|Cidade Dutra|"
    "Cursino|Grajaú|Ipiranga|Jabaquara|Jardim São Luís|Jardim Ângela|Marsilac|Moema|Parelheiros|"
    "Pedreira|Sacomã|Santo Amaro|Saúde|Socorro|Vila Andrade|Vila Mariana",
}
MUNICIPIOS_POR_SUB_REGIAO = {
    "ABC": "Santo André|São Bernardo do Campo|São Caetano do Sul|Diadema|Mauá|Ribeirão Pires|"
    "Rio Grande da Serra",
    "Grande SP Oeste": "Osasco|Barueri|Carapicuíba|Jandira|Itapevi|Santana de Parnaíba|"
    "Pirapora do Bom Jesus|Cajamar",
    "Grande SP Sudoeste": "Cotia|Vargem Grande Paulista|Embu das Artes|Taboão da Serra|"
    "Itapecerica da Serra|Embu-Guaçu|São Lourenço da Serra|Juquitiba",
}
CAPITAL = "São Paulo"
# Divisões em que cada região é uma união de pares (município, distrito).
NIVEIS_SOMADOS = ("zonas", "sub_regioes", "municipios", "distritos")
# Horário de São Paulo em relação ao UTC, sem horário de verão desde 2019.
FUSO_HORAS = -3
VARIAVEIS_GFS = {"rajada": "VentoRajadaKmh", "vento": "VentoMedioKmh",
                 "chuva": "PrecipitacaoMm", "cape": "CapeJkg"}
ATUACOES = (5, 10, 20, 40)
NIVEIS = ("zonas", "area", "sub_regioes", "municipios", "distritos", "conjuntos",
          *(f"atuacao_{k}" for k in ATUACOES))
FRACAO_MINIMA = 0.005  # parcela dos endereços para uma região entrar nas métricas
# Parcela dos endereços de uma região dentro dos conjuntos para ela ter previsão.
COBERTURA_MINIMA = 0.5
FATOR_RUIM = 1.5
MINIMO_RUIM = 5
PARAMETROS = {
    "objective": "poisson",
    "learning_rate": 0.02,
    "num_leaves": 15,
    "min_data_in_leaf": 100,
    "feature_fraction": 0.8,
    "lambda_l2": 5.0,
    "seed": 0,
    "verbose": -1,
}
RODADAS = 600
_ZONA_DO_DISTRITO = {d: z for z, nomes in ZONAS_CAPITAL.items() for d in nomes.split("|")}
_SUB_DO_MUNICIPIO = {m: s for s, nomes in MUNICIPIOS_POR_SUB_REGIAO.items() for m in nomes.split("|")}


def nome_da_regiao(nivel: str, municipio: str | None, distrito: str | None, conjunto: str) -> str | None:
    """Região de um endereço no `nivel`, ou `None` se ele não pertence a nenhuma."""
    if nivel == "conjuntos":
        return conjunto
    if nivel == "area":
        return "Área atendida"
    if municipio is None:
        return None
    if nivel == "municipios":
        return municipio
    if nivel == "distritos":
        return None if distrito is None else f"{municipio} / {distrito}"
    if nivel == "sub_regioes":
        return "Capital" if municipio == CAPITAL else _SUB_DO_MUNICIPIO.get(municipio)
    if nivel == "zonas":
        if municipio != CAPITAL:
            return _SUB_DO_MUNICIPIO.get(municipio)
        return None if distrito is None else _ZONA_DO_DISTRITO.get(distrito, "Zona Leste")
    raise ValueError(f"Nível desconhecido: {nivel}")


def pesos(
    enderecos: list[tuple], nivel: str, codigos: list[str], fracao_minima: float = FRACAO_MINIMA
) -> tuple[list[str], np.ndarray, np.ndarray]:
    """Matrizes região × conjunto a partir de linhas (conjunto, município, distrito, endereços).

    Retorna os nomes das regiões, a parcela de cada conjunto que cai na região (para repartir
    contagens) e a parcela de cada região que vem do conjunto (para médias de clima).
    """
    indice = {c: i for i, c in enumerate(codigos)}
    total = np.zeros(len(codigos))
    pares: dict[str, np.ndarray] = {}
    for conjunto, municipio, distrito, n in enderecos:
        i = indice.get(conjunto)
        if i is None:
            continue
        total[i] += n
        nome = nome_da_regiao(nivel, municipio, distrito, conjunto)
        if nome is not None:
            pares.setdefault(nome, np.zeros(len(codigos)))[i] += n
    minimo = 0 if nivel == "conjuntos" else fracao_minima * total.sum()
    nomes = sorted(r for r, v in pares.items() if v.sum() >= minimo)
    enderecos_rc = np.array([pares[r] for r in nomes])
    contagem = enderecos_rc / np.maximum(total, 1)
    media = enderecos_rc / enderecos_rc.sum(axis=1, keepdims=True)
    return nomes, contagem, media


def regioes_atendidas(
    enderecos: list[tuple], nivel: str, codigos: list[str]
) -> tuple[list[str], np.ndarray, np.ndarray, np.ndarray]:
    """Como `pesos`, com as regiões que têm previsão e a marca das que entram nas métricas.

    Tem previsão a região com `FRACAO_MINIMA` dos endereços da área ou com `COBERTURA_MINIMA`
    dos próprios endereços dentro dos conjuntos; só as primeiras entram nas métricas. O segundo
    critério inclui regiões pequenas inteiramente atendidas e exclui as tocadas só pela borda.
    """
    nomes, contagem, media = pesos(enderecos, nivel, codigos, fracao_minima=0)
    conhecidos = set(codigos)
    total: dict[str, int] = {}
    dentro: dict[str, int] = {}
    for conjunto, municipio, distrito, n in enderecos:
        nome = nome_da_regiao(nivel, municipio, distrito, conjunto or "")
        if nome is None:
            continue
        total[nome] = total.get(nome, 0) + n
        if conjunto in conhecidos:
            dentro[nome] = dentro.get(nome, 0) + n
    avaliadas = set(pesos(enderecos, nivel, codigos)[0])
    quais = [
        i
        for i, nome in enumerate(nomes)
        if nome in avaliadas or dentro[nome] >= COBERTURA_MINIMA * total[nome]
    ]
    nomes = [nomes[i] for i in quais]
    return nomes, contagem[quais], media[quais], np.array([n in avaliadas for n in nomes])


def agrupar_conjuntos(lat: np.ndarray, lon: np.ndarray, k: int, sorteios: int = 30) -> np.ndarray:
    """Grupo de cada conjunto pelo k-médias das coordenadas, o melhor entre `sorteios` inícios."""
    pontos = np.stack([lat * 111.0, lon * 102.0], axis=1)  # km por grau na latitude de São Paulo
    gerador = np.random.default_rng(0)
    melhor, grupos = np.inf, np.zeros(len(pontos), dtype=int)
    for _ in range(sorteios):
        centros = pontos[gerador.choice(len(pontos), k, replace=False)]
        for _ in range(60):
            rotulo = ((pontos[:, None] - centros) ** 2).sum(axis=-1).argmin(axis=1)
            centros = np.array(
                [pontos[rotulo == i].mean(axis=0) if (rotulo == i).any() else c
                 for i, c in enumerate(centros)]
            )
        erro = ((pontos - centros[rotulo]) ** 2).sum()
        if erro < melhor:
            melhor, grupos = erro, rotulo
    return grupos


def media_anterior(valores: np.ndarray, dias: int, atraso: int = 1) -> np.ndarray:
    """Média de `dias` colunas que terminam `atraso` colunas antes de cada uma; nan sem história."""
    n = valores.shape[1]
    acumulado = np.concatenate([np.zeros((len(valores), 1)), np.cumsum(valores, axis=1)], axis=1)
    saida = np.full(valores.shape, np.nan)
    inicio = dias + atraso - 1
    if inicio < n:
        fim = np.arange(inicio, n) - atraso + 1
        saida[:, inicio:] = (acumulado[:, fim] - acumulado[:, fim - dias]) / dias
    return saida


def cauda_de_poisson(media: np.ndarray, minimo: np.ndarray) -> np.ndarray:
    """Probabilidade de uma contagem de Poisson com essa `media` ser de ao menos `minimo`."""
    media, minimo = np.broadcast_arrays(np.asarray(media, float), np.asarray(minimo, float))
    abaixo = np.zeros(media.shape)
    log_termo = -media  # logaritmo da probabilidade de zero
    maior = int(np.nanmax(minimo)) if minimo.size else 0
    for k in range(maior):
        abaixo += np.where(k < minimo, np.exp(log_termo), 0.0)
        log_termo = log_termo + np.log(media) - np.log(k + 1)
    return np.clip(1 - abaixo, 0.0, 1.0)


def _entradas_da_chance(previsto: np.ndarray, normal: np.ndarray) -> np.ndarray:
    """Matriz (..., 3) com o termo constante, o logit da cauda e o logaritmo da razão."""
    previsto = np.maximum(previsto, 0.05)
    limiar = np.maximum(np.ceil(FATOR_RUIM * normal - 1e-9), MINIMO_RUIM)
    cauda = np.clip(cauda_de_poisson(previsto, limiar), 1e-6, 1 - 1e-6)
    logit = np.log(cauda / (1 - cauda))
    entradas = np.stack([np.ones_like(logit), logit, np.log(previsto / normal)], axis=-1)
    entradas[np.isnan(previsto) | np.isnan(normal)] = np.nan
    return entradas


def ajustar_chance(
    previsto: np.ndarray, normal: np.ndarray, ruim: np.ndarray, passos: int = 50
) -> np.ndarray:
    """Coeficientes da logística da chance de dia ruim, pelo método de Newton."""
    x = _entradas_da_chance(previsto, normal).reshape(-1, 3)
    y = ruim.ravel().astype(float)

    def perda(coef):
        z = x @ coef
        return float(np.sum(np.logaddexp(0, z) - y * z) + 5e-7 * coef @ coef)

    coef = np.zeros(3)
    for _ in range(passos):
        p = 1 / (1 + np.exp(-x @ coef))
        hessiana = (x * (p * (1 - p))[:, None]).T @ x + 1e-6 * np.eye(3)
        passo = np.linalg.solve(hessiana, x.T @ (y - p) - 1e-6 * coef)
        # Reduz o passo enquanto ele não melhorar o ajuste.
        while np.abs(passo).max() > 1e-10 and perda(coef + passo) > perda(coef):
            passo /= 2
        coef = coef + passo
    return coef


def chance_de_dia_ruim(coef: np.ndarray, previsto: np.ndarray, normal: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-(_entradas_da_chance(previsto, normal) @ coef)))


def chances_por_ano(
    observado: np.ndarray,
    normal: np.ndarray,
    previsto: np.ndarray,
    ano: np.ndarray,
    anos: tuple[int, ...],
) -> tuple[np.ndarray, dict[int, np.ndarray]]:
    """Chance região × dia e os coeficientes de cada ano que tem o anterior em `anos`.

    O ajuste e o cálculo usam toda região com média do ano anterior nos dois anos, inclusive as
    pequenas, que ficam fora das métricas. Onde não há chance, o valor é nulo.
    """
    chance = np.full(observado.shape, np.nan)
    coeficientes = {}
    for a in anos:
        if a - 1 not in anos:
            continue
        ref, teste = ano == a - 1, ano == a
        tem = (normal[:, ref][:, 0] > 0) & (normal[:, teste][:, 0] > 0)
        o, habitual = observado[np.ix_(tem, ref)], normal[np.ix_(tem, ref)]
        ruim = (o >= FATOR_RUIM * habitual) & (o >= MINIMO_RUIM)
        coeficientes[a] = ajustar_chance(previsto[np.ix_(tem, ref)], habitual, ruim)
        chance[np.ix_(tem, teste)] = chance_de_dia_ruim(
            coeficientes[a], previsto[np.ix_(tem, teste)], normal[np.ix_(tem, teste)]
        )
    return chance, coeficientes


def unidades_finas(enderecos: list[tuple]) -> list[tuple]:
    """Endereços com o par município e distrito no lugar do município, para agrupar por ele."""
    return [(c, None if m is None else f"{m} / {d}", None, n) for c, m, d, n in enderecos]


def matriz_de_soma(
    enderecos: list[tuple], nivel: str, regioes: list[str], finas: list[str]
) -> np.ndarray:
    """Matriz região × unidade fina com 1 onde a unidade faz parte da região do `nivel`."""
    soma = np.zeros((len(regioes), len(finas)))
    linha = {nome: i for i, nome in enumerate(regioes)}
    coluna = {nome: i for i, nome in enumerate(finas)}
    for conjunto, municipio, distrito, _ in enderecos:
        regiao = nome_da_regiao(nivel, municipio, distrito, conjunto)
        unidade = f"{municipio} / {distrito}"
        if regiao in linha and unidade in coluna:
            soma[linha[regiao], coluna[unidade]] = 1
    return soma


def dias_antes(valores: np.ndarray, k: int) -> np.ndarray:
    """Valor de `k` colunas antes; as primeiras repetem a primeira coluna."""
    if k == 0:
        return valores
    return np.concatenate([np.repeat(valores[:, :1], k, axis=1), valores[:, :-k]], axis=1)


def vespera_e_acumulados(clima: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """Vento e chuva do dia anterior e chuva somada em 7 e 30 dias que terminam no próprio dia."""
    chuva = clima["chuva_soma"]
    return {
        "rajada_max_vespera": dias_antes(clima["rajada_max"], 1),
        "rajada_horas40_vespera": dias_antes(clima["rajada_horas40"], 1),
        "chuva_vespera": dias_antes(chuva, 1),
        "chuva_7d": sum(dias_antes(chuva, k) for k in range(7)),
        "chuva_30d": sum(dias_antes(chuva, k) for k in range(30)),
    }


def ler_gfs(silver_dir: Path, codigos: list[str], dias: np.ndarray) -> dict[str, np.ndarray]:
    """Arrays conjunto × dia × hora do GFS, em horário local e nulos onde não há dado.

    Como nas features, a hora H usa o clima marcado em H+1.
    """
    origem = silver_dir / "clima_gfs"
    if not origem.is_dir():
        raise FileNotFoundError(
            f"{origem} não existe; rode `clima-baixar` e `silver-clima` com --modelo gfs_seamless."
        )
    tabela = pq.read_table(origem, columns=["PontoId", "DataHora", *VARIAVEIS_GFS.values()])
    pontos = pq.read_table(silver_dir / "clima_pontos" / "part-0.parquet").to_pylist()
    ponto_de = {r["CodConjunto"]: r["PontoId"] for r in pontos}
    distintos = sorted(set(ponto_de.values()))
    linha = {p: i for i, p in enumerate(distintos)}
    hora = tabela["DataHora"].to_numpy().astype("datetime64[h]") + np.timedelta64(FUSO_HORAS - 1, "h")
    k = (hora - dias[0].astype("datetime64[h]")).astype(int)
    i = np.array([linha.get(p, -1) for p in tabela["PontoId"].to_pylist()])
    dentro = (i >= 0) & (k >= 0) & (k < len(dias) * 24)
    qual = np.array([linha[ponto_de[c]] for c in codigos])
    saida = {}
    for nome, coluna in VARIAVEIS_GFS.items():
        grade = np.full((len(distintos), len(dias) * 24), np.nan, dtype=np.float32)
        grade[i[dentro], k[dentro]] = tabela[coluna].to_numpy(zero_copy_only=False)[dentro]
        saida[nome] = grade[qual].reshape(len(codigos), len(dias), 24)
    return saida


def resumo_gfs(horas: dict[str, np.ndarray], peso: np.ndarray) -> dict[str, np.ndarray]:
    """Resumo diário do GFS por região; nulo nos dias sem dado do modelo."""
    tem = np.isfinite(horas["rajada"]).any(axis=(0, 2))
    h = {k: np.nan_to_num(v) for k, v in horas.items()}
    pico = h["rajada"].max(axis=2)
    saida = {
        "rajada_max": peso @ pico,
        "rajada_media": peso @ h["rajada"].mean(axis=2),
        "rajada_horas40": peso @ (h["rajada"] >= 40).sum(axis=2),
        "rajada_horas50": peso @ (h["rajada"] >= 50).sum(axis=2),
        "rajada_tarde": peso @ h["rajada"][:, :, 12:21].max(axis=2),
        "rajada_pico_local": np.stack([pico[p > 0].max(axis=0) for p in peso]),
        "parte_com_rajada50": peso @ (pico >= 50),
        "chuva_soma": peso @ h["chuva"].sum(axis=2),
        "chuva_max": peso @ h["chuva"].max(axis=2),
        "vento_max": peso @ h["vento"].max(axis=2),
        "vento_media": peso @ h["vento"].mean(axis=2),
        "cape_max": peso @ h["cape"].max(axis=2),
        "cape_media": peso @ h["cape"].mean(axis=2),
    }
    saida["rajada_area"] = np.tile(saida["rajada_max"].mean(axis=0), (len(peso), 1))
    saida["chuva_area"] = np.tile(saida["chuva_soma"].mean(axis=0), (len(peso), 1))
    return {f"gfs_{k}": np.where(tem, v, np.nan) for k, v in saida.items()}


def montar_entradas(
    features: pa.Table,
    gfs: dict[str, np.ndarray],
    observado: np.ndarray,
    peso: np.ndarray,
    dias: np.ndarray,
    atraso_dias: int,
) -> dict[str, np.ndarray]:
    """Entradas do modelo, região × dia, para as regiões das linhas de `observado`."""
    n_regioes = len(observado)
    entradas = _clima_diario(features, (peso.shape[1], len(dias)), peso)
    entradas["mes"] = np.tile(dias.astype("datetime64[M]").astype(int) % 12, (n_regioes, 1))
    entradas["dia_semana"] = np.tile((dias.astype(int) + 3) % 7, (n_regioes, 1))
    entradas["regiao"] = np.tile(np.arange(n_regioes)[:, None], (1, len(dias)))
    ano_anterior = media_anterior(observado, 365, atraso_dias)
    entradas["normal_365d"] = ano_anterior
    for n in (1, 7, 30):
        recentes = media_anterior(observado, n, atraso_dias)
        entradas[f"faltas_{n}d_sobre_normal"] = recentes / np.maximum(ano_anterior, 0.5)
    entradas.update(vespera_e_acumulados(entradas))
    entradas.update(resumo_gfs(gfs, peso))
    return entradas


def ler_enderecos(silver_dir: Path, raw_dir: Path) -> list[tuple]:
    """Linhas (conjunto, município, distrito, endereços); o conjunto é `None` fora da área."""
    import duckdb
    from pyogrio.raw import read

    setores = next((raw_dir / "ibge" / "setores").glob("*.gpkg"))
    meta, _, _, dados = read(
        str(setores), columns=["CD_SETOR", "NM_MUN", "NM_DIST"], read_geometry=False
    )
    campos = dict(zip(meta["fields"], dados))
    malha = {s: (m, d) for s, m, d in zip(campos["CD_SETOR"], campos["NM_MUN"], campos["NM_DIST"])}
    origem = (silver_dir / "enderecos" / "part-0.parquet").resolve().as_posix()
    linhas = duckdb.execute(
        "SELECT CodConjunto, left(CodSetor, 15), count(*) FROM read_parquet(?) "
        "GROUP BY ALL ORDER BY ALL",
        [origem],
    ).fetchall()
    return [(c, *malha.get(s, (None, None)), n) for c, s, n in linhas]


def _clima_diario(features: pa.Table, forma: tuple[int, int], peso: np.ndarray) -> dict[str, np.ndarray]:
    """Resumo diário do clima de cada região, como média dos conjuntos ponderada por endereços."""
    conjuntos, dias = forma
    saida: dict[str, np.ndarray] = {}

    def horas(coluna: str) -> np.ndarray:
        h = features[coluna].to_numpy(zero_copy_only=False).astype(np.float32)
        return np.nan_to_num(h.reshape(conjuntos, -1)[:, : dias * 24].reshape(conjuntos, dias, 24))

    h = horas("rajada")
    pico = h.max(axis=2)
    saida["rajada_max"] = peso @ pico
    saida["rajada_media"] = peso @ h.mean(axis=2)
    saida["rajada_horas40"] = peso @ (h >= 40).sum(axis=2)
    saida["rajada_horas50"] = peso @ (h >= 50).sum(axis=2)
    saida["rajada_tarde"] = peso @ h[:, :, 12:21].max(axis=2)
    saida["rajada_pico_local"] = np.stack([pico[p > 0].max(axis=0) for p in peso])
    saida["parte_com_rajada50"] = peso @ (pico >= 50)
    h = horas("chuva")
    saida["chuva_soma"] = peso @ h.sum(axis=2)
    saida["chuva_max"] = peso @ h.max(axis=2)
    for coluna in ("vento", "chuva_72h", "temperatura", "umidade"):
        h = horas(coluna)
        saida[f"{coluna}_max"] = peso @ h.max(axis=2)
        saida[f"{coluna}_media"] = peso @ h.mean(axis=2)
    for coluna in ("pressao", "pressao_var_3h"):
        h = horas(coluna)
        saida[f"{coluna}_min"] = peso @ h.min(axis=2)
        saida[f"{coluna}_media"] = peso @ h.mean(axis=2)
    saida["feriado"] = peso @ horas("feriado").max(axis=2)
    saida["rajada_area"] = np.tile(saida["rajada_max"].mean(axis=0), (len(peso), 1))
    saida["chuva_area"] = np.tile(saida["chuva_soma"].mean(axis=0), (len(peso), 1))
    return saida


def carregar_base(ml_dir: Path) -> tuple[pa.Table, list[str], np.ndarray, np.ndarray]:
    """Features por hora, códigos dos conjuntos, dias e faltas por conjunto e dia."""
    colunas = ["CodConjunto", "Hora", "rajada", "vento", "chuva", "chuva_72h", "pressao",
               "pressao_var_3h", "temperatura", "umidade", "feriado", "latitude", "longitude"]
    features = pq.read_table(ml_dir / "features" / "part-0.parquet", columns=colunas)
    rotulos = pq.read_table(ml_dir / "rotulos" / "part-0.parquet", columns=["ocorrencias"])
    codigos = features["CodConjunto"].unique().to_pylist()
    horas = features.num_rows // len(codigos)
    dias = features["Hora"].slice(0, horas // 24 * 24).to_numpy()[::24].astype("datetime64[D]")
    por_conjunto = rotulos["ocorrencias"].to_numpy().reshape(len(codigos), -1)
    por_conjunto = por_conjunto[:, : len(dias) * 24].reshape(len(codigos), len(dias), 24).sum(axis=2)
    return features, codigos, dias, por_conjunto


def avaliar_regioes(
    gold_dir: Path,
    silver_dir: Path,
    raw_dir: Path,
    nivel: str = "zonas",
    atraso_dias: int = 2,
    anos: tuple[int, ...] = (2023, 2024, 2025, 2026),
) -> list[dict]:
    """Treina em anos anteriores a cada ano de `anos`, avalia nele e grava as previsões.

    `Chance` fica nula no primeiro ano de `anos`, que não tem ano anterior previsto.

    Saídas em `gold/ml/avaliacao/regioes/<nivel>/`: `previsoes.parquet` (região, data,
    observado, média do ano anterior, previsto e chance de dia ruim) e `metricas.parquet`.
    """
    import lightgbm as lgb

    ml_dir = gold_dir / "ml"
    features, codigos, dias, por_conjunto = carregar_base(ml_dir)
    horas = features.num_rows // len(codigos)
    ano = dias.astype("datetime64[Y]").astype(int) + 1970
    enderecos = ler_enderecos(silver_dir, raw_dir)
    if nivel.startswith("atuacao_"):
        lat, lon = (features[c].to_numpy()[::horas] for c in ("latitude", "longitude"))
        grupos = agrupar_conjuntos(lat, lon, int(nivel.removeprefix("atuacao_")))
        regiao = {c: f"Região {g + 1:02d}" for c, g in zip(codigos, grupos)}
        linhas = [(c, regiao.get(c), None, n) for c, _, _, n in enderecos]
        nomes, contagem, media = pesos(linhas, "municipios", codigos)
    elif nivel not in NIVEIS_SOMADOS:
        nomes, contagem, media = pesos(enderecos, nivel, codigos)
    if nivel in NIVEIS_SOMADOS:
        nomes, contagem, media, avaliada = regioes_atendidas(enderecos, nivel, codigos)
    else:
        avaliada = np.ones(len(nomes), bool)
    observado = contagem @ por_conjunto
    n_regioes = len(nomes)
    normal = np.full(observado.shape, np.nan)
    for a in np.unique(ano)[1:]:
        normal[:, ano == a] = observado[:, ano == a - 1].mean(axis=1, keepdims=True)

    if nivel in NIVEIS_SOMADOS:
        finas, contagem_fina, media_fina = pesos(
            unidades_finas(enderecos), "municipios", codigos, fracao_minima=0
        )
        soma = matriz_de_soma(enderecos, nivel, nomes, finas)
        treinado, peso = contagem_fina @ por_conjunto, media_fina
    else:
        soma, treinado, peso = None, observado, media
    gfs = ler_gfs(silver_dir, codigos, dias)
    entradas = montar_entradas(features, gfs, treinado, peso, dias, atraso_dias)
    ano_anterior = entradas["normal_365d"]
    base = np.log(np.maximum(ano_anterior, 0.5))
    com_historia = ~np.isnan(ano_anterior[0])
    rajada = _clima_diario(features, (len(codigos), len(dias)), media)["rajada_max"]

    previsto = np.full(observado.shape, np.nan)
    metricas = []
    for a in anos:
        treino, teste = (ano < a) & com_historia, ano == a
        x = np.stack([v[:, treino].ravel() for v in entradas.values()], axis=1)
        dados = lgb.Dataset(x, treinado[:, treino].ravel(), init_score=base[:, treino].ravel())
        modelo = lgb.train(PARAMETROS, dados, RODADAS)
        x = np.stack([v[:, teste].ravel() for v in entradas.values()], axis=1)
        p = np.exp(modelo.predict(x, raw_score=True) + base[:, teste].ravel())
        p = p.reshape(len(treinado), -1)
        if soma is not None:
            p = soma @ p
        previsto[:, teste] = p

        o, habitual = observado[:, teste], normal[:, teste]
        com_normal = (habitual[:, 0] > 0) & avaliada
        ruim = ((o >= FATOR_RUIM * habitual) & (o >= MINIMO_RUIM))[com_normal]
        k = int(ruim.sum())
        acertos = {}
        for nome, nota in (("modelo", p), ("rajada", rajada[:, teste] * habitual)):
            escolhidos = np.argsort((nota / habitual)[com_normal].ravel(), kind="stable")[-k:]
            acertos[nome] = float(ruim.ravel()[escolhidos].mean()) if k else float("nan")
        metricas.append(
            {
                "nivel": nivel,
                "ano_teste": a,
                "regioes": int(avaliada.sum()),
                "dias_ruins": k,
                "frequencia_dias_ruins": float(ruim.mean()),
                "acerto_modelo": acertos["modelo"],
                "acerto_rajada": acertos["rajada"],
                "erro_medio": float(np.abs(p - o)[avaliada].mean()),
                "previsto_sobre_observado_nos_dias_ruins": float(
                    p[com_normal][ruim].sum() / o[com_normal][ruim].sum()
                )
                if k
                else float("nan"),
            }
        )

    chance, _ = chances_por_ano(observado, normal, previsto, ano, anos)

    saida = ml_dir / "avaliacao" / "regioes" / nivel
    saida.mkdir(parents=True, exist_ok=True)
    avaliados = np.isin(ano, anos)
    pq.write_table(
        pa.table(
            {
                "Regiao": np.repeat(np.array(nomes), int(avaliados.sum())),
                "Data": np.tile(dias[avaliados], n_regioes),
                "Observado": observado[:, avaliados].ravel(),
                "Normal": normal[:, avaliados].ravel(),
                "Previsto": previsto[:, avaliados].ravel(),
                "Chance": chance[:, avaliados].ravel(),
            }
        ),
        saida / "previsoes.parquet",
    )
    pq.write_table(pa.Table.from_pylist(metricas), saida / "metricas.parquet")
    return metricas
