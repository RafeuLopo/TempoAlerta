import { useEffect } from "react";
import { useSearchParams } from "react-router-dom";

const DATA_INICIAL = "2025-12-10";
let lembrada = null;

/**
 * Dia consultado, comum às páginas do histórico: o do endereço ou, sem ele, o último visto.
 * Devolve o dia e a função que o troca.
 */
export function useDataEscolhida(datas) {
  const [busca, setBusca] = useSearchParams();
  const doEndereco = busca.get("data");
  const data = datas.includes(doEndereco) ? doEndereco : (lembrada ?? DATA_INICIAL);
  useEffect(() => {
    lembrada = data;
  }, [data]);
  const mudar = (nova) => {
    lembrada = nova;
    setBusca({ data: nova }, { replace: true });
  };
  return [data, mudar];
}
