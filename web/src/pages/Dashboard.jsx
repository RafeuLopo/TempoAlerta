import { useSearchParams } from "react-router-dom";
import { Abas, Cabecalho, opcoesDeDivisao } from "../componentes/Comuns.jsx";
import Confianca from "./dashboard/Confianca.jsx";
import Panorama from "./dashboard/Panorama.jsx";
import Regiao from "./dashboard/Regiao.jsx";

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
  const ir = (mudanca) => setBusca({ secao, divisao, ano, regiao, ...mudanca }, { replace: true });
  const abrirRegiao = (nome) => {
    ir({ secao: "regiao", regiao: nome });
    window.scrollTo(0, 0);
  };

  const periodo = `${ano}${ano === "2026" ? " (janeiro a setembro)" : ""}`;
  return (
    <>
      <Cabecalho titulo="Dashboard" resumo={secao === "panorama" ? `Área atendida · ${periodo}` : `${regiao} · ${periodo}`}>
        {secao !== "panorama" && (
          <select value={regiao} onChange={(e) => ir({ regiao: e.target.value })} aria-label="Região">
            {nomes.map((n) => <option key={n}>{n}</option>)}
          </select>
        )}
        <select value={ano} onChange={(e) => ir({ ano: e.target.value })} aria-label="Ano">
          {anos.map((a) => <option key={a}>{a}</option>)}
        </select>
      </Cabecalho>
      <nav className="secoes">
        <Abas opcoes={SECOES} atual={secao} aoMudar={(s) => ir({ secao: s })} />
        <Abas opcoes={divisoes} atual={divisao} aoMudar={(d) => ir({ divisao: d, regiao: "" })} />
      </nav>
      {secao === "panorama" && <Panorama divisao={divisao} ano={ano} aoEscolher={abrirRegiao} />}
      {secao === "regiao" && <Regiao divisao={divisao} regiao={regiao} ano={ano} />}
      {secao === "confianca" && <Confianca meta={meta} divisao={divisao} regiao={regiao} ano={ano} />}
    </>
  );
}
