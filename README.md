![Tempo & Alerta: onde vai faltar luz quando o tempo virar?](docs/imagens/banner.png)

Previsão, por região, dos dias com muitas interrupções de energia elétrica na área da Enel SP (Eletropaulo), a partir da previsão do tempo e de dados públicos. A área tem 24 municípios e 143 conjuntos de unidades consumidoras.

**[Apresentação em PDF](docs/TempoAlerta.pdf)** · [Modelo e limitações](docs/modelo.md) · [Evolução do projeto](docs/evolucao.md) · [Versão 1 (2024)](legacy/)

## Para que serve

O modelo indica com antecedência em quais regiões o dia tende a ter muito mais faltas de energia que o habitual (um **dia ruim**), informação útil para planejar equipes de atendimento e avisar consumidores.

Dia ruim é raro, por isso um alerta dado ao acaso não se confirma metade das vezes: confirma-se na mesma proporção em que os dias ruins acontecem. Nas zonas e sub-regiões em 2026 (janeiro a setembro) houve 168 ocorrências de dia ruim, cada uma sendo um dia em uma região, 8% do total. Com o mesmo número de alertas:

| Como alertar | Alertas confirmados | De 168 |
|---|---|---|
| Ao acaso | 8% | cerca de 13 |
| Só pela rajada de vento prevista | 17% | cerca de 29 |
| **Pelo modelo** | **42%** | **cerca de 70** |

O aviso serve para se preparar, mas não é uma certeza: mais da metade dos alertas não se confirma, e a falta de aviso não garante um dia tranquilo.

## Para quem serve

| Público | O que o projeto oferece | Uso possível |
|---|---|---|
| Concessionárias de energia | chance de dia ruim por região, até 3 dias antes | escalar e posicionar equipes |
| Empresas de manutenção | regiões com aviso e histórico por causa | organizar plantões e priorizar onde atuar |
| Órgãos municipais | avisos por distrito e faltas por vegetação e vento | preparar a Defesa Civil e planejar podas |
| Agências de energia | histórico de interrupções por região, causa e duração | acompanhar a continuidade do fornecimento |
| Seguradoras | dias ruins por região ao longo dos anos | estudar a exposição e preparar o atendimento |
| Consumidores, inclusive hospitais, escolas e indústrias | mapa e boletim do dia | se preparar para uma possível falta de energia |

São usos possíveis, ainda não validados com esses públicos. O modelo indica regiões e dias, e não qual equipamento precisa de manutenção. O uso comercial exigiria outra licença de dados do tempo.

## O site

| Início | Mapa do dia |
|---|---|
| ![Página inicial, com o temporal de 10 de dezembro de 2025](docs/imagens/inicio.png) | ![Mapa do dia com o aviso por região](docs/imagens/mapa.png) |
| **Cenário hipotético** | **Dashboard** |
| ![Comparação entre o dia real e um cenário de vento fraco](docs/imagens/cenario.png) | ![Acertos e calendário de avisos de uma região](docs/imagens/dashboard.png) |

O site também tem os próximos dias, o boletim, os acertos e limites e as páginas sobre o projeto.

## Como funciona

```mermaid
flowchart LR
    A["ANEEL<br>interrupções e conjuntos"] --> P["Camadas<br>raw, bronze, silver, gold"]
    B["IBGE<br>endereços e setores"] --> P
    C["Open-Meteo<br>ECMWF e GFS"] --> P
    P --> M["LightGBM<br>faltas por distrito e dia"]
    M --> V["Chance de dia ruim<br>atenção e alerta"]
    V --> S["API e site"]
```

- **Alvo:** faltas por dia e região. Um dia é ruim com 1,5 vez a média diária da região no ano anterior e ao menos 5 faltas.
- **Entradas:** clima previsto para o dia e para a véspera, chuva acumulada em 7 e 30 dias, calendário e faltas recentes.
- **Avisos:** atenção a partir de 25% de chance e alerta a partir de 50%.
- **Validação:** cada ano é previsto só com os anteriores. Treino a partir de 2020, porque os conjuntos de 2018 e 2019 usam códigos que não existem no geodatabase atual.
- **Horizonte:** até 3 dias à frente.

A rajada prevista, sozinha, já separa horas tranquilas de horas com interrupção:

![Parte das horas com interrupção por faixa de rajada prevista](docs/imagens/rajada.png)

## Resultados do modelo por região

Cada ano é previsto por um modelo treinado só com os anteriores, com as faltas conhecidas até a antevéspera. O acerto é a fração dos alertas que se confirmam quando há tantos alertas quantos dias ruins.

