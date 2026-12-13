import { useMemo, useState } from "react";
import { useApi } from "../api.js";
import MapaRegioes from "../componentes/MapaRegioes.jsx";
import {
  AVISOS, cor, dataCurta, dataLonga, diaDaSemana, nivel, numero, porcento, TONS, vezes,
} from "../formato.js";
import { Abas, Cabecalho, Legenda } from "../componentes/Comuns.jsx";

const VISOES = [["zonas", "Por região"], ["distritos", "Todos os distritos"]];
const TODA_A_AREA = { zona: null, municipio: null };

const horario = (instante) => `${dataCurta(instante.slice(0, 10))} às ${instante.slice(11, 16)}`;
const curto = (nome) => nome.split(" / ").at(-1);
const aMais = (r) => r.previsto - r.normal;
const comSinal = (v) => `${v >= 0.05 ? "+" : ""}${numero(Math.abs(v) < 0.05 ? 0 : v, 1)}`;

function resumoDoDia(regioes) {
  const alertas = regioes.filter((r) => r.aviso === "alerta").length;
  const atencoes = regioes.filter((r) => r.aviso === "atencao").length;
  if (alertas) return { classe: "alerta", texto: `▲ ${alertas} em alerta` };
  if (atencoes) return { classe: "atencao", texto: `● ${atencoes} em atenção` };
  return { classe: "", texto: "Sem aviso" };
}

/**
 * Regiões mostradas em cada ponto do caminho: as zonas, as partes de uma zona (distritos na
 * capital, municípios na Grande São Paulo) ou os distritos de um município.
 */
function nivelDoCaminho({ zona, municipio }, visao, superiores) {
  if (municipio) return { divisao: "distritos", contem: (n) => n.startsWith(`${municipio} / `) };
  if (zona) {
    const temMunicipios = Object.values(superiores.municipios).includes(zona);
    const divisao = temMunicipios ? "municipios" : "distritos";
    return { divisao, contem: (n) => superiores[divisao][n] === zona };
  }
  return { divisao: visao, contem: () => true };
}

/** Cor de uma parte pelas faltas acima do habitual, em relação à maior entre as mostradas. */
function escala(regioes) {
  const teto = Math.max(2, ...regioes.map(aMais));
  return (r) =>
    aMais(r) < 0.5 ? "var(--neutro)" : TONS[Math.min(4, Math.floor((5 * aMais(r)) / teto))];
}

/** O aviso e os números da região aberta. */
function Aberta({ nome, r, caminho, aoVoltar }) {
  const trilha = [["Área atendida", TODA_A_AREA], [caminho.zona, { zona: caminho.zona, municipio: null }]];
  if (caminho.municipio) trilha.push([caminho.municipio, caminho]);
  return (
    <section className={`quadro aberta ${r.aviso ?? ""}`}>
      <p className="trilha">
        {trilha.slice(0, -1).map(([texto, destino]) => (
          <button key={texto} onClick={() => aoVoltar(destino)}>‹ {texto}</button>
        ))}
      </p>
      <h2>
        {nome}: {r.aviso ? `${AVISOS[r.aviso].simbolo} ${AVISOS[r.aviso].rotulo}` : "sem cálculo"}
      </h2>
      <p>
        {numero(r.previsto)} faltas previstas, habitual de {numero(r.normal)} (
        <b>{comSinal(aMais(r))}</b>). Chance de dia ruim: {porcento(r.chance)}.
      </p>
    </section>
  );
}

