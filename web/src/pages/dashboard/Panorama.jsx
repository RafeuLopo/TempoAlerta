import { useState } from "react";
import { useApi } from "../../api.js";
import { Abas, Indicadores } from "../../componentes/Comuns.jsx";
import MapaRegioes from "../../componentes/MapaRegioes.jsx";
import { numero, TONS } from "../../formato.js";
import { composicao, GRUPOS } from "./causas.js";
import { METRICAS, somar } from "./metricas.js";
import { nomeDoPeriodo, umAnoAntes } from "./periodo.js";

const LIMITE_DE_LINHAS = 15;
const porcentagem = (v) => `${numero(100 * v, v < 0.01 ? 1 : 0)}%`;

/** Cinco faixas com o mesmo número de regiões, do menor para o maior valor. */
function faixas(valores) {
  const ordenados = [...valores].sort((a, b) => a - b);
  return (v) => TONS[Math.min(4, Math.floor((5 * ordenados.indexOf(v)) / ordenados.length))];
}

/** O que mais se destaca no ano, escrito a partir dos números. */
function Manchete({ regioes, total, quando }) {
  const horas = METRICAS[0];
  const pior = regioes.reduce((a, b) => (horas.de(b) > horas.de(a) ? b : a));
  const tempo = composicao(total.causas, "consumidores_hora")[0];
  const registros = composicao(total.causas, "ocorrencias")[0];
  return (
    <section className="manchete-painel">
      <h2>
        {quando}: quem mais ficou sem luz foi {pior.regiao}, com {horas.formatar(horas.de(pior))} por
        consumidor, {numero(horas.de(pior) / horas.de(total), 1)}× a média da área.
      </h2>
      <p>
        Vento, vegetação e outros fatores do ambiente foram {porcentagem(registros)} das ocorrências
        e {porcentagem(tempo)} das horas sem luz.
      </p>
    </section>
  );
}

function Composicao({ regioes, aoEscolher }) {
  const [campo, setCampo] = useState("consumidores_hora");
  const [todas, setTodas] = useState(false);
  const linhas = todas ? regioes : regioes.slice(0, LIMITE_DE_LINHAS);
  return (
    <section className="quadro">
      <div className="topo-quadro">
        <h2>Por que falta luz em cada região</h2>
        <Abas
          opcoes={[["consumidores_hora", "Pelas horas sem luz"], ["ocorrencias", "Pelas ocorrências"]]}
          atual={campo}
          aoMudar={setCampo}
        />
      </div>
      <ul className="legenda">
        {GRUPOS.map((g) => <li key={g.nome}><i style={{ background: g.cor }} />{g.nome}</li>)}
      </ul>
      <ul className="empilhadas">
        {linhas.map((r) => (
          <li key={r.regiao}>
            <button onClick={() => aoEscolher(r.regiao)}>{r.regiao}</button>
            <div>
              {composicao(r.causas, campo).map((parte, i) => (
                <i key={GRUPOS[i].nome} style={{ width: `${100 * parte}%`, background: GRUPOS[i].cor }}
                  title={`${r.regiao} · ${GRUPOS[i].nome}: ${porcentagem(parte)}`}>
                  {parte >= 0.09 && <span className={i === 3 ? "escuro" : ""}>{porcentagem(parte)}</span>}
                </i>
              ))}
            </div>
          </li>
        ))}
      </ul>
      {regioes.length > LIMITE_DE_LINHAS && (
        <button className="ver-mais" onClick={() => setTodas(!todas)}>
          {todas ? "Mostrar menos" : `Mostrar as ${regioes.length} regiões`}
        </button>
      )}
    </section>
  );
}

export default function Panorama({ divisao, periodo, historico, aoEscolher }) {
  const [metrica, setMetrica] = useState("horas");
  const rota = (nivel, p) => `/api/panorama/${nivel}?de=${p.de}&ate=${p.ate}`;
  const antesDe = { de: umAnoAntes(periodo.de), ate: umAnoAntes(periodo.ate) };
  const comparavel = antesDe.de >= historico.de;
  const { dados: regioes, erro } = useApi(rota(divisao, periodo));
  const { dados: anterior } = useApi(comparavel ? rota("area", antesDe) : null);
  const { dados: area } = useApi(rota("area", periodo));
  const { dados: geojson } = useApi(`/api/regioes/${divisao}`);
  if (erro) return <p className="estado">{erro}</p>;
  if (!regioes || !area || !geojson) return <p className="estado">Carregando…</p>;
  if (!regioes.length || !area.length) return <p className="estado">Sem interrupções registradas no período.</p>;

  const quando = nomeDoPeriodo(periodo, historico);
  const total = somar(area);
  const antes = comparavel && anterior?.length ? somar(anterior) : null;
  const m = METRICAS.find((x) => x.id === metrica);
  const ordenadas = [...regioes].sort((a, b) => m.de(b) - m.de(a));
  const tom = faixas(regioes.map(m.de));
  const porNome = new Map(regioes.map((r) => [r.regiao, r]));
  const nota = (x) =>
    antes ? `${x.formatar(x.de(antes))} um ano antes` : "na área toda";

  return (
    <>
      <Manchete regioes={regioes} total={total} quando={quando} />
      <Indicadores
        itens={METRICAS.filter((x) => x.id !== "faltas").map((x) => ({
          titulo: x.nome, valor: x.formatar(x.de(total)), unidade: x.unidade, nota: nota(x),
        }))}
      />

      <h2 className="secao">Onde dói mais</h2>
      <Abas opcoes={METRICAS.map((x) => [x.id, x.nome])} atual={metrica} aoMudar={setMetrica} />
      <p className="resumo explica">{m.explica} Clique em uma região para ver o detalhe.</p>
      <div className="colunas">
        <section className="quadro">
          <MapaRegioes
            geojson={geojson}
            corDe={(n) => (porNome.has(n) ? tom(m.de(porNome.get(n))) : "var(--sem-calculo)")}
            rotuloDe={(n) => (porNome.has(n) ? m.formatar(m.de(porNome.get(n))) : "–")}
            dicaDe={(n) => (porNome.has(n) ? `${n}: ${m.formatar(m.de(porNome.get(n)))}` : n)}
            aoEscolher={aoEscolher}
          />
          <ul className="legenda">
            <li>Menor</li>
            {TONS.map((t) => <li key={t}><i style={{ background: t }} /></li>)}
            <li>Maior</li>
          </ul>
        </section>
        <section className="quadro">
          <h2>{m.nome}, {m.unidade}</h2>
          <ol className="ranking">
            {ordenadas.map((r) => (
              <li key={r.regiao}>
                <button onClick={() => aoEscolher(r.regiao)}>
                  <span>{r.regiao}</span>
                  <div><i style={{ width: `${(100 * m.de(r)) / (m.de(ordenadas[0]) || 1)}%` }} /></div>
                  <b>{m.formatar(m.de(r))}</b>
                </button>
              </li>
            ))}
          </ol>
        </section>
      </div>

      <Composicao regioes={ordenadas} aoEscolher={aoEscolher} />

      <p className="nota">
        Sem interrupções programadas. As somas por região são estimativas pela parcela de endereços
        de cada conjunto. Cada interrupção conta no dia em que começou. Os consumidores são os do
        último ano registrado, e as medidas por
        consumidor não são os indicadores oficiais DEC e FEC da ANEEL.
      </p>
    </>
  );
}
