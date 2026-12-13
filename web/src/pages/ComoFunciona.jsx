import { Cabecalho } from "../componentes/Comuns.jsx";

const PASSOS = [
  ["Coleta", "Interrupções registradas na ANEEL, previsões do tempo do ECMWF e do GFS, endereços e setores do IBGE e os polígonos da distribuidora."],
  ["Organização", "Os arquivos passam por camadas: como baixados, padronizados, recortados para a área e prontos para o uso."],
  ["Modelo", "Um LightGBM prevê as faltas de cada distrito no dia, e as divisões maiores são a soma dos distritos."],
  ["Aviso", "A previsão, comparada ao habitual da região e ao mínimo de 5 faltas, vira uma chance de dia ruim: atenção a partir de 25% e alerta a partir de 50%."],
];
const FONTES = [
  ["ANEEL, interrupções de energia elétrica", "registros de interrupção", "ODbL"],
  ["ANEEL, geodatabase da Enel SP", "polígonos dos conjuntos", "dados abertos"],
  ["IBGE, CNEFE e Censo 2022", "endereços, população e setores", "dados abertos"],
  ["Open-Meteo, ECMWF IFS e GFS", "clima histórico e previsão", "CC BY 4.0, uso não comercial"],
];

export default function ComoFunciona() {
  return (
    <>
      <Cabecalho titulo="Como funciona" resumo="Do dado público ao aviso no mapa." />
      <ol className="passos">
        {PASSOS.map(([titulo, texto]) => (
          <li key={titulo} className="quadro">
            <h2>{titulo}</h2>
            <p>{texto}</p>
          </li>
        ))}
      </ol>
      <section className="quadro texto">
        <h2>O que é um dia ruim</h2>
        <p>
          Um dia em que a região tem ao menos <b>1,5 vez</b> a sua média diária do ano anterior e
          pelo menos <b>5 faltas</b>. Cada região é comparada com ela mesma.
        </p>
        <h2>O que o modelo olha</h2>
        <ul>
          <li>Rajada, vento, chuva e outras variáveis previstas para o dia e para a véspera.</li>
          <li>Chuva acumulada em 7 e 30 dias.</li>
          <li>Mês, dia da semana e feriados.</li>
          <li>Faltas recentes da região, conhecidas até a antevéspera.</li>
        </ul>
      </section>
      <section className="quadro">
        <h2>Fontes</h2>
        <table className="de-texto">
          <thead><tr><th>Fonte</th><th>Uso</th><th>Licença ou condição</th></tr></thead>
          <tbody>
            {FONTES.map((f) => <tr key={f[0]}>{f.map((c) => <td key={c}>{c}</td>)}</tr>)}
          </tbody>
        </table>
      </section>
    </>
  );
}
