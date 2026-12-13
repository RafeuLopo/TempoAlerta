import { useState } from "react";
import { useApi } from "../api.js";
import MapaRegioes from "../componentes/MapaRegioes.jsx";
import {
  AVISOS, cor, dataCurta, dataLonga, diaDaSemana, nivel, numero, porcento, vezes,
} from "../formato.js";
import { Abas, Cabecalho, Legenda, opcoesDeDivisao } from "../componentes/Comuns.jsx";

const horario = (instante) => `${dataCurta(instante.slice(0, 10))} às ${instante.slice(11, 16)}`;

function resumoDoDia(regioes) {
  const alertas = regioes.filter((r) => r.aviso === "alerta").length;
  const atencoes = regioes.filter((r) => r.aviso === "atencao").length;
  if (alertas) return { classe: "alerta", texto: `▲ ${alertas} em alerta` };
  if (atencoes) return { classe: "atencao", texto: `● ${atencoes} em atenção` };
  return { classe: "", texto: "Sem aviso" };
}

export default function Proximos({ meta }) {
  const [divisao, setDivisao] = useState("zonas");
  const [indice, setIndice] = useState(0);
  const [escolhida, setEscolhida] = useState(null);
  const { dados, erro } = useApi(`/api/previsao?divisao=${divisao}`);
  const { dados: geojson } = useApi(`/api/regioes/${divisao}`);

  if (erro) return <p className="estado">Ainda não há previsão. Rode o comando `prever`.</p>;
  if (!dados || !geojson) return <p className="estado">Carregando…</p>;

  const dia = dados.dias[indice];
  const porNome = new Map(dia.regioes.map((r) => [r.regiao, r]));
  const { minimo_ruim: minimo } = meta.limites;
  const ordenadas = [...dia.regioes].sort((a, b) => (b.chance ?? -1) - (a.chance ?? -1));
  const razao = (nome) => {
    const r = porNome.get(nome);
    return r ? vezes(r.previsto, r.normal) : null;
  };
  const dica = (nome) => {
    const r = porNome.get(nome);
    if (!r) return nome;
    return (
      <>
        <b>{nome}</b>
        <span>{numero(r.previsto)} faltas previstas, habitual de {numero(r.normal, 1)}</span>
        <span>Chance de dia ruim: {porcento(r.chance)}</span>
        <span>Rajada {numero(r.rajada)} km/h, chuva {numero(r.chuva, 1)} mm</span>
      </>
    );
  };

  return (
    <div className="pagina-mapa">
      <Cabecalho
        titulo="Próximos dias"
        resumo={`${dataLonga(dia.data)} · emitida em ${horario(dados.emitida_em)}`}
      />

      <div className="semana">
        {dados.dias.map((d, i) => {
          const { classe, texto } = resumoDoDia(d.regioes);
          return (
            <button key={d.data} aria-current={i === indice} onClick={() => setIndice(i)}>
              <span className="quando">
                {diaDaSemana(d.data)} {d.data.slice(8)}/{d.data.slice(5, 7)}
              </span>
              <span className={`estado-dia ${classe}`}>{texto}</span>
            </button>
          );
        })}
      </div>

      <div className="colunas">
        <section className="quadro">
          <Abas opcoes={opcoesDeDivisao(meta)} atual={divisao} aoMudar={setDivisao} />
          <MapaRegioes
            geojson={geojson}
            corDe={(n) => cor(porNome.get(n)?.aviso, razao(n))}
            rotuloDe={(n) => (porNome.has(n) ? `${numero(razao(n), 1)}×` : "")}
            dicaDe={dica}
            selecionada={escolhida}
            aoEscolher={setEscolhida}
          />
          <Legenda />
        </section>

        <aside>
          <section className="quadro">
            <div className="lista-titulos">
              <span>Região</span><span>Rajada</span><span>Chuva</span><span>Nível</span>
            </div>
            <ol className="lista">
              {ordenadas.map((r) => (
                <li key={r.regiao}>
                  <button aria-current={r.regiao === escolhida} onClick={() => setEscolhida(r.regiao)}
                    className={r.aviso === "sem_aviso" ? "quieta" : ""}>
                    <i style={{ background: cor(r.aviso, razao(r.regiao)) }} />
                    <span>
                      {r.regiao}
                      <small>{r.aviso ? `${AVISOS[r.aviso].simbolo} ${AVISOS[r.aviso].rotulo}` : "–"}</small>
                    </span>
                    <em>{numero(r.rajada)} km/h</em>
                    <em>{numero(r.chuva, 1)} mm</em>
                    <b>{nivel(r.previsto, r.normal, minimo)}</b>
                  </button>
                </li>
              ))}
            </ol>
          </section>
        </aside>
      </div>
      <p className="nota">
        Faltas conhecidas até {dataCurta(dados.faltas_ate)}, a última data publicada pela ANEEL nos
        dados usados. Os acertos exibidos em "Acertos e limites" foram medidos com faltas conhecidas
        até a antevéspera. Nível é o previsto sobre o habitual; abaixo de {minimo} faltas previstas,
        aparece o número de faltas.
      </p>
    </div>
  );
}
