import { useState } from "react";
import { useApi } from "../api.js";
import { Abas, Barras, Cabecalho } from "../componentes/Comuns.jsx";
import { porcento } from "../formato.js";

const DIVISOES = [
  ["zonas", "Zonas e sub-regiões"],
  ["sub_regioes", "Sub-regiões"],
  ["municipios", "Municípios"],
  ["distritos", "Distritos"],
];
// Medido com `avaliar-antecedencia` sobre 2026.
const ANTECEDENCIA = [
  ["Zonas e sub-regiões", 0.42, 0.4, 0.38],
  ["Sub-regiões", 0.43, 0.32, 0.3],
  ["Municípios", 0.37, 0.35, 0.34],
  ["Distritos", 0.38, 0.37, 0.36],
];

export default function Acertos() {
  const [divisao, setDivisao] = useState("zonas");
  const { dados: metricas } = useApi("/api/metricas");
  if (!metricas) return <p className="estado">Carregando…</p>;
  const linhas = metricas.filter((m) => m.nivel === divisao).sort((a, b) => a.ano_teste - b.ano_teste);

  return (
    <>
      <Cabecalho titulo="Acertos e limites" resumo="O modelo comparado a olhar só a rajada de vento e ao acaso, ano a ano." />
      <Abas opcoes={DIVISOES} atual={divisao} aoMudar={setDivisao} />
      <div className="par">
        {linhas.map((m) => (
          <section className="quadro" key={m.ano_teste}>
            <h2>{m.ano_teste}{m.ano_teste === 2026 && " (janeiro a setembro)"}</h2>
            <Barras
              formatar={porcento}
              itens={[
                { nome: "Modelo", valor: m.acerto_modelo },
                { nome: "Só a rajada de vento", valor: m.acerto_rajada, cor: "var(--registrado)" },
                { nome: "Ao acaso", valor: m.frequencia_dias_ruins, cor: "var(--tinta-2)" },
              ]}
            />
          </section>
        ))}
      </div>
      <p className="nota">
        Acerto é a fração dos alertas que se confirmam quando há tantos alertas quantos dias ruins.
        Cada ano é previsto por um modelo treinado só com os anteriores.
      </p>

      <section className="quadro">
        <h2>Com mais antecedência (2026)</h2>
        <table>
          <thead><tr><th>Divisão</th><th>1 dia</th><th>2 dias</th><th>3 dias</th></tr></thead>
          <tbody>
            {ANTECEDENCIA.map(([nome, ...v]) => (
              <tr key={nome}><td>{nome}</td>{v.map((x, i) => <td key={i}>{porcento(x)}</td>)}</tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="quadro texto">
        <h2>Limites</h2>
        <ul>
          <li>Em zonas, cerca de metade dos alertas não se confirma.</li>
          <li>Nos dias ruins, o previsto em zonas fica entre 75% e 85% do registrado.</li>
          <li>As sub-regiões têm poucos dias ruins em 2026, e o acerto delas oscila mais.</li>
          <li>As entradas foram escolhidas olhando 2023 a 2026; o teste sem essa influência são os meses posteriores a setembro de 2026.</li>
          <li>O modelo usa as faltas recentes, e os dados públicos da ANEEL chegam com mais de um mês de atraso. Num produto, elas viriam da própria distribuidora.</li>
        </ul>
      </section>
    </>
  );
}
