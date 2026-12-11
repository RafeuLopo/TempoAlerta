# Tempo & Alerta

Previsão de risco de interrupções no fornecimento de energia elétrica na cidade de São Paulo a partir de condições meteorológicas.

A primeira versão (Azure Blob Storage, Flask, Streamlit e PowerBI) está preservada em [`legacy/`](legacy/) e na tag `v1.0-legacy`.

## Stack

- **Dados:** Parquet local, consultado com DuckDB e Polars
- **Meteorologia:** reanálise ERA5 (grade cobrindo todos os distritos)
- **Interrupções:** dados abertos da ANEEL
- **Modelo:** LightGBM com validação temporal
- **Serviço:** FastAPI e app Streamlit

## Estrutura

```
src/tempo_alerta/   código do pacote
data/               raw, interim e processed (ignorados pelo git)
notebooks/          análise exploratória
tests/              testes
legacy/             versão 1
```

## Status

Em reconstrução. Etapas: ingestão, tabela hora × distrito, modelo, API, app.