export default function Proximos({ meta }) {
  const [visao, setVisao] = useState("zonas");
  const [caminho, setCaminho] = useState(TODA_A_AREA);
  const [indice, setIndice] = useState(0);
  const [escolhida, setEscolhida] = useState(null);
  const { divisao, contem } = nivelDoCaminho(caminho, visao, meta.superiores);
  const zonas = useApi("/api/previsao?divisao=zonas");
  const municipios = useApi("/api/previsao?divisao=municipios");
  const distritos = useApi("/api/previsao?divisao=distritos");
  const { dados: geojson } = useApi(`/api/regioes/${divisao}`);
  const chave = `${divisao}/${caminho.zona}/${caminho.municipio}`;
  const recorte = useMemo(
    () => geojson && { ...geojson, features: geojson.features.filter((f) => contem(f.properties.nome)) },
    [geojson, chave],
  );

  const erro = zonas.erro ?? municipios.erro ?? distritos.erro;
  if (erro) return <p className="estado">Ainda não há previsão. Rode o comando `prever`.</p>;
  const previsoes = { zonas: zonas.dados, municipios: municipios.dados, distritos: distritos.dados };
  if (!Object.values(previsoes).every(Boolean) || !recorte?.features.length) return <p className="estado">Carregando…</p>;

  const dados = previsoes.zonas;
  const dia = dados.dias[indice];
  const doDia = (d) => previsoes[d].dias[indice].regioes;
  const regioes = doDia(divisao).filter((r) => contem(r.regiao));
  const porNome = new Map(regioes.map((r) => [r.regiao, r]));
  const { minimo_ruim: minimo } = meta.limites;
  const noTopo = !caminho.zona && visao === "zonas";
  const tom = escala(regioes);
  const corDe = (r) => (noTopo ? cor(r.aviso, vezes(r.previsto, r.normal)) : tom(r));
  const ordenadas = [...regioes].sort((a, b) =>
    noTopo ? (b.chance ?? -1) - (a.chance ?? -1) : aMais(b) - aMais(a),
  );

  const abrir = (destino) => {
    setCaminho(destino);
    setEscolhida(null);
  };
  const distritosDe = (municipio) => Object.keys(meta.superiores.distritos).filter((n) => n.startsWith(`${municipio} / `));
  const escolher = (nome) => {
    if (noTopo) abrir({ zona: nome, municipio: null });
    else if (divisao === "municipios" && distritosDe(nome).length > 1) abrir({ ...caminho, municipio: nome });
    else setEscolhida(nome);
  };
  // Partes em alerta dentro de uma zona que, inteira, não está em alerta.
  const alertasDentro = (zona) =>
    doDia("distritos").filter((r) => r.aviso === "alerta" && meta.superiores.distritos[r.regiao] === zona);

  const dica = (nome) => {
    const r = porNome.get(nome);
    if (!r) return nome;
    return (
      <>
        <b>{nome}</b>
        <span>{numero(r.previsto, 1)} faltas previstas, habitual de {numero(r.normal, 1)}</span>
        <span>Chance de dia ruim: {porcento(r.chance)}</span>
        <span>Rajada {numero(r.rajada)} km/h, chuva {numero(r.chuva, 1)} mm</span>
      </>
    );
  };

  const aberta = caminho.municipio ?? caminho.zona;
  const dadosDaAberta =
    aberta && doDia(caminho.municipio ? "municipios" : "zonas").find((r) => r.regiao === aberta);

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

      {aberta && <Aberta nome={aberta} r={dadosDaAberta} caminho={caminho} aoVoltar={abrir} />}

      <div className="colunas">
        <section className="quadro">
          {!aberta && <Abas opcoes={VISOES} atual={visao} aoMudar={(v) => { setVisao(v); setEscolhida(null); }} />}
          <MapaRegioes
            key={chave}
            geojson={recorte}
            corDe={(n) => (porNome.has(n) ? corDe(porNome.get(n)) : "var(--sem-calculo)")}
            rotuloDe={(n) => {
              const r = porNome.get(n);
              if (!r) return "";
              return noTopo ? `${numero(vezes(r.previsto, r.normal), 1)}×` : comSinal(aMais(r));
            }}
            dicaDe={dica}
            selecionada={escolhida}
            aoEscolher={escolher}
          />
          {noTopo ? (
            <Legenda />
          ) : (
            <ul className="legenda">
              <li><i style={{ background: "var(--neutro)" }} />Sem faltas a mais</li>
              <li>Menos</li>
              {TONS.map((t) => <li key={t}><i style={{ background: t }} /></li>)}
              <li>Mais faltas acima do habitual</li>
            </ul>
          )}
        </section>

        <aside>
          <section className="quadro">
            <div className="lista-titulos">
              <span>Região</span>
              {noTopo ? (
                <><span>Rajada</span><span>Chuva</span><span>Nível</span></>
              ) : (
                <><span>Previsto</span><span>Habitual</span><span>A mais</span></>
              )}
            </div>
            <ol className="lista">
              {ordenadas.map((r) => {
                const dentro = noTopo && r.aviso !== "alerta" ? alertasDentro(r.regiao) : [];
                return (
                  <li key={r.regiao}>
                    <button aria-current={r.regiao === escolhida} onClick={() => escolher(r.regiao)}
                      className={noTopo && r.aviso === "sem_aviso" ? "quieta" : ""}>
                      <i style={{ background: corDe(r) }} />
                      <span>
                        {curto(r.regiao)}
                        {noTopo && (
                          <small>
                            {r.aviso ? `${AVISOS[r.aviso].simbolo} ${AVISOS[r.aviso].rotulo}` : "–"}
                            {dentro.length > 0 && ` · alerta em ${dentro.map((d) => curto(d.regiao)).join(", ")}`}
                          </small>
                        )}
                        {!noTopo && r.aviso === "alerta" && <small>▲ alerta também sozinho</small>}
                      </span>
                      {noTopo ? (
                        <>
                          <em>{numero(r.rajada)} km/h</em>
                          <em>{numero(r.chuva, 1)} mm</em>
                          <b>{nivel(r.previsto, r.normal, minimo)}</b>
                        </>
                      ) : (
                        <>
                          <em>{numero(r.previsto, 1)}</em>
                          <em>{numero(r.normal, 1)}</em>
                          <b>{comSinal(aMais(r))}</b>
                        </>
                      )}
                    </button>
                  </li>
                );
              })}
            </ol>
          </section>
        </aside>
      </div>
      <p className="nota">
        {noTopo
          ? "O aviso vale para a região inteira. Clique em uma região para ver onde as faltas devem se concentrar. "
          : "A cor mostra as faltas previstas acima do habitual em cada parte. O aviso é dado para a região inteira, e uma parte pequena raramente atinge sozinha o limite de dia ruim. "}
        Faltas conhecidas até {dataCurta(dados.faltas_ate)}, a última data publicada pela ANEEL nos
        dados usados. Os acertos exibidos em "Acertos e limites" foram medidos com faltas conhecidas
        até a antevéspera. Nível é o previsto sobre o habitual; abaixo de {minimo} faltas previstas,
        aparece o número de faltas.
      </p>
    </div>
  );
}
