import { Cabecalho } from "../componentes/Comuns.jsx";

const REPOSITORIO = "https://github.com/RafeuLopo/TempoAlerta_2024";
const VERSOES = [
  ["Período de treino", "2023 a meados de 2024", "2020 em diante"],
  ["Área", "três distritos", "24 municípios, 143 conjuntos"],
  ["Clima no treino", "medições de três estações", "previsões ECMWF e GFS em toda a área"],
  ["Modelo", "RandomForest, faixas de interrupções", "LightGBM, faltas por dia e região"],
  ["Interface", "Streamlit, PowerBI e Flask", "React e FastAPI"],
  ["Armazenamento", "Azure Blob Storage", "Parquet locais e DuckDB"],
];

export default function Sobre() {
  return (
    <>
      <Cabecalho titulo="Sobre" resumo="De um projeto acadêmico a uma reconstrução com dados públicos." />
      <section className="quadro texto">
        <p>
          A primeira versão nasceu em 2024 no Enterprise Challenge da FIAP com a Minsait. A versão 2
          refaz o projeto do zero, só com dados públicos e execução local, para mostrar o que dá para
          prever sobre faltas de energia a partir do tempo.
        </p>
        <p><a href={REPOSITORIO}>Código no GitHub</a></p>
      </section>
      <section className="quadro">
        <h2>Versão 1 e versão 2</h2>
        <table className="de-texto">
          <thead><tr><th>Aspecto</th><th>Versão 1 (2024)</th><th>Versão 2 (2026)</th></tr></thead>
          <tbody>
            {VERSOES.map((l) => <tr key={l[0]}>{l.map((c, i) => <td key={i}>{c}</td>)}</tr>)}
          </tbody>
        </table>
      </section>
    </>
  );
}
