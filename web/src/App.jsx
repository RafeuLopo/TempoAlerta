import { useEffect } from "react";
import { NavLink, Route, Routes, useLocation } from "react-router-dom";
import { useApi } from "./api.js";
import logo from "./imagens/logo.png";
import Acertos from "./pages/Acertos.jsx";
import Boletim from "./pages/Boletim.jsx";
import Cenario from "./pages/Cenario.jsx";
import ComoFunciona from "./pages/ComoFunciona.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Inicio from "./pages/Inicio.jsx";
import Mapa from "./pages/Mapa.jsx";
import Proximos from "./pages/Proximos.jsx";
import Sobre from "./pages/Sobre.jsx";

const GRUPOS = [
  ["Operação", [["/proximos", "Próximos dias"], ["/mapa", "Mapa do dia"], ["/boletim", "Boletim"], ["/cenario", "Cenário"]]],
  ["Análise", [["/dashboard", "Dashboard"], ["/acertos", "Acertos e limites"]]],
  ["Projeto", [["/", "Início"], ["/como-funciona", "Como funciona"], ["/sobre", "Sobre"]]],
];

export default function App() {
  const { pathname } = useLocation();
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);
  const { dados: meta, erro } = useApi("/api/meta");
  return (
    <div className="casca">
      <header className="lateral">
        <img src={logo} alt="Tempo & Alerta" />
        <nav>
          {GRUPOS.map(([grupo, secoes]) => (
            <div key={grupo}>
              <p>{grupo}</p>
              {secoes.map(([caminho, nome]) => (
                <NavLink key={caminho} to={caminho} end>
                  {nome}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        <p className="rodape">Área de concessão da Enel SP · 24 municípios</p>
      </header>
      <main>
        {erro && <p className="estado">Não foi possível falar com a API: {erro}</p>}
        {meta && (
          <Routes>
            <Route path="/" element={<Inicio meta={meta} />} />
            <Route path="/proximos" element={<Proximos meta={meta} />} />
            <Route path="/mapa" element={<Mapa meta={meta} />} />
            <Route path="/boletim" element={<Boletim meta={meta} />} />
            <Route path="/cenario" element={<Cenario meta={meta} />} />
            <Route path="/dashboard" element={<Dashboard meta={meta} />} />
            <Route path="/acertos" element={<Acertos />} />
            <Route path="/como-funciona" element={<ComoFunciona />} />
            <Route path="/sobre" element={<Sobre />} />
            <Route path="*" element={<p className="estado">Página não encontrada.</p>} />
          </Routes>
        )}
      </main>
    </div>
  );
}
