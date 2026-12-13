# Modelo de dia ruim: processo e limitações

## Pergunta respondida

Que regiões terão um dia com muito mais faltas de energia que o habitual. A resposta serve a concessionárias e empresas de manutenção no planejamento de equipes, a órgãos públicos e seguradoras na preparação para esses dias e a consumidores como aviso.

Um dia é **ruim** quando a região tem ao menos 1,5 vez a sua média diária do ano anterior e ao menos 5 faltas. Como o limite é relativo ao ano anterior, ele acompanha o crescimento dos registros: a média diária da área passou de 581 faltas em 2020 para 1.353 em 2026 (janeiro a setembro).

## Como o modelo funciona

- LightGBM com objetivo Poisson prevê o número de faltas por dia em cada distrito (ou município, fora dos distritos), como desvio em relação à média dos 365 dias anteriores. As zonas, sub-regiões, municípios e o total da área são somas dessas previsões.
- As entradas são o clima previsto para o dia (ECMWF e GFS) e para a véspera, a chuva acumulada em 7 e 30 dias, o calendário e as faltas conhecidas até a antevéspera.
- A chance de dia ruim vem de uma regressão logística ajustada nas previsões do ano anterior.

## Como é avaliado

Cada ano é previsto por um modelo treinado só com os anteriores. O acerto é a fração dos alertas que se confirmam quando há tantos alertas quantos dias ruins. Os resultados por divisão e ano estão no [README](../README.md#resultados-do-modelo-por-região).

Os dias ruins são poucos e se concentram em alguns episódios, por isso o acerto de um ano isolado tem margem larga. Em zonas, de 2023 a 2025, o intervalo de 95% (reamostragem por semanas) vai de 9 a 14 pontos para cada lado. Diferenças pequenas entre anos não indicam mudança no modelo.

## Onde o modelo acerta e erra

Medido nas zonas e sub-regiões, de 2023 a setembro de 2026.

| Situação | Dias ruins detectados |
|---|---|
| Todos | 52% |
| Setembro a dezembro | 77% |
| Janeiro a março | 17% |
| Só uma região ruim no dia | 21% |
| Sete ou mais regiões ruins no dia | 92% |
| Véspera também ruim na região | 62% |
| Véspera normal | 45% |

- O modelo reconhece melhor os episódios amplos do que os localizados.
- Nos dias ruins não detectados, a rajada prevista pelo ECMWF é mais fraca (mediana de 44 km/h, contra 50 km/h nos detectados). Só 15% deles tiveram rajada medida de 50 km/h ou mais nas estações do INMET, contra 28% nos detectados e 5% nos dias comuns sem alerta. As estações são poucas e não cobrem eventos pontuais.
- Vento e vegetação respondem por cerca de metade do excesso de faltas também nos dias não detectados.

### Volume previsto nos dias ruins

Nos dias ruins, o previsto fica entre 75% e 85% do observado. Isso vem de selecionar os dias pelo resultado: agrupando os dias pelo valor previsto, o observado fica entre 90% e 112% do previsto em todas as faixas. A média prevista é adequada, mas o extremo de um dia específico costuma passar dela.

## O que foi testado

A tabela dos testes está na [evolução do projeto](evolucao.md#o-que-foi-testado-e-não-entrou).

Não foram testados: índices de instabilidade, vento em altitude, umidade do solo, previsão por conjunto de cenários (*ensemble*) e características da vegetação e da rede por região. Raios e radar observados não existem para o dia previsto no momento da emissão.

## Limitações

- Mais da metade dos alertas não se confirma, e a falta de aviso não garante um dia tranquilo, sobretudo no verão.
- As entradas foram escolhidas olhando os resultados de 2023 a 2026. O teste sem essa influência são os meses posteriores a setembro de 2026.
- O histórico de previsões do Open-Meteo reúne as primeiras horas de cada rodada, mais próximas do que ocorreu que uma previsão feita na véspera. A antecedência de 1 a 3 dias foi medida aplicando ao ECMWF a mudança de previsão do GFS.
- O GFS não tem chuva em 17 dias de 2021 e 2022 em que há rajada; nesses dias a chuva do GFS entra como zero.
- Nas divisões que cortam conjuntos de unidades consumidoras, as faltas observadas por região são estimadas pela parcela de endereços de cada conjunto.
- A ANEEL publica com meses de atraso. O modelo supõe faltas conhecidas até a antevéspera, como teria a própria distribuidora; o [README](../README.md#atraso-dos-dados-públicos) mostra o acerto com dados atrasados.
- O cenário hipotético não extrapola o que foi visto no treino: rajadas acima de cerca de 80 km/h quase não mudam a previsão.
- O plano gratuito do Open-Meteo permite apenas uso não comercial.
