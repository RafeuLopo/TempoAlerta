import { useApi } from "../api.js";
import { Cabecalho } from "../componentes/Comuns.jsx";
import { porcento } from "../formato.js";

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
  const { dados: alertas } = useApi("/api/alertas");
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
      <section className="quadro texto">
        <h2>O que o aviso não faz</h2>
        <p>
          <b>A maioria dos dias ruins passa sem alerta.</b> Um alerta acerta mais do que erra, mas a
          falta de alerta não quer dizer que o dia será tranquilo.
        </p>
        {alertas && (
          <table>
            <thead>
              <tr>
                <th>Divisão, {alertas[0].de} a {alertas[0].ate}</th>
                <th>Alertas que se confirmam</th>
                <th>Dias ruins que receberam alerta</th>
              </tr>
            </thead>
            <tbody>
              {alertas.map((a) => (
                <tr key={a.divisao}>
                  <td>{a.nome}</td>
                  <td>{porcento(a.confirmados / a.alertas)}</td>
                  <td>{porcento(a.confirmados / a.dias_ruins)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <ul>
          <li>
            Regiões pequenas quase não recebem alerta, mesmo quando têm um dia ruim. Para decisões como
            o envio de equipes, elas ficariam em desvantagem.
          </li>
          <li>
            A fórmula da chance foi escolhida olhando os mesmos anos em que é medida, então os números
            tendem a ser um pouco otimistas até haver dados posteriores a setembro de 2026.
          </li>
          <li>
            As previsões são retroativas e usam as faltas até a antevéspera, que os dados públicos não
            entregariam a tempo.
          </li>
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
