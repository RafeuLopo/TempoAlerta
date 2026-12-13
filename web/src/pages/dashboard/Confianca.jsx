import { useApi } from "../../api.js";
import { Indicadores } from "../../componentes/Comuns.jsx";
import GraficoLinhas from "../../componentes/GraficoLinhas.jsx";
import { cor, dataCurta, numero, porcento, vezes } from "../../formato.js";
import { MESES } from "./causas.js";

function Calendario({ serie, ruim }) {
  const deslocamento = new Date(`${serie.datas[0]}T12:00`).getDay();
  return (
    <svg className="calendario" viewBox="0 -12 660 98" role="img" aria-label="Calendário de avisos">
      {serie.datas.map((d, i) =>
        d.endsWith("-01") ? (
          <text key={d} x={Math.floor((i + deslocamento) / 7) * 11.8 + 26} y="-4">
            {MESES[Number(d.slice(5, 7)) - 1]}
          </text>
        ) : null,
      )}
      {["dom", "ter", "qui", "sáb"].map((d, i) => (
        <text key={d} x="0" y={i * 24 + 9}>{d}</text>
      ))}
      {serie.datas.map((d, i) => {
        const p = i + deslocamento;
        return (
          <rect key={d} x={Math.floor(p / 7) * 11.8 + 26} y={(p % 7) * 12} width="10" height="10" rx="2"
            fill={cor(serie.aviso[i], vezes(serie.previsto[i], serie.normal[i]))}
            className={ruim(i) ? "dia-ruim" : ""}>
            <title>
              {`${dataCurta(d)}: previsto ${numero(serie.previsto[i])}, registrado ${numero(serie.observado[i])} (habitual ${numero(serie.normal[i])})`}
            </title>
          </rect>
        );
      })}
    </svg>
  );
}

export default function Confianca({ meta, divisao, regiao, ano }) {
  const doAno = meta.datas.filter((d) => d.startsWith(ano));
  const { dados: serie } = useApi(
    `/api/series/${divisao}?regiao=${encodeURIComponent(regiao)}&de=${doAno[0]}&ate=${doAno.at(-1)}`,
  );
  if (!serie) return <p className="estado">Carregando…</p>;

  const { limites } = meta;
  const ruim = (i) =>
    serie.normal[i] != null &&
    serie.observado[i] >= limites.fator_ruim * serie.normal[i] &&
    serie.observado[i] >= limites.minimo_ruim;
  const indices = serie.datas.map((_, i) => i);
  const ruins = indices.filter(ruim);
  const alertas = indices.filter((i) => serie.aviso[i] === "alerta");
  const certos = alertas.filter(ruim).length;
  const temChance = serie.chance.some((c) => c != null);
  const erro = indices.reduce((s, i) => s + Math.abs(serie.previsto[i] - serie.observado[i]), 0) / indices.length;

  return (
    <>
      <Indicadores
        itens={[
          {
            titulo: "Alertas confirmados", valor: alertas.length ? porcento(certos / alertas.length) : "–",
            nota: temChance ? `${certos} de ${alertas.length} emitidos` : "sem chance calculada em 2023",
          },
          {
            titulo: "Dias ruins avisados", valor: temChance && ruins.length ? porcento(certos / ruins.length) : "–",
            nota: "tiveram alerta",
          },
          { titulo: "Dias ruins", valor: numero(ruins.length), nota: `de ${serie.datas.length} dias` },
          { titulo: "Erro médio", valor: numero(erro, 1), nota: "faltas por dia" },
        ]}
      />

      <section className="quadro">
        <h2>Calendário de avisos</h2>
        <div className="rolagem-lateral"><Calendario serie={serie} ruim={ruim} /></div>
        <p className="nota">Cor: aviso emitido. Contorno escuro: o dia foi ruim. Passe o mouse para os números.</p>
      </section>

      <section className="quadro">
        <h2>Previsto e registrado por dia</h2>
        <GraficoLinhas
          largura={window.innerWidth < 900 ? 420 : 1100}
          datas={serie.datas}
          series={[
            { nome: "Previsto", cor: "var(--previsto)", valores: serie.previsto },
            { nome: "Registrado", cor: "var(--registrado)", valores: serie.observado },
          ]}
        />
      </section>
    </>
  );
}
