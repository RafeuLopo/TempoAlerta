import { useMemo, useState } from "react";
import { useApi } from "../api.js";
import { AVISOS, cor, nivel, numero, TONS, vezes } from "../formato.js";
import { Abas } from "./Comuns.jsx";

const VISOES = [["zonas", "Por região"], ["distritos", "Todos os distritos"]];
const TODA_A_AREA = { zona: null, municipio: null };

export const curto = (nome) => nome.split(" / ").at(-1);
export const comSinal = (v) => `${v >= 0.05 ? "+" : ""}${numero(Math.abs(v) < 0.05 ? 0 : v, 1)}`;
export const rotuloDoAviso = (aviso) =>
  aviso ? `${AVISOS[aviso].simbolo} ${AVISOS[aviso].rotulo}` : "sem cálculo";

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

/**
 * Navegação da área para as partes de cada região. No topo, clicar em uma zona a abre; abaixo,
 * clicar em um município com mais de um distrito o abre e, nas demais partes, as seleciona.
 */
export function useHierarquia(superiores) {
  const [visao, setVisao] = useState("zonas");
  const [caminho, setCaminho] = useState(TODA_A_AREA);
  const [escolhida, setEscolhida] = useState(null);
  const { divisao, contem } = nivelDoCaminho(caminho, visao, superiores);
  const chave = `${divisao}/${caminho.zona}/${caminho.municipio}`;
  const { dados: geojson } = useApi(`/api/regioes/${divisao}`);
  const recorte = useMemo(
    () => geojson && { ...geojson, features: geojson.features.filter((f) => contem(f.properties.nome)) },
    [geojson, chave],
  );
  const noTopo = !caminho.zona && visao === "zonas";

  const abrir = (destino) => {
    setCaminho(destino);
    setEscolhida(null);
  };
  const mudarVisao = (v) => {
    setVisao(v);
    setEscolhida(null);
  };
  const escolher = (nome) => {
    const distritos = Object.keys(superiores.distritos).filter((n) => n.startsWith(`${nome} / `));
    if (noTopo) abrir({ zona: nome, municipio: null });
    else if (divisao === "municipios" && distritos.length > 1) abrir({ ...caminho, municipio: nome });
    else setEscolhida(nome);
  };

  return {
    superiores, visao, caminho, divisao, contem, chave, noTopo, escolhida,
    abrir, mudarVisao, escolher,
    aberta: caminho.municipio ?? caminho.zona,
    divisaoDaAberta: caminho.municipio ? "municipios" : "zonas",
    recorte: recorte?.features.length ? recorte : null,
  };
}

/** Cor das faltas acima do habitual, em relação ao maior excesso entre as partes mostradas. */
export function escalaDeExcesso(excessos) {
  const teto = Math.max(2, ...excessos);
  return (v) => (v < 0.5 ? "var(--neutro)" : TONS[Math.min(4, Math.floor((5 * v) / teto))]);
}

export function LegendaDePartes() {
  return (
    <ul className="legenda">
      <li><i style={{ background: "var(--neutro)" }} />Sem faltas a mais</li>
      <li>Menos</li>
      {TONS.map((t) => <li key={t}><i style={{ background: t }} /></li>)}
      <li>Mais faltas acima do habitual</li>
      <li><i className="em-alerta" />Contorno: em alerta pelo próprio habitual</li>
    </ul>
  );
}

export function AbasDeVisao({ h }) {
  return h.aberta ? null : <Abas opcoes={VISOES} atual={h.visao} aoMudar={h.mudarVisao} />;
}

/** A região aberta, com o caminho de volta. */
export function Aberta({ h, aviso, children }) {
  if (!h.aberta) return null;
  const { zona, municipio } = h.caminho;
  const voltas = [["Área atendida", TODA_A_AREA]];
  if (municipio) voltas.push([zona, { zona, municipio: null }]);
  return (
    <section className={`quadro aberta ${aviso ?? ""}`}>
      <p className="trilha">
        {voltas.map(([texto, destino]) => (
          <button key={texto} onClick={() => h.abrir(destino)}>‹ {texto}</button>
        ))}
      </p>
      <h2>{h.aberta}: {rotuloDoAviso(aviso)}</h2>
      {children}
    </section>
  );
}

/**
 * Lista das regiões do topo, com o aviso de cada uma. `distritos` traz a previsão do dia por
 * distrito, para nomear os que estão em alerta dentro de uma zona que não está.
 */
export function ListaDeRegioes({ h, regioes, distritos, minimo }) {
  return (
    <>
      <div className="lista-titulos">
        <span>Região</span><span>Rajada</span><span>Chuva</span><span>Nível</span>
      </div>
      <ol className="lista">
        {regioes.map((r) => {
          const dentro = r.aviso === "alerta" ? [] : distritos.filter(
            (d) => d.aviso === "alerta" && h.superiores.distritos[d.regiao] === r.regiao,
          );
          return (
            <li key={r.regiao}>
              <button onClick={() => h.escolher(r.regiao)} className={r.aviso === "sem_aviso" ? "quieta" : ""}>
                <i style={{ background: cor(r.aviso, vezes(r.previsto, r.normal)) }} />
                <span>
                  {r.regiao}
                  <small>
                    {r.aviso ? rotuloDoAviso(r.aviso) : "–"}
                    {dentro.length > 0 && ` · alerta em ${dentro.map((d) => curto(d.regiao)).join(", ")}`}
                  </small>
                </span>
                <em>{numero(r.rajada)} km/h</em>
                <em>{numero(r.chuva, 1)} mm</em>
                <b>{nivel(r.previsto, r.normal, minimo)}</b>
              </button>
            </li>
          );
        })}
      </ol>
    </>
  );
}

/** Lista das partes de uma região: as em alerta primeiro e, depois, pelas faltas a mais. */
export function ListaDePartes({ h, partes, tom }) {
  return (
    <>
      <div className="lista-titulos">
        <span>Região</span><span>Previsto</span><span>Habitual</span><span>A mais</span>
      </div>
      <ol className="lista">
        {[...partes].sort(
          (a, b) =>
            (b.aviso === "alerta") - (a.aviso === "alerta") ||
            b.previsto - b.normal - (a.previsto - a.normal),
        ).map((r) => (
          <li key={r.regiao}>
            <button aria-current={r.regiao === h.escolhida} onClick={() => h.escolher(r.regiao)}>
              <i style={{ background: tom(r.previsto - r.normal) }} />
              <span>
                {curto(r.regiao)}
                {r.aviso === "alerta" && (
                  <small className="em-alerta">▲ Alerta: {numero(vezes(r.previsto, r.normal), 1)}× o habitual</small>
                )}
              </span>
              <em>{numero(r.previsto, 1)}</em>
              <em>{numero(r.normal, 1)}</em>
              <b>{comSinal(r.previsto - r.normal)}</b>
            </button>
          </li>
        ))}
      </ol>
    </>
  );
}