![Alertas confirmados pelo modelo, pela rajada e ao acaso](docs/imagens/resultados.png)

| Divisão | 2023 | 2024 | 2025 | 2026 (jan. a set.) |
|---|---|---|---|---|
| Zonas e sub-regiões | 50% | 58% | 52% | 42% |
| Sub-regiões | 52% | 61% | 55% | 48% |
| Municípios | 44% | 55% | 48% | 37% |
| Distritos | 46% | 50% | 44% | 38% |
| Conjuntos | 34% | 42% | 39% | 35% |
| Frequência de dias ruins em zonas | 14% | 18% | 9% | 8% |
| Só a rajada de vento, em zonas | 25% | 30% | 36% | 17% |

Com o clima previsto de 1 a 3 dias antes, em 2026. Com mais antecedência, o modelo também conhece as faltas só até um dia mais cedo:

| Divisão | 1 dia | 2 dias | 3 dias |
|---|---|---|---|
| Zonas e sub-regiões | 42% | 40% | 38% |
| Sub-regiões | 43% | 32% | 30% |
| Municípios | 37% | 35% | 34% |
| Distritos | 38% | 37% | 36% |

### Onde o modelo erra

Ele reconhece melhor a primavera e os episódios amplos que o verão e os eventos localizados. Os detalhes estão em [docs/modelo.md](docs/modelo.md).

![Dias ruins detectados por mês](docs/imagens/erros.png)

### Atraso dos dados públicos

O modelo considera as faltas conhecidas até a antevéspera, como teria uma distribuidora com os próprios dados. A ANEEL publica com meses de atraso, por isso `prever` usa as últimas faltas publicadas. Acerto medido em zonas e sub-regiões em outras condições, só como referência:

| Faltas recentes | 2023 | 2024 | 2025 | 2026 (jan. a set.) |
|---|---|---|---|---|
| Até a antevéspera (modelo do projeto) | 50% | 58% | 52% | 42% |
| Modelo do projeto com faltas de 74 dias antes | 35% | 50% | 43% | 28% |
| Modelo treinado com 62 dias de atraso | 37% | 52% | 42% | 38% |
| Modelo treinado sem faltas recentes | 39% | 53% | 38% | 36% |

### Limites

- em zonas, cerca de metade dos alertas não se confirma;
- nos dias ruins, o previsto em zonas fica entre 75% e 85% do observado;
- as sub-regiões têm poucos dias ruins em 2026 (40), e o número delas oscila mais;
- as entradas foram escolhidas olhando os resultados de 2023 a 2026, então o teste sem essa influência são os meses posteriores a setembro de 2026;
- o modelo usa faltas recentes, e os arquivos públicos da ANEEL chegam com mais de um mês de atraso; num produto, elas viriam da própria distribuidora.

