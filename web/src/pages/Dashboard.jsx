import { useState } from "react";
import { useApi } from "../api.js";
import { Abas, Barras, Cabecalho, Indicadores, opcoesDeDivisao } from "../componentes/Comuns.jsx";
import GraficoLinhas from "../componentes/GraficoLinhas.jsx";
import { cor, dataCurta, numero, porcento, vezes } from "../formato.js";

const CAUSAS = {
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
const CLIMATICAS = ["VEGETACAO", "VENTO", "DESCARGA_ATMOSFERICA", "OUTRO_MEIO_AMBIENTE"];
const MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];
const corDaCausa = (c) => (CLIMATICAS.includes(c) ? "var(--alerta-1)" : "var(--previsto)");

function agrupar(linhas, chave) {
  const grupos = new Map();
  for (const l of linhas) {
    const g = grupos.get(l[chave]) ?? { ocorrencias: 0, registros: 0, minutos: 0 };
    g.ocorrencias += l.Ocorrencias;
    g.registros += l.Registros;
    g.minutos += l.DuracaoMin;
    grupos.set(l[chave], g);
  }
  return grupos;
}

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

export default function Dashboard({ meta }) {
  const [divisao, setDivisao] = useState("zonas");
  const [escolhida, setEscolhida] = useState("Zona Sul");
  const [ano, setAno] = useState("2025");
  const nomes = meta.divisoes.find((d) => d.id === divisao).regioes;
  const regiao = nomes.includes(escolhida) ? escolhida : nomes[0];
  const anos = [...new Set(meta.datas.map((d) => d.slice(0, 4)))];
  const doAno = meta.datas.filter((d) => d.startsWith(ano));
  const q = encodeURIComponent(regiao);
  const { dados: serie } = useApi(`/api/series/${divisao}?regiao=${q}&de=${doAno[0]}&ate=${doAno.at(-1)}`);
  const { dados: historico } = useApi(`/api/historico/${divisao}?regiao=${q}`);

  const filtros = (
    <>
      <Cabecalho titulo="Dashboard" resumo={`${regiao} · ${ano}${ano === "2026" ? " (janeiro a setembro)" : ""}`}>
        <select value={regiao} onChange={(e) => setEscolhida(e.target.value)} aria-label="Região">
          {nomes.map((n) => <option key={n}>{n}</option>)}
        </select>
        <select value={ano} onChange={(e) => setAno(e.target.value)} aria-label="Ano">
          {anos.map((a) => <option key={a}>{a}</option>)}
        </select>
      </Cabecalho>
      <Abas opcoes={opcoesDeDivisao(meta)} atual={divisao} aoMudar={setDivisao} />
    </>
  );
  if (!serie || !historico) return <>{filtros}<p className="estado">Carregando…</p></>;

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

  const doPeriodo = historico.filter((l) => String(l.Ano) === ano);
  const causas = [...agrupar(doPeriodo, "GrupoCausa")];
  const meses = agrupar(doPeriodo, "Mes");
  const porAno = [...agrupar(historico, "Ano")].sort((a, b) => a[0] - b[0]);

  return (
    <>
      {filtros}
      <Indicadores
        itens={[
          { titulo: "Dias ruins", valor: numero(ruins.length), nota: `de ${serie.datas.length} dias` },
          {
            titulo: "Alertas emitidos", valor: temChance ? numero(alertas.length) : "–",
            nota: temChance ? `${certos} confirmados` : "sem chance calculada em 2023",
          },
          {
            titulo: "Alertas confirmados", valor: alertas.length ? porcento(certos / alertas.length) : "–",
            nota: "dos emitidos",
          },
          {
            titulo: "Dias ruins avisados", valor: temChance && ruins.length ? porcento(certos / ruins.length) : "–",
            nota: "tiveram alerta",
          },
          { titulo: "Erro médio", valor: numero(erro, 1), nota: "faltas por dia" },
        ]}
      />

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

      <section className="quadro">
        <h2>Calendário de avisos</h2>
        <div className="rolagem-lateral"><Calendario serie={serie} ruim={ruim} /></div>
        <p className="nota">Cor: aviso emitido. Contorno escuro: o dia foi ruim. Passe o mouse para os números.</p>
      </section>

      <h2 className="secao">Histórico de interrupções</h2>
      <div className="par">
        <section className="quadro">
          <h2>Ocorrências por causa, {ano}</h2>
          <Barras
            itens={[...causas]
              .sort((a, b) => b[1].ocorrencias - a[1].ocorrencias)
              .map(([c, g]) => ({ nome: CAUSAS[c] ?? c, valor: g.ocorrencias, cor: corDaCausa(c) }))}
          />
          <p className="nota">Em laranja, as causas ligadas ao tempo.</p>
        </section>
        <section className="quadro">
          <h2>Duração média por causa, {ano}</h2>
          <Barras
            formatar={(v) => `${numero(v, 1)} h`}
            itens={causas
              .map(([c, g]) => ({ nome: CAUSAS[c] ?? c, valor: g.minutos / g.registros / 60, cor: corDaCausa(c) }))
              .sort((a, b) => b.valor - a.valor)}
          />
        </section>
        <section className="quadro">
          <h2>Ocorrências por mês, {ano}</h2>
          <Barras
            itens={MESES.map((nome, i) => ({ nome, valor: meses.get(i + 1)?.ocorrencias ?? 0 }))
              .filter((m) => m.valor > 0)}
          />
        </section>
        <section className="quadro">
          <h2>Ocorrências por ano</h2>
          <Barras
            itens={porAno.map(([a, g]) => ({ nome: a === 2026 ? "2026 (até set.)" : String(a), valor: g.ocorrencias }))}
          />
        </section>
      </div>
      {divisao === "distritos" && (
        <p className="nota">
          Onde o distrito divide um conjunto de consumidores com vizinhos, os números são estimativas
          proporcionais aos endereços.
        </p>
      )}
    </>
  );
}
