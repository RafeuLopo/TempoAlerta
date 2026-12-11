# Plano da versão 2

## Objetivo

Estimar, por distrito de São Paulo, o risco de interrupção de energia e de queda de árvore nas próximas 48 horas, em passos horários, a partir de previsão meteorológica.

## Decisões

| Tema | Decisão |
|---|---|
| Unidade de análise | Distrito × hora |
| Horizonte | 48 h, passo horário |
| Meteorologia | Open-Meteo, para treino (histórico) e para serviço (previsão) |
| Armazenamento | Parquet local, consultado com DuckDB e Polars |
| Modelo | LightGBM; objetivo Poisson para contagem |
| Alvos | Interrupções (ANEEL) e quedas de árvore |
| Serviço | FastAPI local, sobe com um comando |
| Front | Vite, React, TypeScript, MapLibre GL, ECharts |
| Deploy | Fora do escopo inicial; front estático compatível com Cloudflare Pages |

Usar a mesma fonte meteorológica no treino e no serviço evita o desvio entre dado histórico e previsão.

## Dados

- **Interrupções (ANEEL):** identificam o local por conjunto de unidades consumidoras. É necessário um mapeamento conjunto → distrito. Causas relevantes: vegetação, vento e falha de material.
- **Quedas de árvore:** KMZ de ocorrências com data e coordenada. Verificar se há anos além de 2023 e 2024.
- **Distritos:** malha geográfica oficial, usada para atribuir coordenadas a distritos e calcular área.
- **Meteorologia:** vento médio, rajada, precipitação, umidade e pressão, por hora, no centroide de cada distrito.

## Features

- Meteorologia da hora: vento, rajada, chuva, umidade, pressão.
- Acúmulos: chuva em 3 h, 6 h e 24 h; máximo de rajada em 6 h e 24 h.
- Calendário: hora, dia da semana, mês.
- Estáticas por distrito: densidade histórica de quedas de árvore por km², calculada apenas com o período de treino.

## Avaliação

- **Validação em janela deslizante:** treina até o mês T, testa em T+1, repete.
- **Baseline:** média histórica por distrito, mês e hora.
- **Métricas:** PR-AUC, recall por classe de risco, calibração e erro de contagem (deviance de Poisson).
- Os níveis de risco exibidos derivam de quantis da previsão, definidos no período de treino.

## Etapas

1. **Ingestão:** conversão das fontes para Parquet em `data/raw` e `data/interim`.
2. **Tabela de treino:** distrito × hora com alvos e features.
3. **Baseline e modelo:** treino, avaliação por janela deslizante, comparação.
4. **Serviço:** FastAPI com previsão por distrito e hora.
5. **Front:** mapa por hora, dashboard histórico e de previsão.
6. **Entrega:** README com resultados, comando único de execução.

## Fora do escopo inicial

- Deploy em nuvem.
- Dashboard em ferramenta externa.
- Previsão em resolução inferior a uma hora.
