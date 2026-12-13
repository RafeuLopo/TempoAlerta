import { useMemo, useState } from "react";

const LARGURA = 800;
const ESCALA_LONGITUDE = Math.cos((23.6 * Math.PI) / 180);

const aneisDe = (g) => (g.type === "Polygon" ? g.coordinates : g.coordinates.flat());

/** Centro de área do maior anel, onde o rótulo da região é escrito. */
function centro(aneis) {
  let melhor = { area: 0, x: 0, y: 0 };
  for (const anel of aneis) {
    let area = 0;
    let x = 0;
    let y = 0;
    for (let i = 0; i < anel.length - 1; i++) {
      const [x0, y0] = anel[i];
      const [x1, y1] = anel[i + 1];
      const f = x0 * y1 - x1 * y0;
      area += f;
      x += (x0 + x1) * f;
      y += (y0 + y1) * f;
    }
    if (Math.abs(area) > Math.abs(melhor.area)) melhor = { area, x: x / (3 * area), y: y / (3 * area) };
  }
  return melhor;
}

function projetar(geojson) {
  const pontos = geojson.features.flatMap((f) => aneisDe(f.geometry).flat());
  const xs = pontos.map((p) => p[0]);
  const ys = pontos.map((p) => p[1]);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const k = LARGURA / ((x1 - x0) * ESCALA_LONGITUDE);
  const ponto = ([x, y]) => [(x - x0) * ESCALA_LONGITUDE * k, (y1 - y) * k];
  return {
    altura: (y1 - y0) * k,
    regioes: geojson.features.map((f) => {
      const aneis = aneisDe(f.geometry).map((a) => a.map(ponto));
      const d = aneis.map((a) => `M${a.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join("L")}Z`).join("");
      return { nome: f.properties.nome, d, centro: centro(aneis) };
    }),
  };
}

export default function MapaRegioes({ geojson, corDe, dicaDe, rotuloDe, selecionada, aoEscolher }) {
  const { altura, regioes } = useMemo(() => projetar(geojson), [geojson]);
  const [dica, setDica] = useState(null);
  const rotulos = rotuloDe && regioes.length <= 10;
  const escolhida = regioes.find((r) => r.nome === selecionada);
  return (
    <div className="mapa">
      <svg viewBox={`-6 -6 ${LARGURA + 12} ${altura + 12}`} role="img" aria-label="Mapa das regiões">
        {regioes.map((r) => (
          <path
            key={r.nome}
            d={r.d}
            fill={corDe(r.nome)}
            fillRule="evenodd"
            className="regiao"
            onClick={() => aoEscolher?.(r.nome)}
            onMouseMove={(e) => setDica({ nome: r.nome, x: e.clientX, y: e.clientY })}
            onMouseLeave={() => setDica(null)}
          />
        ))}
        {escolhida && <path d={escolhida.d} className="contorno" />}
        {rotulos &&
          regioes.map((r) => (
            <text key={r.nome} x={r.centro.x} y={r.centro.y} className="rotulo">
              <tspan x={r.centro.x}>{r.nome.replace("Grande SP", "GSP")}</tspan>
              <tspan x={r.centro.x} dy="1.2em" className="valor">
                {rotuloDe(r.nome)}
              </tspan>
            </text>
          ))}
      </svg>
      {dica && (
        <div className="dica" style={{ left: dica.x + 14, top: dica.y + 14 }}>
          {dicaDe(dica.nome)}
        </div>
      )}
    </div>
  );
}
