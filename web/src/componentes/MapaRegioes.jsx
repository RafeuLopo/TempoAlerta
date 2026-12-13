import { useMemo, useState } from "react";

const LARGURA = 800;
const ESCALA_LONGITUDE = Math.cos((23.6 * Math.PI) / 180);

const aneisDe = (g) => (g.type === "Polygon" ? g.coordinates : g.coordinates.flat());

/** Trechos da reta horizontal em `y` que ficam dentro dos anéis. */
function trechos(aneis, y) {
  const xs = [];
  for (const anel of aneis) {
    for (let i = 0; i < anel.length - 1; i++) {
      const [x0, y0] = anel[i];
      const [x1, y1] = anel[i + 1];
      if (y0 > y !== y1 > y) xs.push(x0 + ((y - y0) / (y1 - y0)) * (x1 - x0));
    }
  }
  xs.sort((a, b) => a - b);
  return Array.from({ length: xs.length >> 1 }, (_, i) => [xs[2 * i], xs[2 * i + 1]]);
}

/**
 * Ponto do rótulo: o centro de área do maior anel ou, se ele cair fora da região (formas
 * côncavas), o meio do trecho mais largo na mesma altura.
 */
function pontoDoRotulo(aneis) {
  const c = centro(aneis);
  const dentro = trechos(aneis, c.y);
  if (!dentro.length || dentro.some(([a, b]) => c.x >= a && c.x <= b)) return c;
  const [a, b] = dentro.reduce((m, t) => (t[1] - t[0] > m[1] - m[0] ? t : m));
  return { x: (a + b) / 2, y: c.y };
}

/** Centro de área do maior anel. */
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
      return { nome: f.properties.nome, d, centro: pontoDoRotulo(aneis) };
    }),
  };
}

export default function MapaRegioes({ geojson, corDe, dicaDe, rotuloDe, selecionada, aoEscolher, destacada }) {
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
        {destacada &&
          regioes.filter((r) => destacada(r.nome)).map((r) => (
            <g key={r.nome} className="destaque">
              <path d={r.d} />
              <path d={r.d} />
            </g>
          ))}
        {escolhida && <path d={escolhida.d} className="contorno" />}
        {rotulos &&
          regioes.map((r) => (
            <text key={r.nome} x={r.centro.x} y={r.centro.y} className="rotulo">
              <tspan x={r.centro.x}>{r.nome.split(" / ").at(-1).replace("Grande SP", "GSP")}</tspan>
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
