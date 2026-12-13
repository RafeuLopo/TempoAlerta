import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useApi } from "../api.js";
import { Cabecalho, Indicadores, Legenda, SeletorData } from "../componentes/Comuns.jsx";
import {
  Aberta, AbasDeVisao, comSinal, curto, escalaDeExcesso, LegendaDePartes, rotuloDoAviso, useHierarquia,
} from "../componentes/Hierarquia.jsx";
import MapaRegioes from "../componentes/MapaRegioes.jsx";
import { cor, dataCurta, dataLonga, numero, porcento, vezes } from "../formato.js";

const PRESETS = [
  ["Vento fraco", 25, null],
  ["Ventania", 70, null],
  ["Temporal", 70, 40],
];

function useAtraso(valor, ms) {
  const [atrasado, setAtrasado] = useState(valor);
  useEffect(() => {
    const t = setTimeout(() => setAtrasado(valor), ms);
    return () => clearTimeout(t);
  }, [valor, ms]);
  return atrasado;
}

function Controle({ rotulo, unidade, minimo, maximo, valor, original, aoMudar }) {
  return (
    <label className="controle">
      <span>{rotulo}</span>
      <b>{numero(valor, 0)} {unidade}</b>
      <input type="range" min={minimo} max={maximo} step="1" value={Math.round(valor)}
        onChange={(e) => aoMudar(Number(e.target.value))} />
      <small>no dia real: {numero(original, 1)} {unidade}</small>
    </label>
  );
}

