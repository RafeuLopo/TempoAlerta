import { useApi } from "../../api.js";
import { atalhos } from "./periodo.js";

export default function SeletorPeriodo({ historico, periodo, aoMudar }) {
  const { dados: destaques } = useApi("/api/destaques?quantos=8");
  const grupos = atalhos(historico, destaques);
  const valor = `${periodo.de}|${periodo.ate}`;
  const conhecido = grupos.some(([, itens]) => itens.some(([, de, ate]) => `${de}|${ate}` === valor));
  const valida = (d) => d >= historico.de && d <= historico.ate;
  const campo = (nome, rotulo) => (
    <label className="periodo">
      {rotulo}
      <input type="date" value={periodo[nome]} min={historico.de} max={historico.ate}
        onChange={(e) => {
          const d = e.target.value;
          if (!valida(d)) return;
          const novo = { ...periodo, [nome]: d };
          if (novo.de > novo.ate) novo[nome === "de" ? "ate" : "de"] = d;
          aoMudar(novo);
        }} />
    </label>
  );
  return (
    <>
      <select aria-label="Atalhos de período" value={conhecido ? valor : ""}
        onChange={(e) => {
          const [de, ate] = e.target.value.split("|");
          aoMudar({ de, ate });
        }}>
        <option value="" disabled>Período escolhido à mão</option>
        {grupos.map(([grupo, itens]) => (
          <optgroup key={grupo} label={grupo}>
            {itens.map(([nome, de, ate]) => <option key={nome} value={`${de}|${ate}`}>{nome}</option>)}
          </optgroup>
        ))}
      </select>
      {campo("de", "De")}
      {campo("ate", "até")}
    </>
  );
}
