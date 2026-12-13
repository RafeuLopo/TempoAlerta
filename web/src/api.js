import { useEffect, useState } from "react";

const memoria = new Map();

function buscar(url) {
  if (!memoria.has(url)) {
    const pedido = fetch(url).then((r) => {
      if (!r.ok) throw new Error(`${r.status} em ${url}`);
      return r.json();
    });
    pedido.catch(() => memoria.delete(url));
    memoria.set(url, pedido);
  }
  return memoria.get(url);
}

/** Resposta de `url`; mantém a anterior enquanto a nova não chega. `null` não pede nada. */
export function useApi(url) {
  const [estado, setEstado] = useState({ dados: null, erro: null });
  useEffect(() => {
    if (!url) return undefined;
    let atual = true;
    buscar(url).then(
      (dados) => atual && setEstado({ dados, erro: null }),
      (e) => atual && setEstado({ dados: null, erro: e.message }),
    );
    return () => {
      atual = false;
    };
  }, [url]);
  return estado;
}
