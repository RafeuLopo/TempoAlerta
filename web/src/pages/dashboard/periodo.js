import { dataCurta } from "../../formato.js";

const somarDias = (data, n) => {
  const d = new Date(`${data}T12:00`);
  d.setDate(d.getDate() + n);
  return d.toISOString().slice(0, 10);
};

/** A mesma data um ano antes; 29 de fevereiro vira 28. */
export const umAnoAntes = (data) =>
  `${Number(data.slice(0, 4)) - 1}${data.slice(4)}`.replace("-02-29", "-02-28");

/** Ano que o período cobre por inteiro, até onde há registros, ou `null`. */
function anoInteiro({ de, ate }, historico) {
  const ano = de.slice(0, 4);
  const fim = ano === historico.ate.slice(0, 4) ? historico.ate : `${ano}-12-31`;
  return de === `${ano}-01-01` && ate === fim ? ano : null;
}

export function nomeDoPeriodo(periodo, historico) {
  const ano = anoInteiro(periodo, historico);
  if (ano) return ano === historico.ate.slice(0, 4) ? `${ano} (até ${dataCurta(historico.ate)})` : ano;
  const { de, ate } = periodo;
  return de === ate ? dataCurta(de) : `${dataCurta(de)} a ${dataCurta(ate)}`;
}

/** Atalhos de período: anos, últimos 12 meses, verões e os dias marcantes com os três seguintes. */
export function atalhos(historico, destaques) {
  const [primeiro, ultimo] = [historico.de, historico.ate].map((d) => Number(d.slice(0, 4)));
  const anos = Array.from({ length: ultimo - primeiro + 1 }, (_, i) => ultimo - i);
  const dentro = (data) => (data > historico.ate ? historico.ate : data);
  return [
    ["Anos", anos.map((a) => [`Ano de ${a}`, `${a}-01-01`, dentro(`${a}-12-31`)])],
    ["Épocas", [
      ["Últimos 12 meses", somarDias(umAnoAntes(historico.ate), 1), historico.ate],
      ...anos.slice(0, 3).map((a) => [`Verão ${a - 1}/${String(a).slice(2)}`, `${a - 1}-12-01`, `${a}-03-31`]),
    ]],
    ["Temporais", (destaques ?? []).map((d) => [
      `${dataCurta(d.data)} e 3 dias seguintes`, d.data, dentro(somarDias(d.data, 3)),
    ])],
  ];
}
