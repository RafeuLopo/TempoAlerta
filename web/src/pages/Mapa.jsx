import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useApi } from "../api.js";
import GraficoLinhas from "../componentes/GraficoLinhas.jsx";
import MapaRegioes from "../componentes/MapaRegioes.jsx";
import {
  cor, dataCurta, dataLonga, diaDaSemana, numero, porcento, vezes,
} from "../formato.js";
import { Cabecalho, Indicadores, Legenda, SeletorData } from "../componentes/Comuns.jsx";
import {
  Aberta, AbasDeVisao, comSinal, escalaDeExcesso, LegendaDePartes, ListaDePartes, ListaDeRegioes,
  useHierarquia,
} from "../componentes/Hierarquia.jsx";

function manchete(regioes) {
  const alertas = regioes.filter((r) => r.aviso === "alerta").length;
  const atencoes = regioes.filter((r) => r.aviso === "atencao").length;
  if (alertas) return `${alertas} de ${regioes.length} regiões em alerta`;
  if (atencoes) return `${atencoes} de ${regioes.length} regiões em atenção`;
  if (regioes.every((r) => r.aviso == null)) return "sem aviso calculado em 2023";
  return "Dia sem avisos";
}

export default function Mapa({ meta }) {
  const [busca, setBusca] = useSearchParams();
  const data = meta.datas.includes(busca.get("data")) ? busca.get("data") : "2025-12-10";
  const h = useHierarquia(meta.superiores);

  const ir = (mudanca) => setBusca({ data, ...mudanca }, { replace: true });
  const indice = meta.datas.indexOf(data);
  const passo = (n) => {
    const i = Math.min(meta.datas.length - 1, Math.max(0, indice + n));
    ir({ data: meta.datas[i] });
  };

  useEffect(() => {
    const tecla = (e) => {
      if (e.target.closest("input, select")) return;
      if (e.key === "ArrowLeft") passo(-1);
      if (e.key === "ArrowRight") passo(1);
    };
    window.addEventListener("keydown", tecla);
    return () => window.removeEventListener("keydown", tecla);
  });

  const { dados: dia } = useApi(`/api/dias/${data}?divisao=zonas`);
  const { dados: dosMunicipios } = useApi(`/api/dias/${data}?divisao=municipios`);
  const { dados: dosDistritos } = useApi(`/api/dias/${data}?divisao=distritos`);
  const { dados: destaques } = useApi("/api/destaques?quantos=8");
  const { dados: diaDaArea } = useApi(`/api/dias/${data}?divisao=area`);

  const porDivisao = { zonas: dia, municipios: dosMunicipios, distritos: dosDistritos, area: diaDaArea };
  const doDia = (d) => porDivisao[d]?.regioes ?? [];
  const regioes = doDia(h.divisao).filter((r) => h.contem(r.regiao));
  const porNome = new Map(regioes.map((r) => [r.regiao, r]));
  const { minimo_ruim: minimo } = meta.limites;

  // O quadro lateral mostra a parte escolhida, a região aberta ou a área inteira.
  const alvo = h.escolhida
    ? { divisao: h.divisao, nome: h.escolhida }
    : h.aberta
      ? { divisao: h.divisaoDaAberta, nome: h.aberta }
      : { divisao: "area", nome: "Área atendida" };
  const de = meta.datas[Math.max(0, indice - 30)];
  const ate = meta.datas[Math.min(meta.datas.length - 1, indice + 30)];
  const { dados: serie } = useApi(
    `/api/series/${alvo.divisao}?regiao=${encodeURIComponent(alvo.nome)}&de=${de}&ate=${ate}`,
  );

  if (!Object.values(porDivisao).every(Boolean) || !h.recorte) return <p className="estado">Carregando…</p>;
  const linha = doDia(alvo.divisao).find((r) => r.regiao === alvo.nome);
  const area = diaDaArea.regioes[0];
  const aberta = h.aberta && doDia(h.divisaoDaAberta).find((r) => r.regiao === h.aberta);
  const emAlerta = dia.regioes.filter((r) => r.aviso === "alerta").length;
  const emAtencao = dia.regioes.filter((r) => r.aviso === "atencao").length;
  const calculado = dia.regioes.some((r) => r.aviso != null);
  const tom = escalaDeExcesso(regioes.map((r) => r.previsto - r.normal));
  const corDe = (r) => (h.noTopo ? cor(r.aviso, vezes(r.previsto, r.normal)) : tom(r.previsto - r.normal));
  const ordenadas = [...regioes].sort(
    (a, b) =>
      (b.chance ?? -1) - (a.chance ?? -1) ||
      (a.previsto < minimo) - (b.previsto < minimo) ||
      vezes(b.previsto, b.normal) - vezes(a.previsto, a.normal),
  );
  const dica = (nome) => {
    const r = porNome.get(nome);
    if (!r) return nome;
    return (
      <>
        <b>{nome}</b>
        <span>{numero(r.previsto, 1)} faltas previstas, habitual de {numero(r.normal, 1)}</span>
        <span>Chance de dia ruim: {porcento(r.chance)}</span>
        <span>Rajada {numero(r.rajada)} km/h, chuva {numero(r.chuva, 1)} mm</span>
        <span>Registrado: {numero(r.observado)}</span>
      </>
    );
  };

  return (
    <div className="pagina-mapa">
      <Cabecalho titulo="Mapa do dia" resumo={`${dataLonga(dia.data)} · ${manchete(dia.regioes)}`}>
        <SeletorData datas={meta.datas} data={data} aoMudar={(d) => ir({ data: d })} />
        <select value="" onChange={(e) => ir({ data: e.target.value })} aria-label="Dias marcantes">
          <option value="" disabled>Ir para um dia marcante…</option>
          {destaques?.map((d) => (
            <option key={d.data} value={d.data}>
              {dataCurta(d.data)} · {numero(d.observado / d.normal, 1)}× o habitual
            </option>
          ))}
        </select>
      </Cabecalho>

      <Indicadores
        itens={[
          {
            titulo: "Regiões em alerta", valor: calculado ? emAlerta : "–",
            unidade: calculado ? `de ${dia.regioes.length}` : "",
            nota: calculado ? `${emAtencao} em atenção` : "2023 não tem aviso",
            tom: emAlerta ? "critico" : emAtencao ? "aviso" : "",
          },
          {
            titulo: "Faltas previstas na área", valor: numero(area.previsto),
            nota: `${numero(vezes(area.previsto, area.normal), 1)}× o habitual`,
          },
          { titulo: "Faltas registradas", valor: numero(area.observado), nota: `habitual: ${numero(area.normal)}` },
          { titulo: "Rajada máxima", valor: numero(dia.clima.rajada), unidade: "km/h", nota: "média da área" },
          { titulo: "Chuva no dia", valor: numero(dia.clima.chuva, 1), unidade: "mm", nota: "média da área" },
        ]}
      />

      <div className="semana">
        {dia.semana.map((s) => (
          <button key={s.data} aria-current={s.data === data} onClick={() => ir({ data: s.data })}>
            <span className="quando">{diaDaSemana(s.data)} {s.data.slice(8)}/{s.data.slice(5, 7)}</span>
            <span className={`estado-dia ${s.alertas ? "alerta" : s.atencoes ? "atencao" : ""}`}>
              {s.alertas
                ? `▲ ${s.alertas} em alerta`
                : s.atencoes
                  ? `● ${s.atencoes} em atenção`
                  : s.calculado ? "Sem aviso" : "Sem cálculo"}
            </span>
            <span className="clima">{numero(s.rajada)} km/h · {numero(s.chuva)} mm</span>
          </button>
        ))}
      </div>

      {aberta && (
        <Aberta h={h} aviso={aberta.aviso}>
          <p>
            {numero(aberta.previsto)} faltas previstas, habitual de {numero(aberta.normal)} (
            <b>{comSinal(aberta.previsto - aberta.normal)}</b>). Chance de dia ruim:{" "}
            {porcento(aberta.chance)}. Registradas depois: {numero(aberta.observado)}.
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
          {linha && serie && (
            <section className="quadro">
              <h2>{alvo.nome}</h2>
              <dl className="numeros">
                <div><dt>Previsto</dt><dd>{numero(linha.previsto)}</dd></div>
                <div><dt>Habitual</dt><dd>{numero(linha.normal)}</dd></div>
                <div><dt>Registrado</dt><dd>{numero(linha.observado)}</dd></div>
                <div><dt>Chance de dia ruim</dt><dd>{porcento(linha.chance)}</dd></div>
              </dl>
              <p className="clima-regiao">
                Na região: rajada de <b>{numero(linha.rajada)} km/h</b> e{" "}
                <b>{numero(linha.chuva, 1)} mm</b> de chuva
              </p>
              <GraficoLinhas
                datas={serie.datas}
                marcada={data}
                series={[
                  { nome: "Previsto", cor: "var(--previsto)", valores: serie.previsto },
                  { nome: "Registrado", cor: "var(--registrado)", valores: serie.observado },
                ]}
              />
            </section>
          )}
          <section className="quadro">
            {h.noTopo ? (
              <ListaDeRegioes h={h} regioes={ordenadas} distritos={doDia("distritos")} minimo={minimo} />
            ) : (
              <ListaDePartes h={h} partes={regioes} tom={tom} />
            )}
          </section>
        </aside>
      </div>
      <p className="nota">
        Nível é o previsto sobre o habitual; abaixo de {minimo} faltas previstas, aparece o número de
        faltas. A rajada e a chuva de cada região são a média dos seus endereços; as do topo, a média da área.
        Previsões retroativas: cada ano foi previsto por um modelo treinado só com os anteriores, com as
        faltas conhecidas até a antevéspera. As setas do teclado mudam o dia.
      </p>
    </div>
  );
}
