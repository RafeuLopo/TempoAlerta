import { Link } from "react-router-dom";
import { useApi } from "../api.js";
import { Legenda } from "../componentes/Comuns.jsx";
import GraficoLinhas from "../componentes/GraficoLinhas.jsx";
import MapaRegioes from "../componentes/MapaRegioes.jsx";
import { cor, dataLonga, numero, vezes } from "../formato.js";

/** O dia com mais faltas em relação ao habitual, contado em três passos. */
function Temporal({ meta, temporal }) {
  const i = meta.datas.indexOf(temporal.data);
  const de = meta.datas[Math.max(0, i - 14)];
  const ate = meta.datas[Math.min(meta.datas.length - 1, i + 14)];
  const area = meta.divisoes.find((d) => d.id === "area").regioes[0];
  const { dados: serie } = useApi(`/api/series/area?regiao=${encodeURIComponent(area)}&de=${de}&ate=${ate}`);
  const { dados: dia } = useApi(`/api/dias/${temporal.data}?divisao=zonas`);
  const { dados: geojson } = useApi("/api/regioes/zonas");
  if (!serie || !dia || !geojson) return null;
  const porNome = new Map(dia.regioes.map((r) => [r.regiao, r]));
  const emAlerta = dia.regioes.filter((r) => r.aviso === "alerta").length;
  const razao = (n) => vezes(porNome.get(n)?.previsto, porNome.get(n)?.normal);
  const previu = vezes(temporal.previsto, temporal.normal);
  const houve = vezes(temporal.observado, temporal.normal);

  return (
    <>
      <h2 className="secao">Um temporal real: {dataLonga(temporal.data)}</h2>
      <div className="par">
        <section className="quadro">
          <h2>1. O mapa do dia marcava alerta</h2>
          <p className="resumo">
            {emAlerta} de {dia.regioes.length} regiões em alerta, com o modelo conhecendo as faltas só
            até a antevéspera.
          </p>
          <MapaRegioes geojson={geojson} corDe={(n) => cor(porNome.get(n)?.aviso, razao(n))}
            rotuloDe={(n) => `${numero(razao(n), 1)}×`} dicaDe={(n) => n} />
          <Legenda />
        </section>
        <section className="quadro">
          <h2>2. No dia, as faltas dispararam</h2>
          <p className="resumo">
            Rajadas de {numero(temporal.rajada)} km/h e {numero(temporal.observado)} faltas registradas,{" "}
            {numero(houve, 1)}× o habitual.
          </p>
          <GraficoLinhas
            datas={serie.datas}
            marcada={temporal.data}
            series={[
              { nome: "Previsto", cor: "var(--previsto)", valores: serie.previsto },
              { nome: "Registrado", cor: "var(--registrado)", valores: serie.observado },
            ]}
          />
          <h2 className="secao">3. O tamanho foi subestimado</h2>
          <p className="resumo">
            O modelo previu {numero(temporal.previsto)} faltas, {numero(previu, 1)}× o habitual: indicou
            um dia ruim, mas não o quanto. É o limite mais importante a ter em mente.
          </p>
          <Link className="botao" to={`/mapa?data=${temporal.data}`}>Abrir o dia no mapa</Link>
        </section>
      </div>
    </>
  );
}

export default function Inicio({ meta }) {
  const { dados: destaques } = useApi("/api/destaques?quantos=1");
  return (
    <>
      <section className="abertura">
        <h1>Onde vai faltar luz quando o tempo virar?</h1>
        <p>
          O Tempo &amp; Alerta prevê, por região, os dias com muitas interrupções de energia na área
          da Enel SP, a partir da previsão do tempo e do histórico de faltas.
        </p>
        <div>
          <Link className="botao principal" to="/mapa">Ver o mapa do dia</Link>
          <Link className="botao" to="/cenario">Testar um cenário</Link>
          <Link className="botao" to="/como-funciona">Como funciona</Link>
        </div>
      </section>
      {destaques && <Temporal meta={meta} temporal={destaques[0]} />}
      <p className="nota">
        Projeto demonstrativo com dados públicos. As previsões são retroativas e não servem para
        decisões operacionais.
      </p>
    </>
  );
}