Foram testados e não adotados outros algoritmos, o ICON, a rajada corrigida pelo INMET, a calibração da chance com todos os anos anteriores, a média com os objetivos Tweedie e binomial negativa e o treino conjunto das divisões ([tabela](docs/evolucao.md#o-que-foi-testado-e-não-entrou)).

## Dados e fontes

| Fonte | Uso | Licença ou condição |
|---|---|---|
| [ANEEL, interrupções de energia elétrica](https://dadosabertos.aneel.gov.br/dataset/interrupcoes-de-energia-eletrica-nas-redes-de-distribuicao) (2017 a 2026) | registros de interrupção de todas as distribuidoras | ODbL |
| [ANEEL, geodatabase da Enel SP](https://dadosabertos-aneel.opendata.arcgis.com/) (camada `CONJ`) | polígonos dos conjuntos | dados abertos |
| [IBGE, CNEFE 2022](https://ftp.ibge.gov.br/Cadastro_Nacional_de_Enderecos_para_Fins_Estatisticos/Censo_Demografico_2022/), malha de setores e agregados do Censo 2022 | endereços, população e domicílios | dados abertos |
| [Open-Meteo](https://open-meteo.com/en/docs/historical-forecast-api), ECMWF IFS 9 km e GFS | clima histórico e previsão | CC BY 4.0; uso gratuito apenas não comercial |

## Como executar

Requer Python 3.11 ou superior.

```
pip install -e ".[dev]"
python -m pytest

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
python -m tempo_alerta clima-baixar --modelo icon_seamless
python -m tempo_alerta silver-clima --modelo icon_seamless
python -m tempo_alerta silver-observacoes

python -m tempo_alerta gold-analytics
python -m tempo_alerta gold-ml
python -m tempo_alerta avaliar-regioes --nivel zonas
python -m tempo_alerta gold-serving
python -m tempo_alerta cenario-modelo
python -m tempo_alerta avaliar-antecedencia
python -m tempo_alerta prever
```

Os comandos leem e gravam em `data/`; o diretório pode ser trocado com a variável de ambiente `TEMPO_ALERTA_DATA`.

### Site e API

Requer Node 20.19 ou superior, os grupos `servico`, `ml` e `consulta` e as etapas acima até `cenario-modelo`.

```
pip install -e ".[servico,ml,consulta]"
npm --prefix web install
npm --prefix web run build
python -m tempo_alerta api
```

O site abre em `http://127.0.0.1:8000` e a documentação da API em `/docs`. Durante o desenvolvimento, `npm --prefix web run dev` serve o site com recarga automática e repassa `/api` para a porta 8000.

| Rota | Conteúdo |
|---|---|
| `/api/meta` | divisões, regiões, datas e limites dos avisos |
| `/api/regioes/{divisao}` | polígonos em GeoJSON |
| `/api/dias/{data}` | previsão de cada região no dia e resumo da semana |
| `/api/previsao` | previsão de hoje e dos próximos 3 dias, com o instante de emissão |
| `/api/series/{divisao}` | série diária de uma região |
| `/api/destaques` | dias com mais faltas em relação ao habitual |
| `/api/metricas` | métricas do modelo por divisão e ano |
| `/api/alertas` | alertas emitidos, confirmados e dias ruins por divisão |
| `/api/historico/{divisao}` | interrupções por mês e causa, desde 2020 |
| `/api/cenario/{data}` | previsão com a rajada e a chuva do dia alteradas |

### Apresentação e imagens

O PDF e as imagens deste README são gerados a partir de `data/gold` por [`docs/apresentacao/gerar.py`](docs/apresentacao/gerar.py), que requer o grupo `apresentacao` e o Google Chrome. Com a API rodando, `--telas` também captura as telas do site.

```
pip install -e ".[apresentacao,consulta]"
python docs/apresentacao/gerar.py --telas
```

## Detalhes do pipeline

<details>
<summary><b>Download dos dados brutos</b></summary>

`brutos-baixar` obtém os arquivos da ANEEL e do IBGE, cerca de 4,5 GB, e grava cada um no caminho usado pelas etapas seguintes:

```
python -m tempo_alerta brutos-baixar --simular    # lista o que falta, sem baixar
python -m tempo_alerta brutos-baixar
```

Um arquivo que já existe com o mesmo tamanho publicado na fonte é mantido, então repetir o comando baixa só o que falta ou mudou. `--fonte aneel` ou `--fonte ibge` restringe a origem e `--anos 2026` restringe os arquivos de interrupções.

Para conferir ou baixar à mão, os caminhos são relativos a `data/raw/`:

| Fonte | Endereço | Destino |
|---|---|---|
| Interrupções (um Parquet por ano) | [dadosabertos.aneel.gov.br](https://dadosabertos.aneel.gov.br/dataset/interrupcoes-de-energia-eletrica-nas-redes-de-distribuicao) | `aneel/interrupcoes/interrupcoes-energia-eletrica-AAAA.parquet` |
| Dicionários de dados | mesma página | `aneel/dicionarios/` |
| Geodatabase da Enel SP, 31/12/2025 | [dadosabertos-aneel.opendata.arcgis.com](https://dadosabertos-aneel.opendata.arcgis.com/), item `Enel_SP_390_2025-12-31_V11` | `aneel/bdgd/Enel_SP_390_2025-12-31_V11.gdb.zip` |
| CNEFE 2022, um arquivo por município | [ftp.ibge.gov.br](https://ftp.ibge.gov.br/Cadastro_Nacional_de_Enderecos_para_Fins_Estatisticos/Censo_Demografico_2022/Arquivos_CNEFE/CSV/Municipio/35_SP/) | `ibge/cnefe/` |
| Malha de setores, SP | [geoftp.ibge.gov.br](https://geoftp.ibge.gov.br/organizacao_do_territorio/malhas_territoriais/malhas_de_setores_censitarios__divisoes_intramunicipais/censo_2022/setores/gpkg/UF/SP/) | `ibge/setores/SP_setores_CD2022.gpkg` |
| Agregados do Censo por setor | [ftp.ibge.gov.br](https://ftp.ibge.gov.br/Censos/Censo_Demografico_2022/Agregados_por_Setores_Censitarios/Agregados_por_Setor_csv/) | `ibge/agregados/` |
| Clima e previsão | [open-meteo.com](https://open-meteo.com/en/docs/historical-forecast-api) | obtido pela API (`clima-baixar`), em `raw/openmeteo/ecmwf_ifs/`; sem arquivo manual |

O CNEFE é necessário para todo município que tenha ao menos um setor censitário com centroide dentro de um polígono de conjunto: os 24 municípios da área da Eletropaulo e 12 vizinhos tocados pelas bordas (Aracariguama, Cabreúva, Caieiras, Ferraz de Vasconcelos, Guarulhos, Ibiúna, Itanhaém, Itaquaquecetuba, Jundiaí, Miracatu, Pedro de Toledo e São Roque). `brutos-baixar` calcula essa lista a partir do geodatabase e da malha de setores, e `silver-geo` interrompe a execução se algum arquivo estiver faltando.

`clima-baixar` consulta o Open-Meteo respeitando os limites do plano gratuito (600 chamadas por minuto, 5.000 por hora e 10.000 por dia); ao esgotar o orçamento diário ele para, e a execução seguinte retoma do ponto onde parou. `--simular` lista o que falta e o custo estimado, e `--limite N` restringe o número de requisições. `--modelo` aceita `ecmwf_ifs` (padrão), `gfs_seamless` e `icon_seamless`; os três dividem o mesmo orçamento diário. `clima-pontos --municipio 3550308` restringe aos conjuntos cujo município predominante é São Paulo.

</details>

<details>
<summary><b>Geodatabases de outras distribuidoras</b></summary>

Para atender outras distribuidoras, a camada `CONJ` de cada geodatabase fornece os polígonos dos conjuntos. Os arquivos ficam no catálogo da ANEEL no ArcGIS Online (proprietário `aneel_aneel`, tag `BDGD`), com um item por distribuidora e data de referência. Os tamanhos abaixo são da versão de 31/12/2025.

| Escopo | Arquivos | Tamanho |
|---|---|---|
| Brasil | 99 | 29,5 GB (média de 0,3 GB; o maior é a Cemig-D, com 3,7 GB) |
| Estado de SP | Enel SP, CPFL Paulista, CPFL Piratininga, CPFL Santa Cruz, Neoenergia Elektro, EDP SP e Energisa Sul-Sudeste | cerca de 5,4 GB |

Destino sugerido: `aneel/bdgd/`, um arquivo por distribuidora. O catálogo também guarda versões anteriores (1.013 itens no total).

</details>

<details>
<summary><b>Camadas de dados</b></summary>

```
data/
  raw/      arquivos como baixados; cobertura nacional
  bronze/   schema único e tipos corretos; cobertura nacional
  silver/   recorte por distribuidora; entidades limpas e neutras
  gold/     analytics (fatos e dimensões), ml (features e rótulos), serving (arquivos do site)
```

- **bronze:** converte os arquivos anuais da ANEEL (18 colunas até 2025 e 26 em 2026) para um schema único, normaliza o texto, divide o fato gerador em origem, tipo, causa e detalhe e remove linhas idênticas.
- **silver:** filtra a distribuidora e acrescenta identificadores, duração, consumidores-hora, hora de início e grupo de causa. Não agrega nem define alvo.
- **gold:** uma pasta por consumidor dos dados. `analytics` guarda o esquema em estrela e os agregados; `ml` guarda features e rótulos em tabelas separadas, com o alvo definido por configuração; `serving` guarda os arquivos lidos pelo site.

A unidade espacial dos rótulos é o conjunto de unidades consumidoras. Hexágonos H3 (resoluções 8 e 9) servem de chave comum para integrar endereços do CNEFE, população do Censo e os polígonos dos conjuntos. As tabelas por hexágono trazem as duas resoluções, separadas pela coluna `Resolucao`.

</details>

<details>
<summary><b>O que cada etapa do modelo grava</b></summary>

`gold-analytics` requer o DuckDB (grupo `consulta`, incluído em `dev`). Ele gera `gold/analytics` (fato `fato_interrupcao`, dimensões `dim_conjunto`, `dim_causa` e `dim_tempo`, e os agregados `agg_conjunto_dia_causa` e `agg_mes_causa`) e o catálogo `data/gold/catalogo.duckdb`, com visões nos esquemas `silver` e `analytics`. Os horários das interrupções são locais e o clima é gravado em UTC; a visão `silver.clima_conjunto` entrega o clima de cada conjunto em hora local.

`gold-ml` grava as tabelas `features` e `rotulos` por conjunto e hora, a base do modelo por região.

`avaliar-regioes` prevê o número de faltas por dia em cada região (`zonas` da capital e sub-regiões, `sub_regioes`, `municipios`, `distritos`, `conjuntos` ou a `area` toda) e mede os alertas de dia ruim. Em `area`, `zonas`, `sub_regioes`, `municipios` e `distritos`, o modelo é treinado por distrito (ou município, fora dos distritos) e as previsões são somadas. Precisa de `silver/clima_gfs`. Nessas divisões, tem previsão a região com a maioria dos endereços dentro da área atendida; as métricas consideram só as que têm ao menos 0,5% dos endereços da área. `--atraso` é o número de dias entre a última falta usada como entrada e o dia previsto. A partir do segundo ano avaliado, cada região e dia recebe também a chance de dia ruim, calibrada nas previsões do ano anterior a partir da razão entre o previsto e a média e da probabilidade de o número de faltas chegar ao de um dia ruim. Requer os grupos `ml` e `consulta`.

`gold-serving` junta as previsões, os avisos, os polígonos das regiões, as métricas, o clima de cada dia e de cada região e o histórico de interrupções em `data/gold/serving`, para o site e a API. Precisa de `gold-analytics` e de `avaliar-regioes` executado para todos os níveis.

`cenario-modelo` treina e salva em `gold/serving/cenario` o modelo usado pelo cenário hipotético, um por ano avaliado, e informa a maior diferença para as previsões gravadas. O cenário muda a rajada, o vento e a chuva de um dia e mantém as demais entradas. O modelo não extrapola além do que viu no treino, e rajadas acima de cerca de 80 km/h quase não mudam a previsão.

`avaliar-antecedencia` mede o modelo por região em 2026 de 1 a 3 dias à frente. Na primeira execução baixa do Open-Meteo as previsões do GFS emitidas com essa antecedência, organizadas em `silver/clima_antecipado`; como o ECMWF não guarda as suas, a diferença do GFS é aplicada aos dois.

`prever` baixa a previsão atual do ECMWF e do GFS no Open-Meteo, aplica o modelo mais recente salvo por `cenario-modelo` e grava em `gold/serving/previsao.json` o dia ruim de cada região para hoje e os próximos 3 dias. A página "Próximos dias" do site mostra o resultado. As faltas recentes usadas como entrada são as últimas publicadas pela ANEEL, e a data delas acompanha a previsão.

A execução agendada é opcional e fica desligada por padrão. Para atualizar a cada 24 horas, deixe o processo rodando; encerrá-lo desativa o agendamento. No Windows, o Agendador de Tarefas também pode chamar `python -m tempo_alerta prever` uma vez por dia.

```
python -m tempo_alerta prever --intervalo 24
```

`silver-observacoes` grava em `silver/obs_inmet` e `silver/obs_metar` as rajadas medidas nas estações do INMET e nos boletins dos aeroportos, a partir dos arquivos de `data/raw/inmet` e `data/raw/metar`, baixados pelo [notebook 02](notebooks/02_rajadas_modelos_observacoes.ipynb). Essas observações e o ICON servem à comparação das rajadas e não entram no modelo.

</details>

## Roteiro

| Etapa | Estado |
|---|---|
| Estrutura do repositório e versão 1 em `legacy/` | concluída |
| Dados da ANEEL, do IBGE e do Open-Meteo nas camadas `bronze`, `silver` e `gold` | concluída |
| [Análise exploratória](notebooks/01_analise_exploratoria.ipynb) e [comparação das rajadas](notebooks/02_rajadas_modelos_observacoes.ipynb) | concluída |
| Modelo diário de dia ruim por região (LightGBM, ECMWF e GFS) | concluída |
| Mapa diário das previsões por região | concluída |
| Previsão de até 3 dias à frente, avaliada em 2026 | concluída |
| `gold/serving` | concluída |
| Site com mapa por dia, dashboard e cenário hipotético | concluída |
| API FastAPI opcional | concluída |
| Execução agendada a cada 24 h, configurável e desativável | concluída |
| Comando de download dos dados brutos da ANEEL e do IBGE | concluída |
| Documentação do modelo e apresentação em PDF | concluída |
| Confirmação em dados posteriores a setembro de 2026 | aguarda a ANEEL |
| Release da versão 2 | a fazer |

## Créditos e licença

Código sob [licença MIT](LICENSE). Os dados seguem as condições de cada fonte, listadas em [Dados e fontes](#dados-e-fontes); previsões do tempo por [Open-Meteo.com](https://open-meteo.com). A versão 1 foi feita em 2024 no Enterprise Challenge da FIAP com a Minsait.
