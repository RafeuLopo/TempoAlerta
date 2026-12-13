# Evolução do projeto

## Versão 1 (2024)

Projeto acadêmico do Enterprise Challenge 2024 (FIAP e Minsait). O código está em [`legacy/`](../legacy/) e na tag `v1.0-legacy`.

**Objetivo:** prever interrupções de energia na cidade de São Paulo a partir das condições do tempo, com data lake, análise, modelo, API e interface.

**O que foi construído:**

- data lake em quatro camadas (`raw`, `bronze`, `silver` e `gold`) no Azure Blob Storage;
- modelo RandomForest que classifica o número de interrupções do dia em faixas (1 a 5, 6 a 15, mais de 15);
- aplicação Streamlit com previsão de risco em mapa, dashboard em PowerBI e mapas históricos de chuva e vento;
- API REST em Flask, hospedada no Render.

**Características do modelo:**

- dados de 2023 e do primeiro semestre de 2024;
- clima medido em três estações: Butantã, Pinheiros e Vila Mariana;
- entradas: vento, chuva e umidade do dia;
- interrupções de três causas (falha de equipamento, árvore e vento);
- avaliação com dias sorteados (70% para treino, 30% para teste), com acerto perto de 70%.

Esse acerto não se compara com o da versão 2. O alvo é outro (faixas de quantidade, sem os dias com até uma interrupção), e o sorteio dos dias deixa o modelo treinar com datas posteriores às que prevê.

## Versão 2 (2026)

Reconstrução do zero, só com dados públicos e execução local.

### Dados

| Aspecto | Versão 1 | Versão 2 |
|---|---|---|
| Período de treino | 2023 a meados de 2024 | 2020 em diante |
| Área | três distritos | área da Enel SP: 24 municípios, 143 conjuntos |
| Clima no treino | medições de três estações | previsões ECMWF e GFS em toda a área |
| População e endereços | não usados | Censo 2022 e CNEFE |
| Rede elétrica | não usada | não usada |
| Medições de vento | entrada do modelo | INMET e METAR, só para comparar as rajadas previstas |
| Armazenamento | Azure Blob Storage | arquivos Parquet locais e catálogo DuckDB |

### Modelagem

A primeira abordagem previa faltas por hora e por conjunto, com avaliação em janelas anuais, alvos por grupo de causa e características da rede. A previsão passou então a ser **diária e por região**:

- um dia é **ruim** quando a região tem ao menos 5 faltas e 1,5 vez a sua média diária do ano anterior;
- cada ano é previsto por um modelo treinado só com os anteriores;
- o modelo é um LightGBM treinado por distrito, somado nas divisões maiores;
- as entradas reúnem o clima do ECMWF e do GFS, o tempo da véspera, a chuva acumulada em 7 e 30 dias e as faltas recentes;
- o mapa mostra a chance de dia ruim, com níveis de atenção e alerta;
- tem previsão toda região com a maioria dos endereços dentro da área atendida (134 distritos e 24 municípios); as métricas consideram as que têm ao menos 0,5% dos endereços da área (86 distritos e 18 municípios).

### Resultados

O acerto é a fração dos alertas que se confirmam quando há tantos alertas quantos dias ruins. Em 2026 (janeiro a setembro), com um dia de antecedência:

| Divisão | Escolha ao acaso | Modelo |
|---|---|---|
| Sub-regiões | 4% | 43% |
| Zonas e sub-regiões | 8% | 42% |
| Municípios | 11% | 37% |
| Distritos | 14% | 38% |

Os resultados por ano e para até três dias de antecedência estão no [README](../README.md#resultados-do-modelo-por-região).

### O que foi testado e não entrou

| Teste | Resultado |
|---|---|
| XGBoost, CatBoost, HistGradientBoosting, Random Forest, Extra Trees, regressão de Poisson e rede neural | nenhum superou o LightGBM de forma clara |
| Previsão do ICON como terceira fonte | sem ganho |
| Rajada corrigida pelas estações do INMET (branch `correcao-rajada-inmet`) | detectou melhor as rajadas fortes em 2023 a 2025 e pior em 2026; o modelo de faltas não mudou |
| Chance calibrada com todos os anos anteriores | sem melhora |
| Média com os objetivos Tweedie e binomial negativa | sem melhora |
| Treino conjunto das divisões | sem melhora |
| Mais entradas derivadas do mesmo clima (pressão, temperatura, direção e duração do vento), em zonas, 2023 a 2025 | diferença dentro da variação do acerto |
| Faixa superior para o número de faltas | cobre 92% a 96% dos dias, mas só cerca de metade a dois terços dos dias ruins em zonas |

### Limites conhecidos

- A maior parte dos dias ruins não é prevista.
- As entradas foram escolhidas olhando os resultados de 2023 a 2026; o teste sem essa influência são os meses posteriores a setembro de 2026.
- A antecedência de 1 a 3 dias foi medida aplicando ao ECMWF a mudança de previsão do GFS.
- Os arquivos públicos da ANEEL chegam com mais de um mês de atraso, o que impede um alerta diário só com dados públicos.

## Plano: versão 1 e versão 2

| Item | Versão 1 | Versão 2 |
|---|---|---|
| Data lake em camadas | feito | feito |
| Análise exploratória | feito | feito |
| Modelo de previsão | feito | feito |
| Mapa de risco | feito (três distritos) | feito (toda a área) |
| Site e dashboard | feito | feito |
| Cenário hipotético | não previsto | feito |
| API | feito | feito |
| Execução agendada | não previsto | feito |
| Download automático das fontes | não | feito |
