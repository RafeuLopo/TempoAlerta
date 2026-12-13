import { useApi } from "../../api.js";
import { Barras, Indicadores } from "../../componentes/Comuns.jsx";
import { numero } from "../../formato.js";
import { CAUSAS, CLIMATICAS, MESES } from "./causas.js";
import { METRICAS, somar } from "./metricas.js";

const compacto = (v) => v.toLocaleString("pt-BR", { notation: "compact", maximumFractionDigits: 1 });
const corDaCausa = (c) => (CLIMATICAS.includes(c) ? "var(--alerta-1)" : "var(--previsto)");

function agrupar(linhas, chave) {
  const grupos = new Map();
  for (const l of linhas) {
    const g = grupos.get(l[chave]) ?? { ocorrencias: 0, registros: 0, minutos: 0, horas: 0, longas: 0 };
    g.ocorrencias += l.Ocorrencias;
    g.registros += l.Registros;
    g.minutos += l.DuracaoMin;
    g.horas += l.ConsumidoresHora;
    g.longas += l.Longas;
    grupos.set(l[chave], g);
  }
  return grupos;
}

export default function Regiao({ divisao, regiao, ano }) {
  const q = encodeURIComponent(regiao);
  const { dados: historico } = useApi(`/api/historico/${divisao}?regiao=${q}`);
  const { dados: regioes } = useApi(`/api/panorama/${divisao}?ano=${ano}`);
  const { dados: area } = useApi(`/api/panorama/area?ano=${ano}`);
  if (!historico || !regioes || !area?.length) return <p className="estado">Carregando…</p>;

  const desta = regioes.find((r) => r.regiao === regiao);
  if (!desta) return <p className="estado">Sem interrupções registradas em {ano}.</p>;
  const total = somar(area);
  const semProgramadas = historico.filter((l) => l.GrupoCausa !== "PROGRAMADA");
  const doAno = semProgramadas.filter((l) => String(l.Ano) === ano);
  const causas = [...agrupar(doAno, "GrupoCausa")];
  const meses = agrupar(doAno, "Mes");
  const porAno = [...agrupar(semProgramadas, "Ano")].sort((a, b) => a[0] - b[0]);
  const barrasPorCausa = (valor) =>
    causas
      .map(([c, g]) => ({ nome: CAUSAS[c] ?? c, valor: valor(g), cor: corDaCausa(c) }))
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
          <Barras itens={barrasPorCausa((g) => g.horas)} formatar={compacto} />
          <p className="nota">Em consumidores-hora. Em laranja, as causas ligadas ao tempo.</p>
        </section>
        <section className="quadro">
          <h2>Ocorrências por causa</h2>
          <Barras itens={barrasPorCausa((g) => g.ocorrencias)} />
        </section>
      </div>

      <h2 className="secao">Quanto demora para voltar</h2>
      <div className="par">
        <section className="quadro">
          <h2>Duração média por causa</h2>
          <Barras itens={barrasPorCausa((g) => g.minutos / g.registros / 60)} formatar={(v) => `${numero(v, 1)} h`} />
        </section>
        <section className="quadro">
          <h2>Interrupções com mais de 24 h, por causa</h2>
          <Barras itens={barrasPorCausa((g) => g.longas)} />
        </section>
      </div>

      <h2 className="secao">Quando falta</h2>
      <div className="par">
        <section className="quadro">
          <h2>Ocorrências por mês, {ano}</h2>
          <Barras
            itens={MESES.map((nome, i) => ({ nome, valor: meses.get(i + 1)?.ocorrencias ?? 0 }))
              .filter((m) => m.valor > 0)}
          />
        </section>
        <section className="quadro">
          <h2>Ocorrências por ano</h2>
          <Barras
            itens={porAno.map(([a, g]) => ({ nome: a === 2026 ? "2026 (até set.)" : String(a), valor: g.ocorrencias }))}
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
