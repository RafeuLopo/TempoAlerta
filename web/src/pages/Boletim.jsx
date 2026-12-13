import { useSearchParams } from "react-router-dom";
import { useApi } from "../api.js";
import { Cabecalho, Legenda, SeletorData } from "../componentes/Comuns.jsx";
import MapaRegioes from "../componentes/MapaRegioes.jsx";
import {
  Aberta, comSinal, escalaDeExcesso, LegendaDePartes, ListaDePartes, useHierarquia,
} from "../componentes/Hierarquia.jsx";
import { cor, dataLonga, numero, porcento, vezes } from "../formato.js";

const lista = (nomes) =>
  nomes.length < 2 ? nomes.join("") : `${nomes.slice(0, -1).join(", ")} e ${nomes.at(-1)}`;
const quantas = (n) => `${n} ${n > 1 ? "regiões" : "região"}`;

export default function Boletim({ meta }) {
  const [busca, setBusca] = useSearchParams();
  const data = meta.datas.includes(busca.get("data")) ? busca.get("data") : "2025-12-10";
  const { dados: dia } = useApi(`/api/dias/${data}?divisao=zonas`);
  const { dados: daArea } = useApi(`/api/dias/${data}?divisao=area`);
  const { dados: dosMunicipios } = useApi(`/api/dias/${data}?divisao=municipios`);
  const { dados: dosDistritos } = useApi(`/api/dias/${data}?divisao=distritos`);
  const h = useHierarquia(meta.superiores);
  const porDivisao = { zonas: dia, municipios: dosMunicipios, distritos: dosDistritos };
  if (!Object.values(porDivisao).every(Boolean) || !daArea || !h.recorte) {
    return <p className="estado">Carregando…</p>;
  }

  const area = daArea.regioes[0];
  const porNome = new Map(dia.regioes.map((r) => [r.regiao, r]));
  const razao = (n) => vezes(porNome.get(n)?.previsto, porNome.get(n)?.normal);
  const ordenar = (regioes) => [...regioes].sort((a, b) => razao(b.regiao) - razao(a.regiao));
  const alerta = ordenar(dia.regioes.filter((r) => r.aviso === "alerta"));
  const atencao = ordenar(dia.regioes.filter((r) => r.aviso === "atencao"));
  const demais = ordenar(dia.regioes.filter((r) => r.aviso !== "alerta" && r.aviso !== "atencao"));
  const semChance = dia.regioes.every((r) => r.aviso == null);
  const partes = porDivisao[h.divisao].regioes.filter((r) => h.contem(r.regiao));
  const parte = new Map(partes.map((r) => [r.regiao, r]));
  const tom = escalaDeExcesso(partes.map((r) => r.previsto - r.normal));
  const aberta = h.aberta && porDivisao[h.divisaoDaAberta].regioes.find((r) => r.regiao === h.aberta);

  let titulo = "Dia sem avisos";
  if (semChance) titulo = "Previsão sem aviso calculado";
  else if (alerta.length === dia.regioes.length) titulo = "Alerta em toda a área";
  else if (alerta.length) titulo = `Alerta em ${quantas(alerta.length)}`;
  else if (atencao.length) titulo = `Atenção em ${quantas(atencao.length)}`;

  const grupo = (nome, regioes) =>
    regioes.length > 0 && (
      <>
        <h2>{nome}</h2>
        <ul className="avisos">
          {regioes.map((r) => (
            <li key={r.regiao} className={r.aviso ?? ""}>
              <div>
                <b>{r.regiao}</b>
                <span>
                  Cerca de {numero(r.previsto)} faltas de energia, {numero(razao(r.regiao), 1)}× o habitual.
                  {r.chance != null && ` Chance de dia ruim: ${porcento(r.chance)}.`}
                </span>
                <small>Rajada de {numero(r.rajada)} km/h e {numero(r.chuva, 1)} mm de chuva na região</small>
              </div>
              <small>registrado depois: {numero(r.observado)}</small>
            </li>
          ))}
        </ul>
      </>
    );

  return (
    <div className="estreita">
      <Cabecalho titulo="Boletim" resumo={dataLonga(data)}>
        <SeletorData datas={meta.datas} data={data} aoMudar={(d) => setBusca({ data: d }, { replace: true })} />
      </Cabecalho>
      <article className="quadro boletim">
        <p className="manchete">{titulo}</p>
        <p>
          Rajadas de até {numero(dia.clima.rajada)} km/h e {numero(dia.clima.chuva, 1)} mm de chuva, na
          média da área. A previsão é de {numero(area.previsto)} faltas de energia,{" "}
          {numero(vezes(area.previsto, area.normal), 1)}× a média diária do ano anterior ({numero(area.normal)}).
          {alerta.length > 0 && alerta.length < dia.regioes.length &&
            ` Em alerta: ${lista(alerta.map((r) => r.regiao))}.`}
        </p>
        {grupo("▲ Alerta", alerta)}
        {grupo("● Atenção", atencao)}
        {grupo(semChance ? "Previsão por região" : "Sem aviso", demais)}
        <h2>Onde se concentram as faltas</h2>
        {aberta ? (
          <Aberta h={h} aviso={aberta.aviso}>
            <p>
              {numero(aberta.previsto)} faltas previstas, habitual de {numero(aberta.normal)} (
              <b>{comSinal(aberta.previsto - aberta.normal)}</b>).
            </p>
          </Aberta>
        ) : (
          <p className="nota">Clique em uma região para ver o detalhe.</p>
        )}
        <MapaRegioes
          key={h.chave}
          geojson={h.recorte}
          corDe={(n) => {
            const r = parte.get(n);
            if (h.noTopo) return cor(porNome.get(n)?.aviso, razao(n));
            return r ? tom(r.previsto - r.normal) : "var(--sem-calculo)";
          }}
          rotuloDe={(n) => {
            const r = parte.get(n);
            if (h.noTopo) return `${numero(razao(n), 1)}×`;
            return r ? comSinal(r.previsto - r.normal) : "";
          }}
          dicaDe={(n) => n}
          destacada={h.noTopo ? null : (n) => parte.get(n)?.aviso === "alerta"}
          selecionada={h.escolhida}
          aoEscolher={h.escolher}
        />
        {h.noTopo ? <Legenda /> : <><LegendaDePartes /><ListaDePartes h={h} partes={partes} tom={tom} /></>}
        <p className="nota">
          Depois do dia, foram registradas {numero(area.observado)} faltas na área. Boletim gerado a
          partir de uma previsão retroativa.
        </p>
      </article>
    </div>
  );
}
