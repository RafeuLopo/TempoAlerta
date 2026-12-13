import { LEGENDA, numero } from "../formato.js";

export const DIVISOES_DO_MAPA = ["zonas", "municipios", "distritos"];

export function Cabecalho({ titulo, resumo, children }) {
  return (
    <section className="cabecalho">
      <div>
        <h1>{titulo}</h1>
        {resumo && <p className="resumo">{resumo}</p>}
      </div>
      {children && <div className="controles">{children}</div>}
    </section>
  );
}

export function SeletorData({ datas, data, aoMudar }) {
  const indice = datas.indexOf(data);
  const passo = (n) => aoMudar(datas[Math.min(datas.length - 1, Math.max(0, indice + n))]);
  return (
    <div className="navegacao">
      <button onClick={() => passo(-1)} aria-label="Dia anterior">‹</button>
      <input
        type="date"
        aria-label="Data"
        value={data}
        min={datas[0]}
        max={datas.at(-1)}
        onChange={(e) => datas.includes(e.target.value) && aoMudar(e.target.value)}
      />
      <button onClick={() => passo(1)} aria-label="Dia seguinte">›</button>
    </div>
  );
}

export function Abas({ opcoes, atual, aoMudar }) {
  return (
    <div className="abas">
      {opcoes.map(([id, nome]) => (
        <button key={id} aria-current={id === atual} onClick={() => aoMudar(id)}>
          {nome}
        </button>
      ))}
    </div>
  );
}

export const opcoesDeDivisao = (meta) =>
  meta.divisoes.filter((d) => DIVISOES_DO_MAPA.includes(d.id)).map((d) => [d.id, d.nome]);

export function Indicadores({ itens }) {
  return (
    <dl className="indicadores">
      {itens.map(({ titulo, valor, unidade, nota, tom }) => (
        <div key={titulo} className={tom ?? ""}>
          <dt>{titulo}</dt>
          <dd>
            {valor}
            {unidade && <small> {unidade}</small>}
          </dd>
          <span>{nota}</span>
        </div>
      ))}
    </dl>
  );
}

export function Legenda() {
  return (
    <ul className="legenda">
      {LEGENDA.map(([fundo, texto]) => (
        <li key={texto}><i style={{ background: fundo }} />{texto}</li>
      ))}
    </ul>
  );
}

/** Barras horizontais com o valor escrito ao fim de cada uma. */
export function Barras({ itens, formatar = numero, cor = "var(--previsto)" }) {
  const maximo = Math.max(1e-9, ...itens.map((i) => i.valor));
  return (
    <ul className="barras">
      {itens.map((i) => (
        <li key={i.nome}>
          <span>{i.nome}</span>
          <div><i style={{ width: `${(100 * i.valor) / maximo}%`, background: i.cor ?? cor }} /></div>
          <b>{formatar(i.valor)}</b>
        </li>
      ))}
    </ul>
  );
}
