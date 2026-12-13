export const numero = (v, casas = 0) =>
  v == null ? "–" : v.toLocaleString("pt-BR", { maximumFractionDigits: casas });

export const porcento = (v) =>
  v == null ? "–" : v >= 0.995 ? ">99%" : `${numero(100 * v)}%`;

const data = (d) => new Date(`${d}T12:00`);
export const dataCurta = (d) => data(d).toLocaleDateString("pt-BR");
export const diaDaSemana = (d) =>
  data(d).toLocaleDateString("pt-BR", { weekday: "short" }).replace(".", "");
export const dataLonga = (d) =>
  data(d).toLocaleDateString("pt-BR", {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  });

export const vezes = (previsto, normal) => (normal ? previsto / normal : null);

/** Escala de um só tom para grandezas, do menor para o maior valor. */
export const TONS = ["#dbe7fb", "#aac6f2", "#729fe6", "#3f77cf", "#1c4f9c"];

export const AVISOS = {
  alerta: { rotulo: "Alerta", simbolo: "▲" },
  atencao: { rotulo: "Atenção", simbolo: "●" },
  sem_aviso: { rotulo: "Sem aviso", simbolo: "" },
};

/**
 * Comparação com o habitual. Com menos faltas previstas que o mínimo de um dia ruim, a razão
 * entre números muito pequenos não informa, e o texto é o número de faltas.
 */
export const nivel = (previsto, normal, minimo) =>
  previsto < minimo
    ? `${numero(previsto)} ${Math.round(previsto) === 1 ? "falta" : "faltas"}`
    : `${numero(vezes(previsto, normal), 1)}×`;

/** Cor de uma região: o aviso define o tom e, no alerta, a razão sobre o habitual o escurece. */
export function cor(aviso, razao) {
  if (aviso === "alerta") return razao >= 3 ? "var(--alerta-3)" : razao >= 2 ? "var(--alerta-2)" : "var(--alerta-1)";
  if (aviso === "atencao") return "var(--atencao)";
  return aviso === "sem_aviso" ? "var(--neutro)" : "var(--sem-calculo)";
}

export const LEGENDA = [
  ["var(--sem-calculo)", "Sem cálculo"],
  ["var(--neutro)", "Sem aviso"],
  ["var(--atencao)", "● Atenção"],
  ["var(--alerta-1)", "▲ Alerta"],
  ["var(--alerta-2)", "▲ 2× o habitual"],
  ["var(--alerta-3)", "▲ 3× ou mais"],
];
