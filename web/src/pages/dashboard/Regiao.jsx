import { useApi } from "../../api.js";
import { Barras, Indicadores } from "../../componentes/Comuns.jsx";
import { dataCurta, numero } from "../../formato.js";
import { CAUSAS, CLIMATICAS, MESES } from "./causas.js";
import { METRICAS, somar } from "./metricas.js";
import { nomeDoPeriodo } from "./periodo.js";

const compacto = (v) => v.toLocaleString("pt-BR", { notation: "compact", maximumFractionDigits: 1 });
const corDaCausa = (c) => (CLIMATICAS.includes(c) ? "var(--alerta-1)" : "var(--previsto)");

/** Rótulo de um ponto da série, por dia ("AAAA-MM-DD") ou por mês ("AAAA-MM"). */
const rotulo = (quando) =>
  quando.length === 10 ? dataCurta(quando) : `${MESES[Number(quando.slice(5)) - 1]}/${quando.slice(2, 4)}`;

export default function Regiao({ divisao, regiao, periodo, historico }) {
  const q = encodeURIComponent(regiao);
  const datas = `de=${periodo.de}&ate=${periodo.ate}`;
  const { dados: detalhe } = useApi(`/api/historico/${divisao}?regiao=${q}&${datas}`);
  const { dados: regioes } = useApi(`/api/panorama/${divisao}?${datas}`);
  const { dados: area } = useApi(`/api/panorama/area?${datas}`);
  if (!detalhe || !regioes || !area) return <p className="estado">Carregando…</p>;

  const desta = regioes.find((r) => r.regiao === regiao);
  if (!desta) return <p className="estado">Sem interrupções registradas no período.</p>;
  const total = somar(area);
  const barrasPorCausa = (valor) =>
    detalhe.causas
      .map((g) => ({ nome: CAUSAS[g.GrupoCausa] ?? g.GrupoCausa, valor: valor(g), cor: corDaCausa(g.GrupoCausa) }))
      .sort((a, b) => b.valor - a.valor);

  return (
    <>
      <Indicadores
        itens={METRICAS.map((m) => {
          const posicao = regioes.filter((r) => m.de(r) > m.de(desta)).length + 1;
          return {
            titulo: m.nome, valor: m.formatar(m.de(desta)), unidade: m.unidade,
            nota: `área: ${m.formatar(m.de(total))} · ${posicao}º de ${regioes.length}`,
            tom: m.de(desta) > m.de(total) ? "critico" : "",
          };
        })}
      />
      <p className="nota acima">Borda vermelha: pior que a média da área. 1º é o pior da divisão.</p>

      <h2 className="secao">Por que falta luz aqui</h2>
      <div className="par">
        <section className="quadro">
          <h2>Horas sem luz por causa</h2>
          <Barras itens={barrasPorCausa((g) => g.ConsumidoresHora)} formatar={compacto} />
          <p className="nota">Em consumidores-hora. Em laranja, as causas ligadas ao tempo.</p>
        </section>
        <section className="quadro">
          <h2>Ocorrências por causa</h2>
          <Barras itens={barrasPorCausa((g) => g.Ocorrencias)} />
        </section>
      </div>

      <h2 className="secao">Quanto demora para voltar</h2>
      <div className="par">
        <section className="quadro">
          <h2>Duração média por causa</h2>
          <Barras itens={barrasPorCausa((g) => g.DuracaoMin / g.Registros / 60)} formatar={(v) => `${numero(v, 1)} h`} />
        </section>
        <section className="quadro">
          <h2>Interrupções com mais de 24 h, por causa</h2>
          <Barras itens={barrasPorCausa((g) => g.Longas)} />
        </section>
      </div>

      <h2 className="secao">Quando falta</h2>
      <div className="par">
        <section className="quadro">
          <h2>Ocorrências por {detalhe.unidade === "dia" ? "dia" : "mês"}, {nomeDoPeriodo(periodo, historico)}</h2>
          <Barras itens={detalhe.serie.map((p) => ({ nome: rotulo(p.Quando), valor: p.Ocorrencias }))} />
        </section>
        <section className="quadro">
          <h2>Ocorrências por ano, todos os registros</h2>
          <Barras
            itens={detalhe.anos.map((a) => ({
              nome: a.Ano === historico.ate.slice(0, 4) ? `${a.Ano} (parcial)` : a.Ano,
              valor: a.Ocorrencias,
            }))}
          />
        </section>
      </div>
      <p className="nota">
        Sem interrupções programadas. Onde a região divide um conjunto de consumidores com vizinhas,
        os números são estimativas proporcionais aos endereços.
      </p>
    </>
  );
}