export default function Cenario({ meta }) {
  const [busca, setBusca] = useSearchParams();
  const data = meta.datas.includes(busca.get("data")) ? busca.get("data") : "2024-10-11";
  const h = useHierarquia(meta.superiores);
  const [mudanca, setMudanca] = useState(() => ({
    rajada: busca.has("rajada") ? Number(busca.get("rajada")) : null,
    chuva: busca.has("chuva") ? Number(busca.get("chuva")) : null,
  }));
  const ir = (m) => setBusca({ data, ...m }, { replace: true });
  const mudarDia = (d) => {
    setMudanca({ rajada: null, chuva: null });
    ir({ data: d });
  };

  const aplicada = useAtraso(mudanca, 250);
  const parametros = new URLSearchParams();
  for (const [k, v] of Object.entries(aplicada)) if (v != null) parametros.set(k, v);
  const pedir = (divisao) => `/api/cenario/${data}?${new URLSearchParams({ divisao })}&${parametros}`;
  const { dados: r, erro } = useApi(pedir(h.divisao));
  const { dados: acima } = useApi(pedir(h.divisaoDaAberta));
  const { dados: destaques } = useApi("/api/destaques?quantos=8");

  if (erro) return <p className="estado">Cenário indisponível: {erro}</p>;
  const partes = r?.regioes.filter((x) => h.contem(x.regiao)) ?? [];
  if (!partes.length || !acima || !h.recorte) return <p className="estado">Carregando o modelo…</p>;

  const porNome = new Map(partes.map((x) => [x.regiao, x]));
  const aberta = h.aberta && acima.regioes.find((x) => x.regiao === h.aberta);
  const excesso = (x, lado) => x[lado].previsto - x.normal;
  // A mesma escala nos dois mapas, para as cores serem comparáveis.
  const tom = escalaDeExcesso(partes.flatMap((x) => [excesso(x, "original"), excesso(x, "cenario")]));
  const soma = (lado) => partes.reduce((s, x) => s + x[lado].previsto, 0);
  const alertas = (lado) => partes.filter((x) => x[lado].aviso === "alerta").length;
  const semChance = partes.every((x) => x.original.aviso == null);
  const diferenca = soma("cenario") - soma("original");
  const rajada = mudanca.rajada ?? r.clima.rajada;
  const chuva = mudanca.chuva ?? r.clima.chuva;

  const mapa = (lado, titulo) => (
    <section className="quadro">
      <h2>{titulo}</h2>
      <MapaRegioes
        key={h.chave}
        geojson={h.recorte}
        corDe={(n) => {
          const x = porNome.get(n);
          if (!x) return "var(--sem-calculo)";
          return h.noTopo ? cor(x[lado].aviso, vezes(x[lado].previsto, x.normal)) : tom(excesso(x, lado));
        }}
        rotuloDe={(n) => {
          const x = porNome.get(n);
          if (!x) return "";
          return h.noTopo ? `${numero(vezes(x[lado].previsto, x.normal), 1)}×` : comSinal(excesso(x, lado));
        }}
        dicaDe={(n) => {
          const x = porNome.get(n);
          if (!x) return n;
          return (
            <>
              <b>{n}</b>
              <span>{numero(x[lado].previsto, 1)} faltas previstas, habitual de {numero(x.normal, 1)}</span>
              <span>Chance de dia ruim: {porcento(x[lado].chance)}</span>
            </>
          );
        }}
        destacada={h.noTopo ? null : (n) => porNome.get(n)?.[lado].aviso === "alerta"}
        selecionada={h.escolhida}
        aoEscolher={h.escolher}
      />
    </section>
  );

  return (
    <>
      <Cabecalho titulo="Cenário" resumo={`E se o tempo de ${dataLonga(data)} tivesse sido outro?`}>
        <SeletorData datas={meta.datas} data={data} aoMudar={mudarDia} />
        <select value="" onChange={(e) => mudarDia(e.target.value)} aria-label="Dias marcantes">
          <option value="" disabled>Ir para um dia marcante…</option>
          {destaques?.map((d) => (
            <option key={d.data} value={d.data}>{dataCurta(d.data)}</option>
          ))}
        </select>
      </Cabecalho>

      <section className="quadro painel-controles">
        <Controle rotulo="Rajada máxima" unidade="km/h" minimo={10} maximo={120} valor={rajada}
          original={r.clima.rajada} aoMudar={(v) => setMudanca((m) => ({ ...m, rajada: v }))} />
        <Controle rotulo="Chuva no dia" unidade="mm" minimo={0} maximo={100} valor={chuva}
          original={r.clima.chuva} aoMudar={(v) => setMudanca((m) => ({ ...m, chuva: v }))} />
        <div className="presets">
          {PRESETS.map(([nome, v, c]) => (
            <button key={nome} onClick={() => setMudanca({ rajada: v, chuva: c })}>{nome}</button>
          ))}
          <button onClick={() => setMudanca({ rajada: null, chuva: null })}>Voltar ao dia real</button>
        </div>
      </section>

      <Indicadores
        itens={[
          { titulo: "Faltas no dia real", valor: numero(soma("original")), nota: "previstas, soma das regiões" },
          {
            titulo: "Faltas no cenário", valor: numero(soma("cenario")),
            nota: Math.abs(diferenca) < 0.5
              ? "igual ao dia real"
              : `${diferenca > 0 ? "+" : ""}${numero(diferenca)} em relação ao dia real`,
            tom: diferenca > 0.5 ? "critico" : "",
          },
          h.aberta
            ? {
                titulo: "Aviso no cenário", valor: rotuloDoAviso(aberta.cenario.aviso),
                nota: `no dia real: ${rotuloDoAviso(aberta.original.aviso)}`,
              }
            : {
                titulo: h.noTopo ? "Regiões em alerta" : "Distritos em alerta",
                valor: semChance ? "–" : alertas("cenario"),
                unidade: semChance ? "" : `de ${partes.length}`,
                nota: semChance ? "sem chance calculada em 2023" : `no dia real: ${alertas("original")}`,
              },
        ]}
      />

      {aberta && (
        <Aberta h={h} aviso={aberta.cenario.aviso}>
          <p>
            No cenário: {numero(aberta.cenario.previsto)} faltas previstas, habitual de{" "}
            {numero(aberta.normal)}. Chance de dia ruim: {porcento(aberta.cenario.chance)}.
          </p>
        </Aberta>
      )}
      <AbasDeVisao h={h} />
      <div className="par">
        {mapa("original", "Dia real")}
        {mapa("cenario", "Cenário")}
      </div>
      {h.noTopo ? <Legenda /> : <LegendaDePartes />}

      <section className="quadro tabela-cenario">
        <h2>Por região</h2>
        <div className="rolagem">
          <table>
            <thead>
              <tr>
                <th>Região</th><th>Habitual</th><th>Dia real</th><th>Cenário</th><th>Diferença</th>
                <th>{h.noTopo ? "Aviso no cenário" : "A mais no cenário"}</th>
              </tr>
            </thead>
            <tbody>
              {[...partes]
                .sort((a, b) => b.cenario.previsto - a.cenario.previsto)
                .map((x) => (
                  <tr key={x.regiao}>
                    <td>
                      <button className="na-tabela" onClick={() => h.escolher(x.regiao)}>{curto(x.regiao)}</button>
                    </td>
                    <td>{numero(x.normal)}</td>
                    <td>{numero(x.original.previsto)}</td>
                    <td><b>{numero(x.cenario.previsto)}</b></td>
                    <td>{x.cenario.previsto >= x.original.previsto ? "+" : ""}{numero(x.cenario.previsto - x.original.previsto)}</td>
                    <td>{h.noTopo ? rotuloDoAviso(x.cenario.aviso) : comSinal(excesso(x, "cenario"))}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      </section>

      <p className="nota">
        O modelo é o mesmo das previsões, com a rajada, o vento e a chuva do dia alterados. Pressão,
        temperatura, umidade e faltas recentes continuam as do dia real. Acima de uns 80 km/h a
        previsão quase não cresce, porque há poucos dias assim no treino, e a chuva pesa menos que
        o vento.
      </p>
    </>
  );
}
