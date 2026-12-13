export const CAUSAS = {
  DESCARGA_ATMOSFERICA: "Descarga atmosférica",
  EQUIPAMENTO: "Equipamento",
  EXTERNA: "Externa",
  FALHA_OPERACIONAL: "Falha operacional",
  NAO_CLASSIFICADA: "Não classificada",
  OUTRA_DO_SISTEMA: "Outra do sistema",
  OUTRO_MEIO_AMBIENTE: "Outra do meio ambiente",
  PROGRAMADA: "Programada",
  SOBRECARGA: "Sobrecarga",
  TERCEIROS: "Terceiros",
  VEGETACAO: "Vegetação",
  VENTO: "Vento",
};

export const CLIMATICAS = ["VEGETACAO", "VENTO", "DESCARGA_ATMOSFERICA", "OUTRO_MEIO_AMBIENTE"];

/** Grupos da composição por região; o que não é tempo, equipamento ou terceiros vai em "Demais". */
export const GRUPOS = [
  { nome: "Tempo e vegetação", cor: "#d55e1c", causas: CLIMATICAS },
  { nome: "Equipamento", cor: "#2566c4", causas: ["EQUIPAMENTO"] },
  { nome: "Terceiros", cor: "#c79a1e", causas: ["TERCEIROS"] },
  { nome: "Demais", cor: "#c3cad6", causas: null },
];

const citadas = GRUPOS.flatMap((g) => g.causas ?? []);

/** Parte de cada grupo no total do `campo` ("ocorrencias" ou "consumidores_hora"). */
export function composicao(causas, campo) {
  const total = Object.values(causas).reduce((s, c) => s + c[campo], 0) || 1;
  return GRUPOS.map((g) => {
    const nomes = g.causas ?? Object.keys(causas).filter((c) => !citadas.includes(c));
    return nomes.reduce((s, c) => s + (causas[c]?.[campo] ?? 0), 0) / total;
  });
}

export const MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];
