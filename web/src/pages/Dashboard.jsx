import { useSearchParams } from "react-router-dom";
import { Abas, Cabecalho, opcoesDeDivisao } from "../componentes/Comuns.jsx";
import Confianca from "./dashboard/Confianca.jsx";
import Panorama from "./dashboard/Panorama.jsx";
import Regiao from "./dashboard/Regiao.jsx";
import { nomeDoPeriodo } from "./dashboard/periodo.js";
import SeletorPeriodo from "./dashboard/SeletorPeriodo.jsx";

const SECOES = [["panorama", "Panorama"], ["regiao", "Uma região"], ["confianca", "Confiança no aviso"]];

export default function Dashboard({ meta }) {
  const [busca, setBusca] = useSearchParams();
  const anos = [...new Set(meta.datas.map((d) => d.slice(0, 4)))];
  const divisoes = opcoesDeDivisao(meta);
  const escolha = (nome, opcoes, padrao) => (opcoes.includes(busca.get(nome)) ? busca.get(nome) : padrao);
  const secao = escolha("secao", SECOES.map((s) => s[0]), "panorama");
  const divisao = escolha("divisao", divisoes.map((d) => d[0]), "zonas");
  const ano = escolha("ano", anos, "2025");
  const nomes = meta.divisoes.find((d) => d.id === divisao).regioes;
  const regiao = escolha("regiao", nomes, nomes.includes("Zona Sul") ? "Zona Sul" : nomes[0]);
  const { historico } = meta;
  const noHistorico = (nome, padrao) => {
    const d = busca.get(nome) ?? "";
    return d >= historico.de && d <= historico.ate ? d : padrao;
  };
  const periodo = { de: noHistorico("de", "2025-01-01"), ate: noHistorico("ate", "2025-12-31") };
  const ir = (mudanca) => setBusca({ secao, divisao, ano, regiao, ...periodo, ...mudanca }, { replace: true });
  const abrirRegiao = (nome) => {
    ir({ secao: "regiao", regiao: nome });
    window.scrollTo(0, 0);
  };

  const confianca = secao === "confianca";
  const quando = confianca
    ? `${ano}${ano === "2026" ? " (janeiro a setembro)" : ""}`
    : nomeDoPeriodo(periodo, historico);
  return (
    <>
      <Cabecalho titulo="Dashboard" resumo={`${secao === "panorama" ? "Área atendida" : regiao} · ${quando}`}>
        {secao !== "panorama" && (
          <select value={regiao} onChange={(e) => ir({ regiao: e.target.value })} aria-label="Região">
            {nomes.map((n) => <option key={n}>{n}</option>)}
          </select>
        )}
        {confianca ? (
          <select value={ano} onChange={(e) => ir({ ano: e.target.value })} aria-label="Ano">
            {anos.map((a) => <option key={a}>{a}</option>)}
          </select>
        ) : (
          <SeletorPeriodo historico={historico} periodo={periodo} aoMudar={ir} />
        )}
      </Cabecalho>
      <nav className="secoes">
        <Abas opcoes={SECOES} atual={secao} aoMudar={(s) => ir({ secao: s })} />
        <Abas opcoes={divisoes} atual={divisao} aoMudar={(d) => ir({ divisao: d, regiao: "" })} />
      </nav>
      {secao === "panorama" && (
        <Panorama divisao={divisao} periodo={periodo} historico={historico} aoEscolher={abrirRegiao} />
      )}
      {secao === "regiao" && <Regiao divisao={divisao} regiao={regiao} periodo={periodo} historico={historico} />}
      {secao === "confianca" && <Confianca meta={meta} divisao={divisao} regiao={regiao} ano={ano} />}
    </>
  );
}
