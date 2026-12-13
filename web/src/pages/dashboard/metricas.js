import { numero } from "../../formato.js";
import { composicao } from "./causas.js";

const porcentagem = (v) => `${numero(100 * v, v < 0.01 ? 1 : 0)}%`;

/** Medidas de comparação entre regiões; em todas, o valor maior é o pior. */
export const METRICAS = [
  {
    id: "horas", nome: "Horas sem luz", unidade: "por consumidor",
    de: (r) => r.ConsumidoresHora / r.consumidores,
    formatar: (v) => `${numero(v, 1)} h`,
    explica: "Horas que um consumidor médio da região ficou sem luz no período.",
  },
  {
    id: "vezes", nome: "Vezes sem luz", unidade: "por consumidor",
    de: (r) => r.ConsumidoresAfetados / r.consumidores,
    formatar: (v) => `${numero(v, 1)}×`,
    explica: "Quantas vezes um consumidor médio da região ficou sem luz no período.",
  },
  {
    id: "faltas", nome: "Faltas", unidade: "por mil consumidores",
    de: (r) => (1000 * r.Ocorrencias) / r.consumidores,
    formatar: (v) => numero(v, v < 10 ? 1 : 0),
    explica: "Ocorrências no período para cada mil consumidores.",
  },
  {
    id: "longas", nome: "Mais de 24 h", unidade: "das interrupções",
    de: (r) => r.Longas / r.Registros,
    formatar: porcentagem,
    explica: "Parte dos registros de interrupção que passou de um dia inteiro.",
  },
  {
    id: "tempo", nome: "Peso do tempo", unidade: "das horas sem luz",
    de: (r) => composicao(r.causas, "consumidores_hora")[0],
    formatar: porcentagem,
    explica: "Parte das horas sem luz causada por vento, vegetação, raios e outros fatores do ambiente.",
  },
];

/** Soma as regiões em um total com os mesmos campos. */
export function somar(regioes) {
  const total = { causas: {} };
  for (const r of regioes) {
    for (const [campo, valor] of Object.entries(r)) {
      if (typeof valor === "number") total[campo] = (total[campo] ?? 0) + valor;
    }
    for (const [causa, v] of Object.entries(r.causas)) {
      const c = (total.causas[causa] ??= { ocorrencias: 0, consumidores_hora: 0 });
      c.ocorrencias += v.ocorrencias;
      c.consumidores_hora += v.consumidores_hora;
    }
  }
  return total;
}
