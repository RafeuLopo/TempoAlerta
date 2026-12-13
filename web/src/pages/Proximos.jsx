import { useState } from "react";
import { useApi } from "../api.js";
import MapaRegioes from "../componentes/MapaRegioes.jsx";
import { cor, dataCurta, dataLonga, diaDaSemana, numero, porcento, vezes } from "../formato.js";
import { Cabecalho, Legenda } from "../componentes/Comuns.jsx";
import {
  Aberta, AbasDeVisao, comSinal, escalaDeExcesso, LegendaDePartes, ListaDePartes, ListaDeRegioes,
  useHierarquia,
} from "../componentes/Hierarquia.jsx";

const horario = (instante) => `${dataCurta(instante.slice(0, 10))} às ${instante.slice(11, 16)}`;

function resumoDoDia(regioes) {
  const alertas = regioes.filter((r) => r.aviso === "alerta").length;
  const atencoes = regioes.filter((r) => r.aviso === "atencao").length;
  if (alertas) return { classe: "alerta", texto: `▲ ${alertas} em alerta` };
  if (atencoes) return { classe: "atencao", texto: `● ${atencoes} em atenção` };
  return { classe: "", texto: "Sem aviso" };
}

export default function Proximos({ meta }) {
  const [indice, setIndice] = useState(0);
  const h = useHierarquia(meta.superiores);
  const zonas = useApi("/api/previsao?divisao=zonas");
  const municipios = useApi("/api/previsao?divisao=municipios");
  const distritos = useApi("/api/previsao?divisao=distritos");

  const erro = zonas.erro ?? municipios.erro ?? distritos.erro;
  if (erro) return <p className="estado">Ainda não há previsão. Rode o comando `prever`.</p>;
  const previsoes = { zonas: zonas.dados, municipios: municipios.dados, distritos: distritos.dados };
  if (!Object.values(previsoes).every(Boolean) || !h.recorte) return <p className="estado">Carregando…</p>;

  const dados = previsoes.zonas;
  const dia = dados.dias[indice];
  const doDia = (d) => previsoes[d].dias[indice].regioes;
  const regioes = doDia(h.divisao).filter((r) => h.contem(r.regiao));
  const porNome = new Map(regioes.map((r) => [r.regiao, r]));
  const { minimo_ruim: minimo } = meta.limites;
  const tom = escalaDeExcesso(regioes.map((r) => r.previsto - r.normal));
  const corDe = (r) => (h.noTopo ? cor(r.aviso, vezes(r.previsto, r.normal)) : tom(r.previsto - r.normal));
  const aberta = h.aberta && doDia(h.divisaoDaAberta).find((r) => r.regiao === h.aberta);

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

      {aberta && (
        <Aberta h={h} aviso={aberta.aviso}>
          <p>
            {numero(aberta.previsto)} faltas previstas, habitual de {numero(aberta.normal)} (
            <b>{comSinal(aberta.previsto - aberta.normal)}</b>). Chance de dia ruim: {porcento(aberta.chance)}.
          </p>
        </Aberta>
      )}

      <div className="colunas">
        <section className="quadro">
          <AbasDeVisao h={h} />
          <MapaRegioes
            key={h.chave}
            geojson={h.recorte}
            corDe={(n) => (porNome.has(n) ? corDe(porNome.get(n)) : "var(--sem-calculo)")}
            rotuloDe={(n) => {
              const r = porNome.get(n);
              if (!r) return "";
              return h.noTopo ? `${numero(vezes(r.previsto, r.normal), 1)}×` : comSinal(r.previsto - r.normal);
            }}
            dicaDe={dica}
            destacada={h.noTopo ? null : (n) => porNome.get(n)?.aviso === "alerta"}
            selecionada={h.escolhida}
            aoEscolher={h.escolher}
          />
          {h.noTopo ? <Legenda /> : <LegendaDePartes />}
        </section>

        <aside>
          <section className="quadro">
            {h.noTopo ? (
              <ListaDeRegioes h={h} distritos={doDia("distritos")} minimo={minimo}
                regioes={[...regioes].sort((a, b) => (b.chance ?? -1) - (a.chance ?? -1))} />
            ) : (
              <ListaDePartes h={h} partes={regioes} tom={tom} />
            )}
          </section>
        </aside>
      </div>
      <p className="nota">
        {h.noTopo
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
